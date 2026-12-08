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
        debut = perf_counter()
        try:
            articles = collecteur_pour(source)(source, client, maintenant)
        except RobotsInterdit:
            resultats.append(ResultatSource(
                source_id=source.id,
                statut="KO",
                duree_ms=round((perf_counter() - debut) * 1000),
                erreur="robots.txt interdit",
            ))
        except ErreurCollecte as erreur:
            resultats.append(ResultatSource(
                source_id=source.id,
                statut="KO",
                http=erreur.http,
                duree_ms=round((perf_counter() - debut) * 1000),
                erreur=str(erreur),
            ))
        except Exception as erreur:  # une source défectueuse ne doit jamais arrêter les suivantes
            resultats.append(ResultatSource(
                source_id=source.id,
                statut="KO",
                duree_ms=round((perf_counter() - debut) * 1000),
                erreur=f"{type(erreur).__name__}: {erreur}",
            ))
        else:
            tous_les_articles.extend(articles)
            resultats.append(ResultatSource(
                source_id=source.id,
                statut="OK" if articles else "VIDE",
                nb_articles=len(articles),
                duree_ms=round((perf_counter() - debut) * 1000),
            ))
    return tous_les_articles, resultats
