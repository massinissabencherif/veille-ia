"""Adaptateur des catalogues Markdown au format llms-full.txt."""

from __future__ import annotations

import re
from datetime import datetime

from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import ClientVeille
from veille.modeles import Article, Source

_TITRE_SECTION = re.compile(r"^##\s+(.+?)\s*$")
_ENTREE = re.compile(r"^-\s+\[([^]]+)]\((https://[^)]+)\)(?::\s*(.*))?$")
_SECTIONS_CATALOGUE = {
    "top skills": "skill",
    "top mcp servers": "mcp",
    "top marketplaces": "marketplace",
    "top plugins": "plugin",
}


def collecter(source: Source, client: ClientVeille, maintenant: datetime) -> list[Article]:
    """Transforme les listes des sections de catalogue en articles."""
    del maintenant
    reponse = client.get(source.url, navigateur=source.user_agent_navigateur)
    if reponse.status_code >= 400:
        raise ErreurCollecte(f"HTTP {reponse.status_code} pour llms.txt", http=reponse.status_code)

    categorie: str | None = None
    articles: list[Article] = []
    vus: set[str] = set()
    for ligne in reponse.text.splitlines():
        titre_section = _TITRE_SECTION.match(ligne)
        if titre_section:
            section = titre_section.group(1).strip().lower()
            categorie = next(
                (valeur for prefixe, valeur in _SECTIONS_CATALOGUE.items() if section.startswith(prefixe)),
                None,
            )
            continue
        if not categorie:
            continue
        entree = _ENTREE.match(ligne)
        if not entree or entree.group(2) in vus:
            continue
        vus.add(entree.group(2))
        articles.append(Article(
            source_id=source.id,
            titre=entree.group(1),
            url=entree.group(2),
            resume=entree.group(3) or None,
            extra={"categorie": categorie},
        ))
    if not articles:
        raise ErreurCollecte("structure llms.txt inexploitable : aucune entrée de catalogue trouvée")
    return articles
