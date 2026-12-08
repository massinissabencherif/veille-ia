"""Chargement et validation de sources.yaml."""

from __future__ import annotations

from pathlib import Path

import yaml

from veille.modeles import Source


def charger_sources(chemin: Path) -> list[Source]:
    """Lit et valide le fichier des sources ; lève ValueError si un identifiant est dupliqué."""
    donnees = yaml.safe_load(Path(chemin).read_text(encoding="utf-8")) or []
    sources = [Source(**entree) for entree in donnees]
    vus: set[str] = set()
    for source in sources:
        if source.id in vus:
            raise ValueError(f"identifiant de source dupliqué : {source.id}")
        vus.add(source.id)
    return sources
