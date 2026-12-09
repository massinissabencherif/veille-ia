"""Commande ``python -m veille``."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from veille.base import enregistrer_collecte, ouvrir_base, statistiques
from veille.collecte import collecter_tout
from veille.http import ClientVeille
from veille.rapport import ecrire_sortie, rapport_markdown
from veille.sources import charger_sources


def _analyseur() -> argparse.ArgumentParser:
    analyseur = argparse.ArgumentParser(prog="python -m veille")
    commandes = analyseur.add_subparsers(dest="commande", required=True)
    collecte = commandes.add_parser("collecter", help="collecter les sources actives")
    collecte.add_argument("--source", help="ne collecter que cet identifiant")
    collecte.add_argument("--sortie", type=Path, default=Path("data"), help="dossier des sorties")
    collecte.add_argument("--sources", type=Path, default=Path("sources.yaml"), help="fichier des sources")
    collecte.add_argument("--base", type=Path, default=Path("data/veille.sqlite3"), help="base SQLite")
    stats = commandes.add_parser("stats", help="afficher les statistiques de la base")
    stats.add_argument("--base", type=Path, default=Path("data/veille.sqlite3"), help="base SQLite")
    return analyseur


def _afficher_statistiques(chemin: Path) -> None:
    base = ouvrir_base(chemin)
    try:
        bilan = statistiques(base)
    finally:
        base.close()

    nombre_articles = bilan["nombre_articles"]
    print(f"{nombre_articles} {_accord(nombre_articles, 'article', 'articles')}")
    for source_id, nombre in bilan["articles_par_source"].items():
        print(f"- {source_id} : {nombre}")
    nombre_collectes = bilan["nombre_collectes"]
    print(f"{nombre_collectes} {_accord(nombre_collectes, 'collecte', 'collectes')}")
    derniere = bilan["derniere_collecte"]
    if derniere is None:
        print("Dernière collecte : aucune")
    else:
        print(
            f"Dernière collecte : {derniere['jour']} — "
            f"{derniere['nombre_sources_ok']} "
            f"{_accord(derniere['nombre_sources_ok'], 'source', 'sources')} OK, "
            f"{derniere['nombre_nouveaux']} "
            f"{_accord(derniere['nombre_nouveaux'], 'nouveauté', 'nouveautés')}"
        )


def _accord(nombre: int, singulier: str, pluriel: str) -> str:
    return pluriel if nombre > 1 else singulier


def main(argv: list[str] | None = None) -> int:
    """Exécute la commande et renvoie son code de sortie."""
    arguments = _analyseur().parse_args(argv)
    if arguments.commande == "stats":
        if not arguments.base.is_file():
            print(f"Erreur : base SQLite introuvable : {arguments.base}", file=sys.stderr)
            return 2
        _afficher_statistiques(arguments.base)
        return 0

    sources = charger_sources(arguments.sources)
    maintenant = datetime.now(timezone.utc)
    jour = maintenant.astimezone().date()
    with ClientVeille() as client:
        articles, resultats = collecter_tout(sources, client, maintenant, seulement=arguments.source)
    fin = datetime.now(timezone.utc)
    base = ouvrir_base(arguments.base)
    try:
        bilan = enregistrer_collecte(
            base,
            articles,
            resultats,
            maintenant,
            jour,
            fin=fin,
        )
    finally:
        base.close()
    rapport = rapport_markdown(
        resultats,
        sources,
        jour,
        nouveaux_par_source=bilan.nouveaux_par_source,
        nombre_nouveaux=len(bilan.nouveaux),
        deja_vus=bilan.deja_vus,
    )
    sous_dossier = ecrire_sortie(
        arguments.sortie,
        jour,
        articles,
        resultats,
        rapport,
        nouveaux=bilan.nouveaux,
        maintenant=maintenant,
    )
    nombre_ok = sum(resultat.statut == "OK" for resultat in resultats)
    print(sous_dossier / "rapport.md")
    print(
        f"{nombre_ok} / {len(resultats)} "
        f"{_accord(len(resultats), 'source', 'sources')} OK"
    )
    return int(bool(resultats) and all(resultat.statut == "KO" for resultat in resultats))


if __name__ == "__main__":
    raise SystemExit(main())
