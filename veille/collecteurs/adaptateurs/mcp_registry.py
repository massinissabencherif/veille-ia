"""Adaptateur paginé du registre MCP officiel."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from veille.collecteurs._outils import date_iso_utc, texte_sans_html, url_http
from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import ClientVeille
from veille.modeles import Article, Source


def _meta_officielle(meta: object) -> dict:
    meta = meta if isinstance(meta, dict) else {}
    officiel = meta.get("io.modelcontextprotocol.registry/official")
    return officiel if isinstance(officiel, dict) else {}


def _premiere_date(meta: object, serveur: dict) -> datetime | None:
    officiel = _meta_officielle(meta)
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
    articles_par_nom: dict[str, tuple[Article, tuple[bool, datetime, str]]] = {}
    max_pages = max(0, int(configuration.get("max_pages", 5)))
    pause_s = max(0.0, float(configuration.get("pause_s", 0)))

    for numero_page in range(max_pages):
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
            depot_url = url_http(source.url, depot.get("url"))
            site_url = url_http(source.url, serveur.get("websiteUrl"))
            date = _premiere_date(entree.get("_meta", {}), serveur)
            article = Article(
                source_id=source.id,
                titre=nom,
                url=f"https://registry.modelcontextprotocol.io/v0/servers/{quote(nom, safe='')}",
                date=date,
                resume=texte_sans_html(serveur.get("description")),
                extra={
                    "version": serveur.get("version"),
                    "depot": depot_url,
                    "site": site_url,
                },
            )
            officiel = _meta_officielle(entree.get("_meta", {}))
            cle_version = (
                officiel.get("isLatest") is True,
                date or datetime.min.replace(tzinfo=timezone.utc),
                str(serveur.get("version") or ""),
            )
            precedent = articles_par_nom.get(nom)
            if precedent is None or cle_version > precedent[1]:
                articles_par_nom[nom] = (article, cle_version)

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
        if pause_s and numero_page + 1 < max_pages:
            time.sleep(pause_s)
    else:
        if curseur:
            suffixe = "page" if max_pages == 1 else "pages"
            client.derniere_remarque = f"plafond de {max_pages} {suffixe} atteint"
    return [article for article, _cle in articles_par_nom.values()]
