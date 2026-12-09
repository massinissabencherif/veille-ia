from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

import veille.__main__ as commande
import veille.collecte as orchestration
from tests.test_socle import Serveur
from veille.base import ouvrir_base
from veille.collecteurs import collecteur_pour
from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import ClientVeille, RobotsInterdit
from veille.modeles import Article, ResultatSource, Source
from veille.rapport import ecrire_sortie, rapport_markdown
from veille.sources import charger_sources


MAINTENANT = datetime(2026, 12, 9, tzinfo=timezone.utc)
RACINE = Path(__file__).resolve().parent.parent
FIXTURES = RACINE / "tests" / "fixtures"


def _source(identifiant: str, *, actif: bool = True) -> Source:
    return Source(id=identifiant, nom=identifiant.upper(), famille="Test", priorite="P1", type="rss",
                  url=f"https://{identifiant}.test/feed", officiel=True, certitude="haute", actif=actif)


class ClientFactice:
    dernier_statut = None
    derniere_remarque = None


def test_une_panne_ne_bloque_pas_les_autres(monkeypatch):
    sources = [_source("ok"), _source("http"), _source("bug")]

    def choisir(source):
        def collecter(_source, _client, _maintenant):
            if source.id == "http":
                raise ErreurCollecte("serveur indisponible", http=500)
            if source.id == "bug":
                raise RuntimeError("boum")
            return [Article(source_id=source.id, titre="Article", url="https://ok.test/article")]
        return collecter

    monkeypatch.setattr(orchestration, "collecteur_pour", choisir)
    articles, resultats = orchestration.collecter_tout(sources, ClientFactice(), MAINTENANT)
    assert [r.statut for r in resultats] == ["OK", "KO", "KO"]
    assert articles[0].source_id == "ok"
    assert resultats[1].http == 500
    assert "RuntimeError" in (resultats[2].erreur or "")


def test_robots_interdit_donne_ko(monkeypatch):
    exception = RobotsInterdit("non")
    monkeypatch.setattr(orchestration, "collecteur_pour", lambda _s: lambda *_a: (_ for _ in ()).throw(exception))
    _, resultats = orchestration.collecter_tout([_source("x")], ClientFactice(), MAINTENANT)
    assert resultats[0].statut == "KO" and resultats[0].erreur == "robots.txt interdit"


def test_source_vide_donne_vide(monkeypatch):
    monkeypatch.setattr(orchestration, "collecteur_pour", lambda _s: lambda *_a: [])
    _, resultats = orchestration.collecter_tout([_source("x")], ClientFactice(), MAINTENANT)
    assert resultats[0].statut == "VIDE"


def test_code_http_de_la_derniere_reponse_est_reporte_et_reinitialise(monkeypatch):
    client = ClientFactice()
    appels = 0

    def choisir(_source):
        def collecter(source, client_recu, _maintenant):
            nonlocal appels
            assert client_recu.dernier_statut is None
            appels += 1
            client_recu.dernier_statut = 200 + appels
            return [Article(source_id=source.id, titre="Article", url="https://ok.test/article")]
        return collecter

    monkeypatch.setattr(orchestration, "collecteur_pour", choisir)
    _, resultats = orchestration.collecter_tout([_source("a"), _source("b")], client, MAINTENANT)
    assert [resultat.http for resultat in resultats] == [201, 202]


def test_remarque_est_reportee_et_affichee(monkeypatch):
    client = ClientFactice()

    def collecter(source, client_recu, _maintenant):
        client_recu.derniere_remarque = "plafond de 5 pages atteint"
        return [Article(source_id=source.id, titre="Article", url="https://ok.test/article")]

    monkeypatch.setattr(orchestration, "collecteur_pour", lambda _source: collecter)
    _, resultats = orchestration.collecter_tout([_source("mcp")], client, MAINTENANT)
    assert resultats[0].remarque == "plafond de 5 pages atteint"
    rapport = rapport_markdown(resultats, [_source("mcp")], date(2026, 12, 9))
    assert "| Remarque |" in rapport and "plafond de 5 pages atteint" in rapport


def test_sources_inactives_ignorees(monkeypatch):
    monkeypatch.setattr(orchestration, "collecteur_pour", lambda _s: lambda *_a: pytest.fail("appel inattendu"))
    assert orchestration.collecter_tout([_source("x", actif=False)], ClientFactice(), MAINTENANT) == ([], [])


def test_seulement_une_source(monkeypatch):
    monkeypatch.setattr(orchestration, "collecteur_pour", lambda _s: lambda s, *_a: [
        Article(source_id=s.id, titre=s.id, url=f"https://{s.id}.test/article")])
    articles, resultats = orchestration.collecter_tout([_source("a"), _source("b")], ClientFactice(), MAINTENANT, "b")
    assert [a.source_id for a in articles] == ["b"] and [r.source_id for r in resultats] == ["b"]
    with pytest.raises(ValueError, match="inconnue"):
        orchestration.collecter_tout([_source("a")], ClientFactice(), MAINTENANT, "absente")


