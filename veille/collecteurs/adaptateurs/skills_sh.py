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
                "skill_id": identifiant,
                "installations": int(correspondance.group("installations")),
            },
        ))
    return articles


def _filtrer_clones(articles: list[Article], installs_min: int) -> list[Article]:
    """Garde, pour chaque compétence, le clone connu le plus installé."""
    par_nom: dict[str, Article] = {}
    for article in articles:
        installations = article.extra.get("installations")
        if isinstance(installations, int) and installations < installs_min:
            continue
        identifiant = article.extra.get("skill_id")
        nom = identifiant if isinstance(identifiant, str) and identifiant else article.titre
        cle = nom.casefold()
        precedent = par_nom.get(cle)
        installations_precedentes = precedent.extra.get("installations", -1) if precedent else -1
        if precedent is None or (
            isinstance(installations, int) and installations > installations_precedentes
        ):
            par_nom[cle] = article
    return list(par_nom.values())


def _depuis_dom(source: Source, html: str) -> list[Article]:
    articles: list[Article] = []
    vus: set[str] = set()
    hote_source = urlsplit(source.url).netloc.casefold()
    for lien in HTMLParser(html).css("a[href]"):
        href = lien.attributes.get("href") or ""
        if not isinstance(href, str):
            continue
        morceaux_url = urlsplit(href)
        if (morceaux_url.scheme or morceaux_url.netloc) and morceaux_url.netloc.casefold() != hote_source:
            continue
        if not _CHEMIN_COMPETENCE.fullmatch(morceaux_url.path):
            continue
        url = urljoin(source.url, morceaux_url.path)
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
    installs_min = max(0, int(source.parametres.get("installs_min", 0)))
    return _filtrer_clones(articles, installs_min)
