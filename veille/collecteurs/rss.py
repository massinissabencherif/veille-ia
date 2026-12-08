"""Collecteur générique de flux RSS et Atom."""

from __future__ import annotations

from datetime import datetime, timezone
from time import struct_time

import feedparser

from veille.collecteurs._outils import texte_sans_html, url_http
from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import ClientVeille
from veille.modeles import Article, Source


def _date_utc(valeur: struct_time | None) -> datetime | None:
    if not valeur:
        return None
    try:
        return datetime(*valeur[:6], tzinfo=timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def collecter(source: Source, client: ClientVeille, maintenant: datetime) -> list[Article]:
    """Télécharge et convertit les entrées valides d'un flux RSS ou Atom."""
    del maintenant
    reponse = client.get(
        source.url,
        navigateur=source.user_agent_navigateur,
        en_tetes={"Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.8"},
    )
    if reponse.status_code >= 400:
        raise ErreurCollecte(f"HTTP {reponse.status_code} pour {source.url}", http=reponse.status_code)

    flux = feedparser.parse(reponse.content)
    entrees = flux.entries
    if not entrees and (flux.bozo or not flux.get("version")):
        detail = str(getattr(flux, "bozo_exception", "format inconnu"))
        raise ErreurCollecte(f"flux RSS/Atom illisible : {detail}")

    articles: list[Article] = []
    for entree in entrees:
        titre_brut = entree.get("title")
        titre = titre_brut.strip() if isinstance(titre_brut, str) else ""
        lien = url_http(source.url, entree.get("link"))
        if not titre or not lien:
            continue
        date = _date_utc(entree.get("published_parsed") or entree.get("updated_parsed"))
        extra = {"auteur": entree["author"]} if entree.get("author") else {}
        articles.append(Article(
            source_id=source.id,
            titre=titre,
            url=lien,
            date=date,
            resume=texte_sans_html(entree.get("summary")),
            extra=extra,
        ))
    return articles
