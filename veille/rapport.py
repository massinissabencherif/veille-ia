"""Production du rapport Markdown et des sorties quotidiennes."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from veille.modeles import Article, ResultatSource, Source


def _cellule(valeur: object | None) -> str:
    if valeur is None or valeur == "":
        return "—"
    return str(valeur).replace("|", "\\|").replace("\n", " ")


def rapport_markdown(resultats: list[ResultatSource], sources: list[Source], date: date) -> str:
    """Construit un bilan lisible de chaque source traitée et des sources inactives."""
    par_id = {source.id: source for source in sources}
    nombre_ok = sum(resultat.statut == "OK" for resultat in resultats)
    lignes = [
        f"# Rapport de collecte — {date.isoformat()}",
        "",
        f"**{nombre_ok} / {len(resultats)} OK**",
        "",
        "| Source | Statut | HTTP | Articles | Durée (ms) | Remarque | Erreur |",
        "| --- | --- | ---: | ---: | ---: | --- | --- |",
    ]
    for resultat in resultats:
        source = par_id.get(resultat.source_id)
        nom = source.nom if source else resultat.source_id
        lignes.append(
            f"| {_cellule(nom)} | {resultat.statut} | {_cellule(resultat.http)} | "
            f"{resultat.nb_articles} | {resultat.duree_ms} | {_cellule(resultat.remarque)} | "
            f"{_cellule(resultat.erreur)} |"
        )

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
) -> Path:
    """Écrit les articles JSON et le rapport dans le sous-dossier daté."""
    del resultats
    sous_dossier = Path(dossier) / date.isoformat()
    sous_dossier.mkdir(parents=True, exist_ok=True)
    donnees = [article.model_dump(mode="json") for article in articles]
    (sous_dossier / "articles.json").write_text(
        json.dumps(donnees, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (sous_dossier / "rapport.md").write_text(rapport, encoding="utf-8")
    return sous_dossier
