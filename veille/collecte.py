"""Orchestration séquentielle et isolée de toutes les sources."""

from __future__ import annotations

from datetime import datetime
from time import perf_counter

from veille.collecteurs import collecteur_pour
from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import ClientVeille, RobotsInterdit
from veille.modeles import Article, ResultatSource, Source


def collecter_tout(
    sources: list[Source],
    client: ClientVeille,
    maintenant: datetime,
    seulement: str | None = None,
) -> tuple[list[Article], list[ResultatSource]]:
    """Collecte les sources actives une à une, sans propager l'échec de l'une d'elles."""
    if seulement is not None and not any(source.id == seulement for source in sources):
        raise ValueError(f"source inconnue : {seulement}")
    a_traiter = [source for source in sources if source.actif and (seulement is None or source.id == seulement)]
    tous_les_articles: list[Article] = []
    resultats: list[ResultatSource] = []

    for source in a_traiter:
        client.dernier_statut = None
        client.derniere_remarque = None
        debut = perf_counter()
        try:
            articles = collecteur_pour(source)(source, client, maintenant)
        except RobotsInterdit:
            resultats.append(ResultatSource(
                source_id=source.id,
                statut="KO",
                http=client.dernier_statut,
                duree_ms=round((perf_counter() - debut) * 1000),
                erreur="robots.txt interdit",
                remarque=client.derniere_remarque,
            ))
        except ErreurCollecte as erreur:
            resultats.append(ResultatSource(
                source_id=source.id,
                statut="KO",
                http=erreur.http if erreur.http is not None else client.dernier_statut,
                duree_ms=round((perf_counter() - debut) * 1000),
                erreur=str(erreur),
                remarque=client.derniere_remarque,
            ))
        except Exception as erreur:  # une source défectueuse ne doit jamais arrêter les suivantes
            resultats.append(ResultatSource(
                source_id=source.id,
                statut="KO",
                http=client.dernier_statut,
                duree_ms=round((perf_counter() - debut) * 1000),
                erreur=f"{type(erreur).__name__}: {erreur}",
                remarque=client.derniere_remarque,
            ))
        else:
            tous_les_articles.extend(articles)
            resultats.append(ResultatSource(
                source_id=source.id,
                statut="OK" if articles else "VIDE",
                http=client.dernier_statut,
                nb_articles=len(articles),
                duree_ms=round((perf_counter() - debut) * 1000),
                remarque=client.derniere_remarque,
            ))
    return tous_les_articles, resultats
