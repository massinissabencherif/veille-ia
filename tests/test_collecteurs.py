from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from tests.test_socle import Serveur
from veille.collecteurs import collecteur_pour
from veille.collecteurs.erreurs import ErreurCollecte
from veille.http import UA_NAVIGATEUR, ClientVeille
from veille.modeles import Source
from veille.sources import charger_sources


RACINE = Path(__file__).resolve().parent.parent
FIXTURES = RACINE / "tests" / "fixtures"
MAINTENANT = datetime(2026, 12, 9, tzinfo=timezone.utc)
FICHIERS_RSS = {
    "claude-code-changelog": "claude-code-changelog.xml",
    "anthropic-news": "anthropic-news.xml",
    "anthropic-engineering": "anthropic-engineering.xml",
    "claude-blog": "claude-blog.xml",
    "openai-news": "openai-news.xml",
    "servicenow-docs-commits": "servicenow-docs-commits.xml",
    "ainews-smol": "ainews-smol.xml",
    "latent-space": "latent-space.xml",
    "simon-willison": "simon-willison.xml",
}


def _client(source: Source, contenu: bytes, statut: int = 200) -> tuple[ClientVeille, Serveur]:
    url_sans_requete = str(httpx.URL(source.url).copy_with(query=None))
    serveur = Serveur({url_sans_requete: httpx.Response(statut, content=contenu)})
    return ClientVeille(transport=httpx.MockTransport(serveur), attente_s=0), serveur


@pytest.mark.parametrize("identifiant,fichier", FICHIERS_RSS.items(), ids=FICHIERS_RSS)
def test_rss_sources_actives(identifiant: str, fichier: str):
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == identifiant)
    client, _ = _client(source, (FIXTURES / fichier).read_bytes())
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    assert articles
    assert all(a.titre and a.url.startswith("https://") for a in articles)
    assert all(a.date is None or a.date.utcoffset() is not None for a in articles)
    assert all("<" not in (a.resume or "") for a in articles)


def test_rss_flux_illisible():
    source = Source(id="x", nom="X", famille="F", priorite="P1", type="rss",
                    url="https://a.test/feed", officiel=True, certitude="haute")
    client, _ = _client(source, b"pas du XML")
    with pytest.raises(ErreurCollecte):
        collecteur_pour(source)(source, client, MAINTENANT)


def test_rss_erreur_http():
    source = Source(id="x", nom="X", famille="F", priorite="P1", type="rss",
                    url="https://a.test/feed", officiel=True, certitude="haute")
    client, _ = _client(source, b"interdit", 403)
    with pytest.raises(ErreurCollecte) as erreur:
        collecteur_pour(source)(source, client, MAINTENANT)
    assert erreur.value.http == 403


def test_openai_user_agent_navigateur():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "openai-news")
    client, serveur = _client(source, (FIXTURES / "openai-news.xml").read_bytes())
    collecteur_pour(source)(source, client, MAINTENANT)
    requete = next(r for r in serveur.requetes if r.url.path == "/news/rss.xml")
    assert requete.headers["user-agent"] == UA_NAVIGATEUR


def test_hn_une_requete_par_mot_cle_et_dedoublonnage():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "hacker-news")
    client, serveur = _client(source, (FIXTURES / "hacker-news.json").read_bytes())
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    donnees = json.loads((FIXTURES / "hacker-news.json").read_text())
    assert len(articles) == len({hit["objectID"] for hit in donnees["hits"]})
    appels = [r for r in serveur.requetes if r.url.path == "/api/v1/search_by_date"]
    assert len(appels) == len(source.parametres["mots_cles_requetes_separees"])
    borne = int(MAINTENANT.timestamp()) - source.parametres["fenetre_heures"] * 3600
    assert all(f"created_at_i>{borne}" in r.url.params["numericFilters"] for r in appels)


def test_mcp_pagination_et_plafond():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "mcp-registry")
    page_1 = json.loads((FIXTURES / "mcp-registry.json").read_text())
    page_2 = {**page_1, "metadata": {"count": len(page_1["servers"])}}
    serveur = Serveur({source.url: [httpx.Response(200, json=page_1), httpx.Response(200, json=page_2)]})
    client = ClientVeille(transport=httpx.MockTransport(serveur), attente_s=0)
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    appels = [r for r in serveur.requetes if r.url.path == "/v0/servers"]
    assert len(articles) == 2 * len(page_1["servers"])
    assert len(appels) == 2 and "updated_since" in appels[0].url.params
    assert appels[1].url.params["cursor"] == page_1["metadata"]["nextCursor"]

    source_limitee = source.model_copy(update={"parametres": {**source.parametres, "max_pages": 1}})
    client_limite, serveur_limite = _client(source_limitee, json.dumps(page_1).encode())
    collecteur_pour(source_limitee)(source_limitee, client_limite, MAINTENANT)
    assert len([r for r in serveur_limite.requetes if r.url.path == "/v0/servers"]) == 1


def test_github_trending_filtre_ia():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "github-trending")
    client, _ = _client(source, (FIXTURES / "github-trending.html").read_bytes())
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    motif = re.compile(r"\b(?:" + "|".join(map(re.escape, source.parametres["mots_cles_filtre_ia"])) + r")\b", re.I)
    assert articles
    assert all(motif.search(f"{a.titre} {a.resume or ''}") for a in articles)


def _verifier_collecteur_atypique(identifiant: str, fichier: str) -> None:
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == identifiant)
    client, _ = _client(source, (FIXTURES / fichier).read_bytes())
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    assert len(articles) >= 3
    assert all(a.titre and a.url.startswith("https://") for a in articles)


def test_skills_sh():
    _verifier_collecteur_atypique("skills-sh", "skills-sh.html")


def test_llms_txt():
    _verifier_collecteur_atypique("claude-code-marketplaces", "claude-code-marketplaces.txt")


def test_collecteur_pour():
    assert all(callable(collecteur_pour(s)) for s in charger_sources(RACINE / "sources.yaml") if s.actif)
    inconnue = Source(id="x", nom="X", famille="F", priorite="P1", type="scrape", adaptateur="inconnu",
                      url="https://a.test", officiel=False, certitude="basse")
    with pytest.raises(ValueError, match="inconnu"):
        collecteur_pour(inconnue)
