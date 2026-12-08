"""Client HTTP de la veille : identification explicite, délais, nouvelles tentatives, respect de robots.txt."""

from __future__ import annotations

import time
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "labo-veille-ia/0.1 (+https://github.com/massinissabencherif/veille-ia)"
UA_NAVIGATEUR = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Safari/537.36"
)
AGENT_ROBOTS = "labo-veille-ia"


class RobotsInterdit(Exception):
    """robots.txt du site interdit cette adresse : on ne la demande pas."""


class ClientVeille:
    """Client partagé par tous les collecteurs.

    - User-Agent explicite, navigateur seulement si la source le demande ;
    - délai par requête, `tentatives` nouvelles tentatives sur erreur réseau ou 5xx (pas sur 4xx) ;
    - robots.txt lu une fois par hôte ; absent ou illisible = autorisé.
    """

    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        delai_s: float = 20.0,
        tentatives: int = 2,
        attente_s: float = 1.0,
        respecter_robots: bool = True,
    ) -> None:
        self._http = httpx.Client(transport=transport, timeout=delai_s, follow_redirects=True)
        self.tentatives = tentatives
        self.attente_s = attente_s
        self.respecter_robots = respecter_robots
        self._robots: dict[str, RobotFileParser | None] = {}
        self.dernier_statut: int | None = None
        self.derniere_remarque: str | None = None

    def _robots_de(self, url: str) -> RobotFileParser | None:
        morceaux = urlsplit(url)
        hote = f"{morceaux.scheme}://{morceaux.netloc}"
        if hote not in self._robots:
            analyseur: RobotFileParser | None = None
            try:
                reponse = self._http.get(f"{hote}/robots.txt", headers={"User-Agent": USER_AGENT})
                if reponse.status_code == 200:
                    analyseur = RobotFileParser()
                    analyseur.parse(reponse.text.splitlines())
            except httpx.HTTPError:
                analyseur = None
            self._robots[hote] = analyseur
        return self._robots[hote]

    def _verifier_robots(self, url: str) -> None:
        if not self.respecter_robots:
            return
        analyseur = self._robots_de(url)
        if analyseur is not None and not analyseur.can_fetch(AGENT_ROBOTS, url):
            raise RobotsInterdit(f"robots.txt interdit {url}")

    def requete(self, methode: str, url: str, *, navigateur: bool = False, en_tetes: dict | None = None,
                **options) -> httpx.Response:
        self._verifier_robots(url)
        entetes = {"User-Agent": UA_NAVIGATEUR if navigateur else USER_AGENT, **(en_tetes or {})}
        for essai in range(self.tentatives + 1):
            try:
                reponse = self._http.request(methode, url, headers=entetes, **options)
            except httpx.TransportError:
                if essai == self.tentatives:
                    raise
            else:
                self.dernier_statut = reponse.status_code
                if reponse.status_code < 500 or essai == self.tentatives:
                    return reponse
            time.sleep(self.attente_s * (essai + 1))
        raise AssertionError("inaccessible")  # pragma: no cover

    def get(self, url: str, **options) -> httpx.Response:
        return self.requete("GET", url, **options)

    def post(self, url: str, **options) -> httpx.Response:
        return self.requete("POST", url, **options)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "ClientVeille":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