def test_rapport_markdown():
    sources = [_source("ok"), _source("ko"), _source("inactive", actif=False)]
    resultats = [
        ResultatSource(source_id="ok", statut="OK", nb_articles=2, duree_ms=12),
        ResultatSource(source_id="ko", statut="KO", http=503, duree_ms=34, erreur="panne"),
    ]
    rapport = rapport_markdown(
        resultats,
        sources,
        date(2026, 12, 9),
        nouveaux_par_source={"ok": 1, "ko": 0},
        nombre_nouveaux=1,
        deja_vus=4,
    )
    assert "1 / 2 OK" in rapport
    assert all(valeur in rapport for valeur in ("OK", "KO", "503", "2", "12", "34"))
    assert "| Nouveaux |" in rapport
    assert "1 nouveauté (4 déjà vues)" in rapport
    assert "Sources inactives" in rapport and "INACTIVE" in rapport


@pytest.mark.parametrize(
    "nombre_nouveaux,deja_vus,attendu",
    [
        (0, 0, "0 nouveauté (0 déjà vue)"),
        (1, 1, "1 nouveauté (1 déjà vue)"),
        (2, 2, "2 nouveautés (2 déjà vues)"),
    ],
)
def test_rapport_accorde_zero_un_et_plusieurs(nombre_nouveaux, deja_vus, attendu):
    rapport = rapport_markdown([], [], MAINTENANT.date(), nombre_nouveaux=nombre_nouveaux, deja_vus=deja_vus)
    assert attendu in rapport


def test_ecrire_sortie(tmp_path: Path):
    article = Article(source_id="x", titre="Titre", url="https://x.test/a", date=MAINTENANT)
    sans_date = Article(source_id="x", titre="Sans date", url="https://x.test/b")
    sous_dossier = ecrire_sortie(
        tmp_path,
        MAINTENANT.date(),
        [article, sans_date],
        [],
        "# Rapport\n",
        nouveaux=[article, sans_date],
        maintenant=MAINTENANT + timedelta(hours=1),
    )
    donnees = json.loads((sous_dossier / "articles.json").read_text())
    assert isinstance(donnees, list) and donnees[0]["date"] == "2026-12-09T00:00:00Z"
    nouveautes = json.loads((sous_dossier / "nouveautes.json").read_text())
    assert [article["titre"] for article in nouveautes] == ["Sans date", "Titre"]
    assert (sous_dossier / "rapport.md").read_text() == "# Rapport\n"


@pytest.mark.parametrize("statuts,attendu", [(["KO", "KO"], 1), (["OK", "KO"], 0), (["VIDE", "KO"], 0)])
def test_cli_code_de_sortie(monkeypatch, tmp_path: Path, statuts: list[str], attendu: int):
    sources = [_source(str(i)) for i in range(len(statuts))]
    resultats = [ResultatSource(source_id=s.id, statut=statut) for s, statut in zip(sources, statuts)]
    monkeypatch.setattr(commande, "charger_sources", lambda _p: sources)
    monkeypatch.setattr(commande, "collecter_tout", lambda *_a, **_k: ([], resultats))
    assert commande.main([
        "collecter", "--sortie", str(tmp_path), "--base", str(tmp_path / "veille.sqlite3")
    ]) == attendu


