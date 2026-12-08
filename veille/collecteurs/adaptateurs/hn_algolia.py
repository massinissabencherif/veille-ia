"""Adaptateur de l'API Hacker News d'Algolia."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import ClientVeille
from veille.modeles import Article, Source


def _date_iso(valeur: str | None) -> datetime | None:
    if not valeur:
        return None
    date = datetime.fromisoformat(valeur.replace("Z", "+00:00"))
    return date if date.tzinfo else date.replace(tzinfo=timezone.utc)


def _texte(valeur: str | None) -> str | None:
    return HTMLParser(valeur).text(separator=" ", strip=True) if valeur else None


def collecter(source: Source, client: ClientVeille, maintenant: datetime) -> list[Article]:
    """Interroge séparément chaque mot-clé HN et dédoublonne par ``objectID``."""
    parametres = source.parametres
    score_min = int(parametres.get("score_min", 0))
    borne = int((maintenant - timedelta(hours=int(parametres.get("fenetre_heures", 48)))).timestamp())
    vus: set[str] = set()
    articles: list[Article] = []

    for mot_cle in parametres.get("mots_cles_requetes_separees", []):
        reponse = client.get(
            source.url,
            navigateur=source.user_agent_navigateur,
            params={
                "query": mot_cle,
                "tags": parametres.get("tags", "story"),
                "hitsPerPage": parametres.get("hitsPerPage", 50),
                "numericFilters": f"points>={score_min},created_at_i>{borne}",
            },
        )
        if reponse.status_code >= 400:
            raise ErreurCollecte(f"HTTP {reponse.status_code} pour Hacker News", http=reponse.status_code)
        try:
            hits = reponse.json().get("hits", [])
        except ValueError as erreur:
            raise ErreurCollecte("réponse JSON Hacker News illisible") from erreur

        for hit in hits:
            identifiant = str(hit.get("objectID") or "")
            titre = hit.get("title")
            if not identifiant or not titre or identifiant in vus:
                continue
            vus.add(identifiant)
            discussion = f"https://news.ycombinator.com/item?id={identifiant}"
            articles.append(Article(
                source_id=source.id,
                titre=titre,
                url=hit.get("url") or discussion,
                date=_date_iso(hit.get("created_at")),
                resume=_texte(hit.get("story_text")),
                extra={
                    "points": hit.get("points"),
                    "commentaires": hit.get("num_comments"),
                    "discussion": discussion,
                },
            ))
    return articles
