"""Adaptateur paginé du registre MCP officiel."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import ClientVeille
from veille.modeles import Article, Source


def _date_iso(valeur: str | None) -> datetime | None:
    if not valeur:
        return None
    try:
        date = datetime.fromisoformat(valeur.replace("Z", "+00:00"))
    except ValueError:
        return None
    return date if date.tzinfo else date.replace(tzinfo=timezone.utc)


def _premiere_date(meta: dict, serveur: dict) -> datetime | None:
    officiel = meta.get("io.modelcontextprotocol.registry/official", {})
    for valeur in (
        officiel.get("updatedAt"), officiel.get("publishedAt"),
        serveur.get("updatedAt"), serveur.get("publishedAt"),
    ):
        date = _date_iso(valeur)
        if date:
            return date
    return None


def collecter(source: Source, client: ClientVeille, maintenant: datetime) -> list[Article]:
    """Suit le curseur du registre MCP sans dépasser ``max_pages``."""
    configuration = source.parametres
    depuis = maintenant - timedelta(hours=int(configuration.get("fenetre_heures", 48)))
    depuis_utc = depuis.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    curseur: str | None = None
    articles: list[Article] = []

    for _ in range(max(0, int(configuration.get("max_pages", 5)))):
        parametres = {"limit": configuration.get("limit", 100), "updated_since": depuis_utc}
        if curseur:
            parametres[str(configuration.get("cursor_param", "cursor"))] = curseur
        reponse = client.get(source.url, navigateur=source.user_agent_navigateur, params=parametres)
        if reponse.status_code >= 400:
            raise ErreurCollecte(f"HTTP {reponse.status_code} pour le registre MCP", http=reponse.status_code)
        try:
            donnees = reponse.json()
        except ValueError as erreur:
            raise ErreurCollecte("réponse JSON du registre MCP illisible") from erreur

        for entree in donnees.get("servers", []):
            serveur = entree.get("server", entree)
            nom = serveur.get("name")
            if not nom:
                continue
            depot = serveur.get("repository") or {}
            url = depot.get("url") or serveur.get("websiteUrl")
            if not url:
                url = f"https://registry.modelcontextprotocol.io/v0/servers/{quote(nom, safe='')}"
            articles.append(Article(
                source_id=source.id,
                titre=nom,
                url=url,
                date=_premiere_date(entree.get("_meta", {}), serveur),
                resume=serveur.get("description"),
                extra={"version": serveur.get("version")},
            ))

        curseur = (donnees.get("metadata") or {}).get("nextCursor")
        if not curseur:
            break
    return articles