def test_cli_garde_la_fenetre_utc_mais_date_la_sortie_en_heure_locale(monkeypatch, tmp_path: Path):
    class DateHeureFactice(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is not None:
                return cls(2026, 12, 9, 23, 30, tzinfo=timezone.utc)
            return cls(2026, 12, 10, 0, 30, tzinfo=timezone(timedelta(hours=1)))

    source = _source("x")
    maintenant_recu = None

    def collecter(_sources, _client, maintenant, seulement=None):
        nonlocal maintenant_recu
        maintenant_recu = maintenant
        return [], [ResultatSource(source_id="x", statut="VIDE")]

    monkeypatch.setattr(commande, "datetime", DateHeureFactice)
    monkeypatch.setattr(commande, "charger_sources", lambda _p: [source])
    monkeypatch.setattr(commande, "collecter_tout", collecter)
    assert commande.main([
        "collecter", "--sortie", str(tmp_path), "--base", str(tmp_path / "veille.sqlite3")
    ]) == 0
    assert maintenant_recu == datetime(2026, 12, 9, 23, 30, tzinfo=timezone.utc)
    assert (tmp_path / "2026-12-10" / "rapport.md").read_text().startswith(
        "# Rapport de collecte — 2026-12-10"
    )


def test_cli_deux_collectes_puis_statistiques(monkeypatch, tmp_path: Path, capsys):
    class DateHeureFactice(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 9, 8, tzinfo=timezone.utc)

    source = _source("x")
    articles = [
        Article(source_id="x", titre="Sans date", url="https://x.test/sans-date"),
        Article(
            source_id="x",
            titre="Récent",
            url="https://x.test/recent?utm_source=test",
            date=MAINTENANT - timedelta(days=2),
        ),
    ]
    resultats = [ResultatSource(source_id="x", statut="OK", nb_articles=2)]
    base = tmp_path / "veille.sqlite3"
    sortie = tmp_path / "sorties"
    monkeypatch.setattr(commande, "datetime", DateHeureFactice)
    monkeypatch.setattr(commande, "charger_sources", lambda _p: [source])
    monkeypatch.setattr(commande, "collecter_tout", lambda *_a, **_k: (articles, resultats))

    arguments = ["collecter", "--sortie", str(sortie), "--base", str(base)]
    assert commande.main(arguments) == 0
    nouveautes = sortie / "2026-12-09" / "nouveautes.json"
    assert len(json.loads(nouveautes.read_text())) == 2
    assert "| Nouveaux |" in (sortie / "2026-12-09" / "rapport.md").read_text()

    assert commande.main(arguments) == 0
    assert json.loads(nouveautes.read_text()) == []

    assert commande.main(["stats", "--base", str(base)]) == 0
    sortie_standard = capsys.readouterr().out
    assert "2 articles" in sortie_standard
    assert "2 collectes" in sortie_standard


def test_stats_base_absente_retourne_2_sans_creer_de_fichier(tmp_path: Path, capsys):
    chemin = tmp_path / "absente" / "veille.sqlite3"

    assert commande.main(["stats", "--base", str(chemin)]) == 2

    assert not chemin.exists()
    assert "base SQLite introuvable" in capsys.readouterr().err

    base = ouvrir_base(chemin)
    base.close()
    assert commande.main(["stats", "--base", str(chemin)]) == 0
    sortie = capsys.readouterr().out
    assert "0 article\n" in sortie
    assert "0 collecte\n" in sortie


def _extraire_cinq_fixtures_reelles() -> tuple[list[Source], list[Article], list[ResultatSource]]:
    fichiers = {
        "openai-news": "openai-news.xml",
        "simon-willison": "simon-willison.xml",
        "hacker-news": "hacker-news.json",
        "mcp-registry": "mcp-registry.json",
        "skills-sh": "skills-sh.html",
    }
    toutes = {source.id: source for source in charger_sources(RACINE / "sources.yaml")}
    sources: list[Source] = []
    articles: list[Article] = []
    resultats: list[ResultatSource] = []
    for identifiant, fichier in fichiers.items():
        source = toutes[identifiant]
        if identifiant == "mcp-registry":
            source = source.model_copy(update={
                "parametres": {**source.parametres, "max_pages": 1},
            })
        contenu = (FIXTURES / fichier).read_bytes()
        serveur = Serveur({
            str(httpx.URL(source.url).copy_with(query=None)): httpx.Response(200, content=contenu),
        })
        with ClientVeille(transport=httpx.MockTransport(serveur), attente_s=0) as client:
            extraits = collecteur_pour(source)(source, client, MAINTENANT)
        sources.append(source)
        articles.extend(extraits)
        resultats.append(ResultatSource(
            source_id=identifiant,
            statut="OK",
            nb_articles=len(extraits),
        ))
    return sources, articles, resultats


def test_cli_deux_collectes_sur_cinq_fixtures_reelles_dedoublonne_mcp(monkeypatch, tmp_path: Path):
    class DateHeureFactice(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 9, 8, tzinfo=timezone.utc)

    sources, articles, resultats = _extraire_cinq_fixtures_reelles()
    donnees_mcp = json.loads((FIXTURES / "mcp-registry.json").read_text())
    noms_mcp = {entree["server"]["name"] for entree in donnees_mcp["servers"]}
    chemin_base = tmp_path / "veille.sqlite3"
    sortie = tmp_path / "sorties"
    monkeypatch.setattr(commande, "datetime", DateHeureFactice)
    monkeypatch.setattr(commande, "charger_sources", lambda _p: sources)
    monkeypatch.setattr(commande, "collecter_tout", lambda *_a, **_k: (articles, resultats))
    arguments = ["collecter", "--sortie", str(sortie), "--base", str(chemin_base)]

    assert commande.main(arguments) == 0
    nouveautes = json.loads((sortie / "2026-12-09" / "nouveautes.json").read_text())
    assert nouveautes
    assert all(
        article["date"] is None
        or MAINTENANT - timedelta(days=7)
        <= datetime.fromisoformat(article["date"].replace("Z", "+00:00"))
        <= MAINTENANT + timedelta(days=1)
        for article in nouveautes
    )
    base = ouvrir_base(chemin_base)
    assert base.execute(
        "SELECT COUNT(*) FROM articles WHERE source_origine = 'mcp-registry'"
    ).fetchone()[0] == len(noms_mcp)
    base.close()

    assert commande.main(arguments) == 0
    assert json.loads((sortie / "2026-12-09" / "nouveautes.json").read_text()) == []
