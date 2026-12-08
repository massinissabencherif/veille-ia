from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from veille.http import UA_NAVIGATEUR, USER_AGENT, ClientVeille, RobotsInterdit
from veille.modeles import Article, ResultatSource, Source
from veille.sources import charger_sources

RACINE = Path(__file__).resolve().parent.parent


def _source(**champs) -> dict:
    base = {
        "id": "simon-willison", "nom": "Simon Willison", "famille": "Curateur", "priorite": "P1", "type": "rss",
        "url": "https://simonwillison.net/atom/everything/", "officiel": True, "certitude": "haute",
    }
    return {**base, **champs}


# --- Modèles ---------------------------------------------------------------

def test_source_valeurs_par_defaut():
    source = Source(**_source())
    assert source.adaptateur is None and source.parametres == {} and source.actif is True
    assert source.user_agent_navigateur is False


@pytest.mark.parametrize("champ,valeur", [("type", "ftp"), ("id", "Avec Espaces"), ("certitude", "absolue")])
def test_source_invalide(champ, valeur):
    with pytest.raises(ValidationError):
        Source(**_source(**{champ: valeur}))


def test_json_api_exige_un_adaptateur():
    with pytest.raises(ValidationError):
        Source(**_source(type="json_api"))
    assert Source(**_source(type="json_api", adaptateur="hn_algolia")).adaptateur == "hn_algolia"


def test_article_resume_tronque_et_nettoye():
    article = Article(source_id="x", titre="  Titre  ", url="https://a.b/c", resume="  mot " * 300)
    assert article.titre == "Titre"
    assert len(article.resume) <= 500
    assert article.date is None and article.extra == {}


def test_article_date_sans_fuseau_refusee():
    with pytest.raises(ValidationError):
        Article(source_id="x", titre="t", url="https://a.b", date=datetime(2026, 12, 9, 10, 0))
    assert Article(source_id="x", titre="t", url="https://a.b", date=datetime(2026, 12, 9, tzinfo=timezone.utc))


def test_resultat_source():
    resultat = ResultatSource(source_id="x", statut="KO", http=403, nb_articles=0, duree_ms=12, erreur="Access Denied")
    assert resultat.statut == "KO" and resultat.remarque is None
    with pytest.raises(ValidationError):
        ResultatSource(source_id="x", statut="PEUT-ETRE", nb_articles=0, duree_ms=1)


# --- sources.yaml ----------------------------------------------------------

def test_charger_sources_du_depot():
    sources = charger_sources(RACINE / "sources.yaml")
    assert len(sources) == 15
    assert len({s.id for s in sources}) == 15
    assert {s.type for s in sources} <= {"rss", "json_api", "scrape"}


def test_charger_sources_ids_dupliques(tmp_path):
    fichier = tmp_path / "s.yaml"
    fichier.write_text("- {id: a, nom: A, famille: F, priorite: P1, type: rss, url: 'https://a.b', officiel: true, "
                       "certitude: haute}\n" * 2, encoding="utf-8")
    with pytest.raises(ValueError, match="dupliqué"):
        charger_sources(fichier)


# --- Client HTTP -----------------------------------------------------------

class Serveur:
    """Faux serveur pour httpx.MockTransport : réponses programmées par URL, requêtes enregistrées."""

    def __init__(self, reponses: dict[str, list[httpx.Response] | httpx.Response]):
        self.reponses = reponses
        self.requetes: list[httpx.Request] = []

    def __call__(self, requete: httpx.Request) -> httpx.Response:
        self.requetes.append(requete)
        cle = str(requete.url.copy_with(query=None))
        reponse = self.reponses.get(cle, httpx.Response(404))
        if isinstance(reponse, list):
            reponse = reponse.pop(0) if len(reponse) > 1 else reponse[0]
        if isinstance(reponse, Exception):
            raise reponse
        return reponse


def _client(serveur: Serveur, **options) -> ClientVeille:
    return ClientVeille(transport=httpx.MockTransport(serveur), attente_s=0, **options)


def test_user_agent_explicite_par_defaut():
    serveur = Serveur({"https://a.b/flux": httpx.Response(200, text="ok")})
    _client(serveur).get("https://a.b/flux")
    page = [r for r in serveur.requetes if r.url.path == "/flux"][0]
    assert page.headers["user-agent"] == USER_AGENT
    assert "github.com/massinissabencherif/veille-ia" in USER_AGENT


def test_user_agent_navigateur_sur_demande():
    serveur = Serveur({"https://a.b/flux": httpx.Response(200, text="ok")})
    _client(serveur).get("https://a.b/flux", navigateur=True)
    assert [r for r in serveur.requetes if r.url.path == "/flux"][0].headers["user-agent"] == UA_NAVIGATEUR


def test_nouvelle_tentative_sur_5xx_puis_succes():
    serveur = Serveur({"https://a.b/flux": [httpx.Response(503), httpx.Response(200, text="ok")]})
    reponse = _client(serveur).get("https://a.b/flux")
    assert reponse.status_code == 200
    assert len([r for r in serveur.requetes if r.url.path == "/flux"]) == 2


def test_nouvelles_tentatives_epuisees_sur_erreur_reseau():
    erreur = httpx.ConnectError("injoignable")
    serveur = Serveur({"https://a.b/flux": [erreur, erreur, erreur, erreur]})
    with pytest.raises(httpx.ConnectError):
        _client(serveur, tentatives=2).get("https://a.b/flux")
    assert len([r for r in serveur.requetes if r.url.path == "/flux"]) == 3


def test_pas_de_nouvelle_tentative_sur_4xx():
    serveur = Serveur({"https://a.b/flux": httpx.Response(403, text="Access Denied")})
    reponse = _client(serveur).get("https://a.b/flux")
    assert reponse.status_code == 403
    assert len([r for r in serveur.requetes if r.url.path == "/flux"]) == 1


def test_robots_interdit():
    serveur = Serveur({
        "https://a.b/robots.txt": httpx.Response(200, text="User-agent: *\nDisallow: /prive\n"),
        "https://a.b/prive/page": httpx.Response(200, text="secret"),
    })
    with pytest.raises(RobotsInterdit):
        _client(serveur).get("https://a.b/prive/page")
    assert not [r for r in serveur.requetes if r.url.path == "/prive/page"]


def test_robots_lu_une_seule_fois_par_hote_et_absent_autorise():
    serveur = Serveur({"https://a.b/un": httpx.Response(200), "https://a.b/deux": httpx.Response(200)})
    client = _client(serveur)
    client.get("https://a.b/un")
    client.get("https://a.b/deux")
    assert len([r for r in serveur.requetes if r.url.path == "/robots.txt"]) == 1


def test_robots_desactivable():
    serveur = Serveur({"https://a.b/robots.txt": httpx.Response(200, text="User-agent: *\nDisallow: /\n"),
                       "https://a.b/x": httpx.Response(200)})
    assert _client(serveur, respecter_robots=False).get("https://a.b/x").status_code == 200


def test_post_json():
    serveur = Serveur({"https://a.b/api": httpx.Response(200, json={"ok": True})})
    reponse = _client(serveur).post("https://a.b/api", json={"q": 1})
    assert reponse.json() == {"ok": True}


def test_client_memorise_le_statut_de_la_derniere_reponse():
    serveur = Serveur({"https://a.b/un": httpx.Response(202), "https://a.b/deux": httpx.Response(204)})
    client = _client(serveur)
    assert client.dernier_statut is None
    client.get("https://a.b/un")
    assert client.dernier_statut == 202
    client.get("https://a.b/deux")
    assert client.dernier_statut == 204
