from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

import veille.base as stockage
from veille.base import enregistrer_collecte, ouvrir_base, statistiques
from veille.modeles import Article, ResultatSource


MAINTENANT = datetime(2026, 12, 9, 8, tzinfo=timezone.utc)
JOUR = date(2026, 12, 9)


def _article(
    url: str = "https://exemple.test/article",
    *,
    source_id: str = "source-a",
    titre: str = "Titre initial",
    date_publication: datetime | None = None,
) -> Article:
    return Article(
        source_id=source_id,
        titre=titre,
        url=url,
        date=date_publication,
        resume="Résumé",
        extra={"rang": 1},
    )


def _resultat(source_id: str = "source-a") -> ResultatSource:
    return ResultatSource(source_id=source_id, statut="OK", nb_articles=1)


def test_ouvrir_base_cree_le_schema_et_le_reouvre_sans_perte(tmp_path: Path):
    chemin = tmp_path / "donnees" / "veille.sqlite3"
    base = ouvrir_base(chemin)
    assert base.execute("PRAGMA user_version").fetchone()[0] == 1
    assert {
        ligne[0]
        for ligne in base.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    } >= {"articles", "apparitions", "collectes"}
    enregistrer_collecte(base, [_article()], [_resultat()], MAINTENANT, JOUR)
    base.close()

    base = ouvrir_base(chemin)
    assert base.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 1
    base.close()


def test_article_revu_met_a_jour_derniere_vue_sans_ecraser_l_original(tmp_path: Path):
    base = ouvrir_base(tmp_path / "veille.sqlite3")
    premier = _article("https://www.exemple.test/article?utm_source=x")
    second = _article("http://exemple.test/article", titre="Titre modifié")

    bilan_1 = enregistrer_collecte(base, [premier], [_resultat()], MAINTENANT, JOUR)
    bilan_2 = enregistrer_collecte(
        base,
        [second],
        [_resultat()],
        MAINTENANT + timedelta(days=1),
        JOUR + timedelta(days=1),
    )

    ligne = base.execute("SELECT titre, derniere_vue FROM articles").fetchone()
    assert bilan_1.nouveaux == [premier]
    assert bilan_2.nouveaux == [] and bilan_2.deja_vus == 1
    assert ligne["titre"] == "Titre initial"
    assert ligne["derniere_vue"] == (MAINTENANT + timedelta(days=1)).isoformat()
    assert base.execute("SELECT COUNT(*) FROM apparitions").fetchone()[0] == 2


def test_doublon_dans_la_meme_collecte_cree_une_apparition_par_source(tmp_path: Path):
    base = ouvrir_base(tmp_path / "veille.sqlite3")
    articles = [
        _article("https://exemple.test/article?utm_source=hn", source_id="hn"),
        _article("https://www.exemple.test/article", source_id="simon"),
    ]
    resultats = [_resultat("hn"), _resultat("simon")]

    bilan = enregistrer_collecte(base, articles, resultats, MAINTENANT, JOUR)

    assert base.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 1
    assert base.execute("SELECT COUNT(*) FROM apparitions").fetchone()[0] == 2
    assert bilan.nouveaux == [articles[0]]
    assert bilan.nouveaux_par_source == {"hn": 1, "simon": 1}
    assert bilan.deja_vus == 0


def test_nouveautes_respectent_la_date_et_la_premiere_vue(tmp_path: Path):
    base = ouvrir_base(tmp_path / "veille.sqlite3")
    articles = [
        _article("https://exemple.test/sans-date"),
        _article("https://exemple.test/recent", date_publication=MAINTENANT - timedelta(days=2)),
        _article("https://exemple.test/ancien", date_publication=MAINTENANT - timedelta(days=30)),
    ]

    premier = enregistrer_collecte(base, articles, [_resultat()], MAINTENANT, JOUR)
    second = enregistrer_collecte(
        base,
        articles,
        [_resultat()],
        MAINTENANT + timedelta(hours=1),
        JOUR,
    )

    assert premier.nouveaux == articles[:2]
    assert premier.nouveaux_par_source == {"source-a": 2}
    assert base.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 3
    assert second.nouveaux == []
    assert second.deja_vus == 3


def test_exception_annule_toute_la_collecte(monkeypatch, tmp_path: Path):
    base = ouvrir_base(tmp_path / "veille.sqlite3")
    vraie_normalisation = stockage.normaliser_url
    appels = 0

    def normaliser_puis_echouer(url: str) -> str:
        nonlocal appels
        appels += 1
        if appels == 2:
            raise RuntimeError("incident simulé")
        return vraie_normalisation(url)

    monkeypatch.setattr(stockage, "normaliser_url", normaliser_puis_echouer)
    with pytest.raises(RuntimeError, match="incident simulé"):
        enregistrer_collecte(
            base,
            [_article("https://exemple.test/a"), _article("https://exemple.test/b")],
            [_resultat()],
            MAINTENANT,
            JOUR,
        )

    assert base.execute("SELECT COUNT(*) FROM articles").fetchone()[0] == 0
    assert base.execute("SELECT COUNT(*) FROM apparitions").fetchone()[0] == 0
    assert base.execute("SELECT COUNT(*) FROM collectes").fetchone()[0] == 0


def test_statistiques_sont_coherentes(tmp_path: Path):
    base = ouvrir_base(tmp_path / "veille.sqlite3")
    articles = [
        _article("https://exemple.test/a", source_id="source-a"),
        _article("https://exemple.test/b", source_id="source-b"),
        _article("https://exemple.test/c", source_id="source-b"),
    ]
    resultats = [_resultat("source-a"), _resultat("source-b")]
    enregistrer_collecte(base, articles, resultats, MAINTENANT, JOUR)

    stats = statistiques(base)

    assert stats["nombre_articles"] == 3
    assert stats["articles_par_source"] == {"source-a": 1, "source-b": 2}
    assert stats["nombre_collectes"] == 1
    assert stats["derniere_collecte"]["jour"] == "2026-12-09"
    assert stats["derniere_collecte"]["nombre_nouveaux"] == 3
