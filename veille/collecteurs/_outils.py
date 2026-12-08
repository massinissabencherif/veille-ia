"""Normalisation partagée par les collecteurs."""

from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser as HTMLParser


def date_iso_utc(valeur: object) -> datetime | None:
    """Convertit une date ISO valide en UTC, sans propager les valeurs dégradées."""
    if not isinstance(valeur, str) or not valeur.strip():
        return None
    try:
        date = datetime.fromisoformat(valeur.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)
    return date.astimezone(timezone.utc)


def texte_sans_html(valeur: object) -> str | None:
    """Retourne un texte nettoyé, ou ``None`` lorsqu'il ne reste que des espaces."""
    if not isinstance(valeur, str) or not valeur.strip():
        return None
    texte = HTMLParser(valeur).text(separator=" ", strip=True)
    # Certains flux Atom encodent une seconde couche de balises en texte.
    texte = HTMLParser(texte).text(separator=" ", strip=True)
    texte = texte.replace("<", "").replace(">", "").strip()
    return texte or None


def url_http(base: str, valeur: object) -> str | None:
    """Résout une URL et ne conserve que les schémas HTTP(S)."""
    if not isinstance(valeur, str) or not valeur.strip():
        return None
    url = urljoin(base, valeur.strip())
    morceaux = urlsplit(url)
    return url if morceaux.scheme.lower() in {"http", "https"} and morceaux.netloc else None

