"""Collecteur générique de flux RSS et Atom."""

from __future__ import annotations

from datetime import datetime, timezone
from time import struct_time

import feedparser
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import ClientVeille
from veille.modeles import Article, Source


def _date_utc(valeur: struct_time | None) -> datetime | None:
    if not valeur:
        return None
    return datetime(*valeur[:6], tzinfo=timezone.utc)


def _texte_sans_html(valeur: str | None) -> str | None:
    if not valeur:
        return None
    texte = HTMLParser(valeur).text(separator=" ", strip=True)
    # Certains Atom encodent une seconde couche de balises en texte (notamment
    # les descriptions de commits GitHub).
    texte = HTMLParser(texte).text(separator=" ", strip=True)
    texte = texte.replace("<", "").replace(">", "")
    return texte or None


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
    if flux.bozo and not entrees:
        detail = str(getattr(flux, "bozo_exception", "format inconnu"))
        raise ErreurCollecte(f"flux RSS/Atom illisible : {detail}")

    articles: list[Article] = []
    for entree in entrees:
        titre = entree.get("title")
        lien = entree.get("link")
        if not titre or not lien:
            continue
        date = _date_utc(entree.get("published_parsed") or entree.get("updated_parsed"))
        extra = {"auteur": entree["author"]} if entree.get("author") else {}
        articles.append(Article(
            source_id=source.id,
            titre=titre,
            url=lien,
            date=date,
            resume=_texte_sans_html(entree.get("summary")),
            extra=extra,
        ))
    return articles
