"""Sélection du collecteur adapté à une source."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from veille.collecteurs import rss
from veille.collecteurs.adaptateurs import github_trending, hn_algolia, llms_txt, mcp_registry, skills_sh
from veille.http import ClientVeille
from veille.modeles import Article, Source

Collecteur = Callable[[Source, ClientVeille, datetime], list[Article]]

_ADAPTATEURS: dict[str, Collecteur] = {
    "github_trending": github_trending.collecter,
    "hn_algolia": hn_algolia.collecter,
    "llms_txt": llms_txt.collecter,
    "mcp_registry": mcp_registry.collecter,
    "skills_sh": skills_sh.collecter,
}


def collecteur_pour(source: Source) -> Collecteur:
    """Renvoie le collecteur de ``source`` ou signale un adaptateur inconnu."""
    if source.type == "rss":
        return rss.collecter
    try:
        return _ADAPTATEURS[source.adaptateur or ""]
    except KeyError as erreur:
        raise ValueError(f"adaptateur inconnu : {source.adaptateur or '(absent)'}") from erreur


__all__ = ["Collecteur", "collecteur_pour"]
