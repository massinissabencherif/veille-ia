"""Adaptateur paginé du registre MCP officiel."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from veille.collecteurs._outils import date_iso_utc, texte_sans_html, url_http
from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import ClientVeille
from veille.modeles import Article, Source


def _premiere_date(meta: object, serveur: dict) -> datetime | None:
    meta = meta if isinstance(meta, dict) else {}
    officiel = meta.get("io.modelcontextprotocol.registry/official")
    officiel = officiel if isinstance(officiel, dict) else {}
    for valeur in (
        officiel.get("updatedAt"), officiel.get("publishedAt"),
        serveur.get("updatedAt"), serveur.get("publishedAt"),
    ):
        date = date_iso_utc(valeur)
        if date:
            return date
    return None


def collecter(source: Source, client: ClientVeille, maintenant: datetime) -> list[Article]:
    """Suit le curseur du registre MCP sans dépasser ``max_pages``."""
    configuration = source.parametres
    depuis = maintenant - timedelta(hours=int(configuration.get("fenetre_heures", 48)))
    depuis_utc = depuis.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    curseur: str | None = None
    curseurs_vus: set[str] = set()
    articles: list[Article] = []
    max_pages = max(0, int(configuration.get("max_pages", 5)))

    for _ in range(max_pages):
        parametres = {"limit": configuration.get("limit", 100), "updated_since": depuis_utc}
        if curseur:
            if curseur in curseurs_vus:
                break
            curseurs_vus.add(curseur)
            parametres[str(configuration.get("cursor_param", "cursor"))] = curseur
        reponse = client.get(source.url, navigateur=source.user_agent_navigateur, params=parametres)
        if reponse.status_code >= 400:
            raise ErreurCollecte(f"HTTP {reponse.status_code} pour le registre MCP", http=reponse.status_code)
        try:
            donnees = reponse.json()
        except ValueError as erreur:
            raise ErreurCollecte("réponse JSON du registre MCP illisible") from erreur
        if not isinstance(donnees, dict) or not isinstance(donnees.get("servers"), list):
            raise ErreurCollecte("réponse JSON du registre MCP de forme inattendue")

        for entree in donnees["servers"]:
            if not isinstance(entree, dict):
                continue
            serveur = entree.get("server", entree)
            if not isinstance(serveur, dict):
                continue
            nom_brut = serveur.get("name")
            nom = nom_brut.strip() if isinstance(nom_brut, str) else ""
            if not nom:
                continue
            depot = serveur.get("repository")
            depot = depot if isinstance(depot, dict) else {}
            url = url_http(source.url, depot.get("url")) or url_http(source.url, serveur.get("websiteUrl"))
            if not url:
                url = f"https://registry.modelcontextprotocol.io/v0/servers/{quote(nom, safe='')}"
            articles.append(Article(
                source_id=source.id,
                titre=nom,
                url=url,
                date=_premiere_date(entree.get("_meta", {}), serveur),
                resume=texte_sans_html(serveur.get("description")),
                extra={"version": serveur.get("version")},
            ))

        metadata = donnees.get("metadata") or {}
        if not isinstance(metadata, dict):
            raise ErreurCollecte("réponse JSON du registre MCP de forme inattendue : metadata invalide")
        prochain = metadata.get("nextCursor")
        if prochain is not None and not isinstance(prochain, str):
            raise ErreurCollecte("réponse JSON du registre MCP de forme inattendue : curseur invalide")
        curseur = prochain.strip() if isinstance(prochain, str) and prochain.strip() else None
        if not curseur:
            break
        if curseur in curseurs_vus:
            break
    else:
        if curseur:
            suffixe = "page" if max_pages == 1 else "pages"
            client.derniere_remarque = f"plafond de {max_pages} {suffixe} atteint"
    return articles
