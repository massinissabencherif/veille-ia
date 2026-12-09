"""Production du rapport Markdown et des sorties quotidiennes."""

from __future__ import annotations

import json
from datetime import date, datetime, time, timezone
from pathlib import Path

from veille.modeles import Article, ResultatSource, Source


def _cellule(valeur: object | None) -> str:
    if valeur is None or valeur == "":
        return "—"
    return str(valeur).replace("|", "\\|").replace("\n", " ")


def _accord(nombre: int, singulier: str, pluriel: str) -> str:
    return pluriel if nombre > 1 else singulier


def rapport_markdown(
    resultats: list[ResultatSource],
    sources: list[Source],
    date: date,
    nouveaux_par_source: dict[str, int] | None = None,
    nombre_nouveaux: int = 0,
    deja_vus: int = 0,
) -> str:
    """Construit un bilan lisible de chaque source traitée et des sources inactives."""
    par_id = {source.id: source for source in sources}
    nouveaux_par_source = nouveaux_par_source or {}
    nombre_ok = sum(resultat.statut == "OK" for resultat in resultats)
    libelle_nouveaute = _accord(nombre_nouveaux, "nouveauté", "nouveautés")
    libelle_vue = _accord(deja_vus, "déjà vue", "déjà vues")
    lignes = [
        f"# Rapport de collecte — {date.isoformat()}",
        "",
        f"**{nombre_ok} / {len(resultats)} OK**",
        "",
        "| Source | Statut | HTTP | Articles | Nouveaux | Durée (ms) | Remarque | Erreur |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- | --- |",
    ]
    for resultat in resultats:
        source = par_id.get(resultat.source_id)
        nom = source.nom if source else resultat.source_id
        lignes.append(
            f"| {_cellule(nom)} | {resultat.statut} | {_cellule(resultat.http)} | "
            f"{resultat.nb_articles} | {nouveaux_par_source.get(resultat.source_id, 0)} | "
            f"{resultat.duree_ms} | {_cellule(resultat.remarque)} | "
            f"{_cellule(resultat.erreur)} |"
        )

    lignes.extend([
        "",
        f"**{nombre_nouveaux} {libelle_nouveaute} ({deja_vus} {libelle_vue})**",
    ])

    inactives = [source for source in sources if not source.actif]
    if inactives:
        lignes.extend(["", "## Sources inactives", ""])
        lignes.extend(f"- **INACTIVE** — {source.nom} (`{source.id}`)" for source in inactives)
    return "\n".join(lignes) + "\n"


def ecrire_sortie(
    dossier: Path,
    date: date,
    articles: list[Article],
    resultats: list[ResultatSource],
    rapport: str,
    nouveaux: list[Article] | None = None,
    maintenant: datetime | None = None,
) -> Path:
    """Écrit les articles, les nouveautés triées et le rapport quotidien."""
    del resultats
    sous_dossier = Path(dossier) / date.isoformat()
    sous_dossier.mkdir(parents=True, exist_ok=True)
    donnees = [article.model_dump(mode="json") for article in articles]
    (sous_dossier / "articles.json").write_text(
        json.dumps(donnees, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    maintenant = maintenant or datetime.combine(date, time.min, tzinfo=timezone.utc)
    nouveautes_triees = sorted(
        nouveaux or [],
        key=lambda article: article.date or maintenant,
        reverse=True,
    )
    donnees_nouvelles = [article.model_dump(mode="json") for article in nouveautes_triees]
    (sous_dossier / "nouveautes.json").write_text(
        json.dumps(donnees_nouvelles, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (sous_dossier / "rapport.md").write_text(rapport, encoding="utf-8")
    return sous_dossier
