"""Adaptateur de l'API Hacker News d'Algolia."""

from __future__ import annotations

from datetime import datetime, timedelta
from urllib.parse import quote

from veille.collecteurs._outils import date_iso_utc, texte_sans_html, url_http
from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import ClientVeille
from veille.modeles import Article, Source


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
            donnees = reponse.json()
        except ValueError as erreur:
            raise ErreurCollecte("réponse JSON Hacker News illisible") from erreur
        if not isinstance(donnees, dict) or not isinstance(donnees.get("hits"), list):
            raise ErreurCollecte("réponse JSON Hacker News de forme inattendue")

        for hit in donnees["hits"]:
            if not isinstance(hit, dict):
                continue
            identifiant = str(hit.get("objectID") or "").strip()
            titre_brut = hit.get("title")
            titre = titre_brut.strip() if isinstance(titre_brut, str) else ""
            if not identifiant or not titre or identifiant in vus:
                continue
            vus.add(identifiant)
            discussion = f"https://news.ycombinator.com/item?id={quote(identifiant, safe='')}"
            articles.append(Article(
                source_id=source.id,
                titre=titre,
                url=url_http(source.url, hit.get("url")) or discussion,
                date=date_iso_utc(hit.get("created_at")),
                resume=texte_sans_html(hit.get("story_text")),
                extra={
                    "points": hit.get("points"),
                    "commentaires": hit.get("num_comments"),
                    "discussion": discussion,
                },
            ))
    return articles
