"""Modèles de données de la veille : sources, articles collectés, résultat par source."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, Field, field_validator, model_validator

LIMITE_RESUME = 500


class Source(BaseModel):
    """Une source de veille, telle que décrite dans sources.yaml."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    nom: str
    famille: str
    priorite: Literal["P1", "P2", "P3"]
    type: Literal["rss", "json_api", "scrape"]
    adaptateur: str | None = None
    url: str = Field(pattern=r"^https://")
    officiel: bool
    certitude: Literal["haute", "moyenne", "basse"]
    parametres: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""
    sources_verif: list[str] = Field(default_factory=list)
    user_agent_navigateur: bool = False
    actif: bool = True

    @model_validator(mode="after")
    def _adaptateur_requis(self) -> "Source":
        if self.type in ("json_api", "scrape") and not self.adaptateur:
            raise ValueError(f"la source {self.id} de type {self.type} doit préciser un adaptateur")
        return self


class Article(BaseModel):
    """Une publication collectée, brute (dédoublonnage et tri viendront aux étapes suivantes)."""

    source_id: str
    titre: str
    url: str
    date: AwareDatetime | None = None
    resume: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("titre")
    @classmethod
    def _titre_propre(cls, valeur: str) -> str:
        return " ".join(valeur.split())

    @field_validator("resume")
    @classmethod
    def _resume_court(cls, valeur: str | None) -> str | None:
        if valeur is None:
            return None
        texte = " ".join(valeur.split())
        return texte if len(texte) <= LIMITE_RESUME else texte[: LIMITE_RESUME - 1] + "…"


class ResultatSource(BaseModel):
    """Bilan de la collecte d'une source, pour le rapport OK / KO."""

    source_id: str
    statut: Literal["OK", "VIDE", "KO"]
    http: int | None = None
    nb_articles: int = 0
    duree_ms: int = 0
    erreur: str | None = None
    remarque: str | None = None


__all__ = ["Article", "ResultatSource", "Source", "datetime"]
