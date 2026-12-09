"""Normalisation prudente des URL utilisées pour dédoublonner les articles."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


PARAMETRES_SUIVI: frozenset[str] = frozenset(
    {"utm_*", "fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src"}
)


def _est_parametre_suivi(nom: str) -> bool:
    nom_minuscule = nom.lower()
    return nom_minuscule.startswith("utm_") or nom_minuscule in PARAMETRES_SUIVI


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

    hote = hote.lower()
    if hote.startswith("www."):
        hote = hote[4:]
    if ":" in hote:  # adresse IPv6
        hote = f"[{hote}]"

    port = morceaux.port
    autorite = hote if port in (None, 80, 443) else f"{hote}:{port}"

    chemin = morceaux.path.rstrip("/")
    parametres = [
        (nom, valeur)
        for nom, valeur in parse_qsl(morceaux.query, keep_blank_values=True)
        if not _est_parametre_suivi(nom)
    ]
    parametres.sort()

    return urlunsplit(("https", autorite, chemin, urlencode(parametres), ""))


__all__ = ["PARAMETRES_SUIVI", "normaliser_url"]
