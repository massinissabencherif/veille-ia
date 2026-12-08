"""Commande ``python -m veille``."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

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
    return analyseur


def main(argv: list[str] | None = None) -> int:
    """Exécute la commande et renvoie son code de sortie."""
    arguments = _analyseur().parse_args(argv)
    sources = charger_sources(arguments.sources)
    maintenant = datetime.now(timezone.utc)
    jour = datetime.now().astimezone().date()
    with ClientVeille() as client:
        articles, resultats = collecter_tout(sources, client, maintenant, seulement=arguments.source)
    rapport = rapport_markdown(resultats, sources, jour)
    sous_dossier = ecrire_sortie(arguments.sortie, jour, articles, resultats, rapport)
    nombre_ok = sum(resultat.statut == "OK" for resultat in resultats)
    print(sous_dossier / "rapport.md")
    print(f"{nombre_ok} / {len(resultats)} sources OK")
    return int(bool(resultats) and all(resultat.statut == "KO" for resultat in resultats))


if __name__ == "__main__":
    raise SystemExit(main())
