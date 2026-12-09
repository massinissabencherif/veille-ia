"""Persistance SQLite des collectes et calcul des vraies nouveautés."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from veille.modeles import Article, ResultatSource
from veille.urls import normaliser_url


VERSION_SCHEMA = 1


@dataclass
class BilanCollecte:
    """Résultat de la persistance d'une collecte."""

    collecte_id: int
    nouveaux: list[Article]
    nouveaux_par_source: dict[str, int]
    deja_vus: int


_SCHEMA = """
CREATE TABLE IF NOT EXISTS collectes (
    id INTEGER PRIMARY KEY,
    jour TEXT NOT NULL,
    debut TEXT NOT NULL,
    fin TEXT NOT NULL,
    nombre_sources_ok INTEGER NOT NULL,
    nombre_nouveaux INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY,
    url_normalisee TEXT NOT NULL UNIQUE,
    titre TEXT NOT NULL,
    url TEXT NOT NULL,
    resume TEXT,
    date_publication TEXT,
    source_origine TEXT NOT NULL,
    premiere_vue TEXT NOT NULL,
    derniere_vue TEXT NOT NULL,
    extra TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS apparitions (
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    source_id TEXT NOT NULL,
    collecte_id INTEGER NOT NULL REFERENCES collectes(id) ON DELETE CASCADE,
    PRIMARY KEY (article_id, source_id, collecte_id)
);

CREATE INDEX IF NOT EXISTS idx_articles_source_origine ON articles(source_origine);
CREATE INDEX IF NOT EXISTS idx_apparitions_collecte ON apparitions(collecte_id);
"""


def ouvrir_base(chemin: Path) -> sqlite3.Connection:
    """Ouvre une base, crée son dossier et initialise le schéma courant."""
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    base = sqlite3.connect(chemin)
    base.row_factory = sqlite3.Row
    base.execute("PRAGMA foreign_keys = ON")

    version = base.execute("PRAGMA user_version").fetchone()[0]
    if version not in (0, VERSION_SCHEMA):
        base.close()
        raise RuntimeError(
            f"version de schéma SQLite non prise en charge : {version} "
            f"(attendue : {VERSION_SCHEMA})"
        )

    try:
        with base:
            base.executescript(_SCHEMA)
            if version == 0:
                base.execute(f"PRAGMA user_version = {VERSION_SCHEMA}")
    except Exception:
        base.close()
        raise
    return base


def _est_nouveaute(article: Article, maintenant: datetime, fenetre: timedelta) -> bool:
    return article.date is None or maintenant - article.date <= fenetre


def enregistrer_collecte(
    base: sqlite3.Connection,
    articles: list[Article],
    resultats: list[ResultatSource],
    maintenant: datetime,
    jour: date,
    fenetre_nouveaute: timedelta = timedelta(days=7),
) -> BilanCollecte:
    """Enregistre une collecte en une transaction et calcule ses nouveautés."""
    nouveaux: list[Article] = []
    nouveaux_par_source = {resultat.source_id: 0 for resultat in resultats}
    urls_inserees: set[str] = set()
    urls_nouvelles: set[str] = set()
    urls_deja_vues: set[str] = set()
    instant = maintenant.isoformat()

    with base:
        curseur = base.execute(
            """
            INSERT INTO collectes (
                jour, debut, fin, nombre_sources_ok, nombre_nouveaux
            ) VALUES (?, ?, ?, ?, 0)
            """,
            (
                jour.isoformat(),
                instant,
                instant,
                sum(resultat.statut == "OK" for resultat in resultats),
            ),
        )
        collecte_id = int(curseur.lastrowid)

        for article in articles:
            url_normalisee = normaliser_url(article.url)
            ligne = base.execute(
                "SELECT id FROM articles WHERE url_normalisee = ?",
                (url_normalisee,),
            ).fetchone()

            if ligne is None:
                curseur = base.execute(
                    """
                    INSERT INTO articles (
                        url_normalisee, titre, url, resume, date_publication,
                        source_origine, premiere_vue, derniere_vue, extra
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        url_normalisee,
                        article.titre,
                        article.url,
                        article.resume,
                        article.date.isoformat() if article.date else None,
                        article.source_id,
                        instant,
                        instant,
                        json.dumps(article.extra, ensure_ascii=False, sort_keys=True),
                    ),
                )
                article_id = int(curseur.lastrowid)
                urls_inserees.add(url_normalisee)
                if _est_nouveaute(article, maintenant, fenetre_nouveaute):
                    urls_nouvelles.add(url_normalisee)
                    nouveaux.append(article)
            else:
                article_id = int(ligne["id"])
                base.execute(
                    "UPDATE articles SET derniere_vue = ? WHERE id = ?",
                    (instant, article_id),
                )
                if url_normalisee not in urls_inserees:
                    urls_deja_vues.add(url_normalisee)

            apparition = base.execute(
                """
                INSERT OR IGNORE INTO apparitions (article_id, source_id, collecte_id)
                VALUES (?, ?, ?)
                """,
                (article_id, article.source_id, collecte_id),
            )
            if apparition.rowcount and url_normalisee in urls_nouvelles:
                nouveaux_par_source.setdefault(article.source_id, 0)
                nouveaux_par_source[article.source_id] += 1

        base.execute(
            "UPDATE collectes SET nombre_nouveaux = ? WHERE id = ?",
            (len(nouveaux), collecte_id),
        )

    return BilanCollecte(
        collecte_id=collecte_id,
        nouveaux=nouveaux,
        nouveaux_par_source=nouveaux_par_source,
        deja_vus=len(urls_deja_vues),
    )


def statistiques(base: sqlite3.Connection) -> dict[str, Any]:
    """Retourne les principaux compteurs de la base."""
    nombre_articles = base.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
    nombre_collectes = base.execute("SELECT COUNT(*) FROM collectes").fetchone()[0]
    articles_par_source = {
        ligne["source_origine"]: ligne["nombre"]
        for ligne in base.execute(
            """
            SELECT source_origine, COUNT(*) AS nombre
            FROM articles
            GROUP BY source_origine
            ORDER BY source_origine
            """
        )
    }
    derniere = base.execute(
        """
        SELECT id, jour, debut, fin, nombre_sources_ok, nombre_nouveaux
        FROM collectes
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    derniere_collecte = dict(derniere) if derniere is not None else None
    return {
        "nombre_articles": nombre_articles,
        "articles_par_source": articles_par_source,
        "nombre_collectes": nombre_collectes,
        "derniere_collecte": derniere_collecte,
    }


__all__ = [
    "BilanCollecte",
    "VERSION_SCHEMA",
    "enregistrer_collecte",
    "ouvrir_base",
    "statistiques",
]
