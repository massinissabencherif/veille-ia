"""Adaptateur de l'annuaire de compétences skills.sh."""

from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import ClientVeille
from veille.modeles import Article, Source

_COMPETENCE_EMBARQUEE = re.compile(
    r'\{\\"source\\":\\"(?P<source>[^"\\]+)\\",'
    r'\\"skillId\\":\\"(?P<identifiant>[^"\\]+)\\",'
    r'\\"name\\":\\"(?P<nom>[^"\\]+)\\",'
    r'\\"installs\\":(?P<installations>\d+)'
)
_CHEMIN_COMPETENCE = re.compile(r"^/[^/]+/[^/]+/[^/?#]+$")


def _depuis_donnees_embarquees(source: Source, html: str) -> list[Article]:
    articles: list[Article] = []
    vus: set[str] = set()
    for correspondance in _COMPETENCE_EMBARQUEE.finditer(html):
        depot = correspondance.group("source")
        identifiant = correspondance.group("identifiant")
        url = urljoin(source.url.rstrip("/") + "/", f"{depot}/{identifiant}")
        if url in vus:
            continue
        vus.add(url)
        articles.append(Article(
            source_id=source.id,
            titre=correspondance.group("nom"),
            url=url,
            extra={
                "auteur": depot.split("/", 1)[0],
                "depot": depot,
                "installations": int(correspondance.group("installations")),
            },
        ))
    return articles


def _depuis_dom(source: Source, html: str) -> list[Article]:
    articles: list[Article] = []
    vus: set[str] = set()
    for lien in HTMLParser(html).css("a[href]"):
        href = lien.attributes.get("href", "")
        if not _CHEMIN_COMPETENCE.fullmatch(urlsplit(href).path):
            continue
        url = urljoin(source.url.rstrip("/") + "/", href.lstrip("/"))
        if url in vus:
            continue
        vus.add(url)
        morceaux = urlsplit(url).path.strip("/").split("/")
        articles.append(Article(
            source_id=source.id,
            titre=morceaux[-1],
            url=url,
            extra={"auteur": morceaux[0], "depot": "/".join(morceaux[:2])},
        ))
    return articles


def collecter(source: Source, client: ClientVeille, maintenant: datetime) -> list[Article]:
    """Lit les données Next.js embarquées, avec repli sur les liens SSR fiables."""
    del maintenant
    reponse = client.get(source.url, navigateur=source.user_agent_navigateur)
    if reponse.status_code >= 400:
        raise ErreurCollecte(f"HTTP {reponse.status_code} pour skills.sh", http=reponse.status_code)
    articles = _depuis_donnees_embarquees(source, reponse.text) or _depuis_dom(source, reponse.text)
    if not articles:
        raise ErreurCollecte("structure skills.sh inexploitable : aucune compétence fiable trouvée")
    return articles
