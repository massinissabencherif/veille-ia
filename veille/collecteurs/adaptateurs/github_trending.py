"""Adaptateur de la page GitHub Trending."""

from __future__ import annotations

import re
from datetime import datetime

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from veille.collecteurs._outils import url_http
from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import ClientVeille
from veille.modeles import Article, Source


def _texte(noeud) -> str | None:
    return noeud.text(separator=" ", strip=True) if noeud else None


def collecter(source: Source, client: ClientVeille, maintenant: datetime) -> list[Article]:
    """Extrait les dépôts tendance dont le nom ou la description mentionne l'IA."""
    del maintenant
    reponse = client.get(source.url, navigateur=source.user_agent_navigateur)
    if reponse.status_code >= 400:
        raise ErreurCollecte(f"HTTP {reponse.status_code} pour GitHub Trending", http=reponse.status_code)

    configuration = source.parametres
    mots = configuration.get("mots_cles_filtre_ia", [])
    motifs = [re.compile(rf"(?<!\w){re.escape(str(mot))}s?(?!\w)", re.IGNORECASE) for mot in mots]
    document = HTMLParser(reponse.text)
    blocs = document.css(configuration.get("selecteur_item", "article.Box-row"))
    if reponse.text.strip() and not blocs:
        raise ErreurCollecte("structure GitHub Trending inexploitable : aucun bloc de dépôt trouvé")
    articles: list[Article] = []
    for bloc in blocs:
        lien = bloc.css_first(configuration.get("selecteur_lien", "h2 a[href]"))
        href = lien.attributes.get("href") if lien else None
        nom = _texte(lien)
        description = _texte(bloc.css_first(configuration.get("selecteur_description", "p")))
        url = url_http(source.url, href)
        if not url or not nom or not any(m.search(f"{nom} {description or ''}") for m in motifs):
            continue
        langage = _texte(bloc.css_first(configuration.get("selecteur_langage", "span[itemprop='programmingLanguage']")))
        etoiles_texte = _texte(bloc.css_first(configuration.get("selecteur_stars_jour", "span.float-sm-right")))
        nombres = re.findall(r"[\d,.]+", etoiles_texte or "")
        etoiles = int(re.sub(r"\D", "", nombres[0])) if nombres and re.sub(r"\D", "", nombres[0]) else None
        articles.append(Article(
            source_id=source.id,
            titre=nom,
            url=url,
            resume=description,
            extra={"langage": langage, "etoiles_du_jour": etoiles},
        ))
    return articles
