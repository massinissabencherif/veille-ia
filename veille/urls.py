"""Normalisation prudente des URL utilisées pour dédoublonner les articles."""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit


PARAMETRES_SUIVI: frozenset[str] = frozenset(
    {"utm_*", "fbclid", "gclid", "mc_cid", "mc_eid", "ref_src"}
)
_NON_RESERVES = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)
_OCTET_ENCODE = re.compile(r"%([0-9A-Fa-f]{2})")


def _est_parametre_suivi(nom: str) -> bool:
    nom_minuscule = nom.lower()
    return nom_minuscule.startswith("utm_") or nom_minuscule in PARAMETRES_SUIVI


def _normaliser_chemin(chemin: str) -> str:
    """Applique RFC 3986 sans décoder les caractères réservés du chemin."""
    chemin_encode = quote(chemin, safe="/%:@!$&'()*+,;=-._~")

    def remplacer(correspondance: re.Match[str]) -> str:
        octet = int(correspondance.group(1), 16)
        caractere = chr(octet)
        return caractere if caractere in _NON_RESERVES else f"%{octet:02X}"

    return _OCTET_ENCODE.sub(remplacer, chemin_encode)


def normaliser_url(url: str) -> str:
    """Retourne l'identité canonique d'une URL sans ses marqueurs de suivi.

    La normalisation reste volontairement conservatrice : le chemin, sa casse et
    tous les paramètres qui ne sont pas explicitement connus comme paramètres de
    suivi sont préservés.
    """
    morceaux = urlsplit(url)
    hote = morceaux.hostname
    if hote is None:
        raise ValueError(f"URL sans hôte : {url}")

    hote = hote.rstrip(".")
    if ":" not in hote:
        try:
            hote = hote.encode("idna").decode("ascii")
        except UnicodeError as erreur:
            raise ValueError(f"hôte international invalide : {hote}") from erreur
    hote = hote.lower()
    if hote.startswith("www."):
        hote = hote[4:]
    if ":" in hote:  # adresse IPv6
        hote = f"[{hote}]"

    port = morceaux.port
    autorite = hote if port in (None, 80, 443) else f"{hote}:{port}"

    chemin = _normaliser_chemin(morceaux.path).rstrip("/")
    parametres = [
        (nom, valeur)
        for nom, valeur in parse_qsl(morceaux.query, keep_blank_values=True)
        if not _est_parametre_suivi(nom)
    ]
    parametres.sort()

    return urlunsplit(("https", autorite, chemin, urlencode(parametres), ""))


__all__ = ["PARAMETRES_SUIVI", "normaliser_url"]
