from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from time import struct_time

import httpx
import pytest

from tests.test_socle import Serveur
from veille.collecteurs import collecteur_pour
from veille.collecteurs.adaptateurs import mcp_registry, skills_sh
from veille.collecteurs.rss import _date_utc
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
    "servicenow-ia-actualites": "servicenow-ia-actualites.xml",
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


def test_rss_page_html_sans_flux_reconnu_est_illisible():
    source = Source(id="x", nom="X", famille="F", priorite="P1", type="rss",
                    url="https://a.test/feed", officiel=True, certitude="haute")
    client, _ = _client(source, b"<html><title>Maintenance</title></html>")
    with pytest.raises(ErreurCollecte, match="RSS/Atom illisible"):
        collecteur_pour(source)(source, client, MAINTENANT)


def test_rss_resout_les_liens_et_ignore_les_champs_vides_ou_non_http():
    source = Source(id="x", nom="X", famille="F", priorite="P1", type="rss",
                    url="https://a.test/dossier/feed.xml", officiel=True, certitude="haute")
    contenu = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>X</title>
      <item><title> Article relatif </title><link>/articles/1</link><description> &lt;p&gt; &lt;/p&gt; </description></item>
      <item><title>   </title><link>https://a.test/vide</link></item>
      <item><title>Script</title><link>javascript:alert(1)</link></item>
      <item><title>Sans lien</title><link>   </link></item>
    </channel></rss>"""
    client, _ = _client(source, contenu)
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    assert [(article.titre, article.url, article.resume) for article in articles] == [
        ("Article relatif", "https://a.test/articles/1", None),
    ]


def test_rss_date_invalide_est_ignoree():
    date_invalide = struct_time((2026, 13, 40, 25, 61, 61, 0, 0, -1))
    assert _date_utc(date_invalide) is None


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


@pytest.mark.parametrize("identifiant,contenu,message", [
    ("hacker-news", [], "forme inattendue"),
    ("hacker-news", {"hits": None}, "forme inattendue"),
    ("mcp-registry", [], "forme inattendue"),
    ("mcp-registry", {"servers": None}, "forme inattendue"),
])
def test_api_json_de_forme_inattendue_donne_une_erreur_lisible(identifiant, contenu, message):
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == identifiant)
    client, _ = _client(source, json.dumps(contenu).encode())
    with pytest.raises(ErreurCollecte, match=message):
        collecteur_pour(source)(source, client, MAINTENANT)


def test_hn_ignore_les_elements_non_conformes_et_normalise_date_texte_et_url():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "hacker-news")
    contenu = {"hits": [
        None,
        [],
        {"objectID": "vide", "title": "   ", "url": "https://a.test/vide"},
        {"objectID": "invalide", "title": "Date invalide", "url": "javascript:alert(1)",
         "created_at": "pas-une-date", "story_text": " <p> </p> "},
        {"objectID": "decalee", "title": " Date d\u00e9cal\u00e9e ", "url": "https://a.test/article",
         "created_at": "2026-12-09T12:30:00+02:00"},
    ]}
    client, _ = _client(source, json.dumps(contenu).encode())
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    assert [article.titre for article in articles] == ["Date invalide", "Date d\u00e9cal\u00e9e"]
    assert articles[0].url == "https://news.ycombinator.com/item?id=invalide"
    assert articles[0].date is None and articles[0].resume is None
    assert articles[1].date == datetime(2026, 12, 9, 10, 30, tzinfo=timezone.utc)


def test_mcp_pagination_et_plafond():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "mcp-registry")
    source = source.model_copy(update={"parametres": {**source.parametres, "pause_s": 0}})
    page_1 = json.loads((FIXTURES / "mcp-registry.json").read_text())
    page_2 = {**page_1, "metadata": {"count": len(page_1["servers"])}}
    serveur = Serveur({source.url: [httpx.Response(200, json=page_1), httpx.Response(200, json=page_2)]})
    client = ClientVeille(transport=httpx.MockTransport(serveur), attente_s=0)
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    appels = [r for r in serveur.requetes if r.url.path == "/v0/servers"]
    noms_distincts = {entree["server"]["name"] for entree in page_1["servers"]}
    assert len(articles) == len(noms_distincts)
    assert len(appels) == 2 and "updated_since" in appels[0].url.params
    assert appels[1].url.params["cursor"] == page_1["metadata"]["nextCursor"]

    source_limitee = source.model_copy(update={"parametres": {**source.parametres, "max_pages": 1}})
    client_limite, serveur_limite = _client(source_limitee, json.dumps(page_1).encode())
    collecteur_pour(source_limitee)(source_limitee, client_limite, MAINTENANT)
    assert len([r for r in serveur_limite.requetes if r.url.path == "/v0/servers"]) == 1
    assert client_limite.derniere_remarque == "plafond de 1 page atteint"


def test_mcp_parcourt_plus_de_cinq_pages_jusqu_a_absence_de_curseur():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "mcp-registry")
    source = source.model_copy(update={
        "parametres": {**source.parametres, "pause_s": 0},
    })
    pages = [
        {
            "servers": [{"server": {"name": f"org/serveur-{numero}"}}],
            "metadata": {"nextCursor": f"curseur-{numero + 1}"} if numero < 7 else {},
        }
        for numero in range(1, 8)
    ]
    serveur = Serveur({source.url: [httpx.Response(200, json=page) for page in pages]})
    client = ClientVeille(transport=httpx.MockTransport(serveur), attente_s=0)

    articles = collecteur_pour(source)(source, client, MAINTENANT)

    assert [article.titre for article in articles] == [f"org/serveur-{n}" for n in range(1, 8)]
    assert len([r for r in serveur.requetes if r.url.path == "/v0/servers"]) == 7
    assert client.derniere_remarque is None


def test_mcp_pause_seulement_entre_les_pages(monkeypatch):
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "mcp-registry")
    source = source.model_copy(update={
        "parametres": {**source.parametres, "max_pages": 10, "pause_s": 0.25},
    })
    pages = [
        {"servers": [], "metadata": {"nextCursor": "deux"}},
        {"servers": [], "metadata": {"nextCursor": "trois"}},
        {"servers": [], "metadata": {}},
    ]
    serveur = Serveur({source.url: [httpx.Response(200, json=page) for page in pages]})
    client = ClientVeille(transport=httpx.MockTransport(serveur), attente_s=0)
    pauses: list[float] = []
    monkeypatch.setattr(mcp_registry.time, "sleep", pauses.append)

    collecteur_pour(source)(source, client, MAINTENANT)

    assert pauses == [0.25, 0.25]


def test_mcp_ignore_les_elements_non_conformes_et_filtre_les_url_non_http():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "mcp-registry")
    source = source.model_copy(update={"parametres": {**source.parametres, "pause_s": 0}})
    contenu = {"servers": [
        None,
        [],
        {"server": None},
        {"server": {"name": "   "}},
        {"server": {"name": " serveur ", "repository": "invalide", "websiteUrl": "javascript:alert(1)",
                    "description": "   ", "updatedAt": "pas-une-date"}, "_meta": None},
        {"server": {"name": "avec-date", "repository": {"url": "https://a.test/depot"}},
         "_meta": {"io.modelcontextprotocol.registry/official": {"updatedAt": "2026-12-09T12:30:00+02:00"}}},
    ], "metadata": {}}
    client, _ = _client(source, json.dumps(contenu).encode())
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    assert [article.titre for article in articles] == ["serveur", "avec-date"]
    assert articles[0].url.endswith("/serveur") and articles[0].resume is None and articles[0].date is None
    assert articles[1].url.endswith("/avec-date")
    assert articles[1].extra["depot"] == "https://a.test/depot"
    assert articles[1].date == datetime(2026, 12, 9, 10, 30, tzinfo=timezone.utc)


def test_mcp_une_url_par_nom_et_une_seule_version_par_collecte():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "mcp-registry")
    source = source.model_copy(update={"parametres": {**source.parametres, "pause_s": 0}})
    contenu = {"servers": [
        {"server": {"name": "org/serveur", "version": "1.0.0",
                    "repository": {"url": "https://github.com/org/depot"},
                    "websiteUrl": "https://org.test"},
         "_meta": {"io.modelcontextprotocol.registry/official": {
             "updatedAt": "2026-12-08T10:00:00Z", "isLatest": False,
         }}},
        {"server": {"name": "org/serveur", "version": "2.0.0",
                    "repository": {"url": "https://github.com/org/depot"},
                    "websiteUrl": "https://org.test"},
         "_meta": {"io.modelcontextprotocol.registry/official": {
             "updatedAt": "2026-12-09T10:00:00Z", "isLatest": True,
         }}},
        {"server": {"name": "org/sans-latest", "version": "1.0.0"},
         "_meta": {"io.modelcontextprotocol.registry/official": {
             "updatedAt": "2026-12-08T10:00:00Z",
         }}},
        {"server": {"name": "org/sans-latest", "version": "1.1.0"},
         "_meta": {"io.modelcontextprotocol.registry/official": {
             "updatedAt": "2026-12-09T11:00:00Z",
         }}},
    ], "metadata": {}}
    client, _ = _client(source, json.dumps(contenu).encode())

    articles = collecteur_pour(source)(source, client, MAINTENANT)

    assert len(articles) == 2
    assert articles[0].url == "https://registry.modelcontextprotocol.io/v0/servers/org%2Fserveur"
    assert articles[0].extra == {
        "version": "2.0.0",
        "depot": "https://github.com/org/depot",
        "site": "https://org.test",
    }
    assert articles[1].titre == "org/sans-latest"
    assert articles[1].extra["version"] == "1.1.0"


def test_mcp_curseur_deja_vu_arrete_immediatement():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "mcp-registry")
    source = source.model_copy(update={"parametres": {
        **source.parametres, "max_pages": 5, "pause_s": 0,
    }})
    page = {"servers": [], "metadata": {"nextCursor": "curseur-repete"}}
    serveur = Serveur({source.url: httpx.Response(200, json=page)})
    client = ClientVeille(transport=httpx.MockTransport(serveur), attente_s=0)
    collecteur_pour(source)(source, client, MAINTENANT)
    assert len([r for r in serveur.requetes if r.url.path == "/v0/servers"]) == 2


def test_github_trending_filtre_ia():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "github-trending")
    client, _ = _client(source, (FIXTURES / "github-trending.html").read_bytes())
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    motif = re.compile(
        r"\b(?:" + "|".join(map(re.escape, source.parametres["mots_cles_filtre_ia"])) + r")s?\b",
        re.I,
    )
    assert articles
    assert all(motif.search(f"{a.titre} {a.resume or ''}") for a in articles)


def test_github_trending_page_non_vide_sans_bloc_est_illisible():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "github-trending")
    client, _ = _client(source, b"<html><body>nouvelle structure</body></html>")
    with pytest.raises(ErreurCollecte, match="structure GitHub Trending"):
        collecteur_pour(source)(source, client, MAINTENANT)


def test_github_trending_tolere_les_pluriels_et_resout_depuis_la_source():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "github-trending")
    source = source.model_copy(update={"url": "https://miroir.test/trending", "parametres": {
        **source.parametres, "mots_cles_filtre_ia": ["llm"],
    }})
    contenu = b'<article class="Box-row"><h2><a href="/org/projet">Projet</a></h2><p>Outils pour LLMs</p></article>'
    client, _ = _client(source, contenu)
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    assert len(articles) == 1 and articles[0].url == "https://miroir.test/org/projet"


def _verifier_collecteur_atypique(identifiant: str, fichier: str) -> None:
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == identifiant)
    client, _ = _client(source, (FIXTURES / fichier).read_bytes())
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    assert len(articles) >= 3
    assert all(a.titre and a.url.startswith("https://") for a in articles)


def test_skills_sh():
    _verifier_collecteur_atypique("skills-sh", "skills-sh.html")


def test_skills_sh_garde_le_clone_le_plus_installe_et_respecte_le_seuil():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "skills-sh")
    source = source.model_copy(update={"parametres": {**source.parametres, "installs_min": 100_000}})
    contenu = r'''<script>
      {\"source\":\"clone-faible/depot\",\"skillId\":\"skill-commun\",\"name\":\"Nom faible\",\"installs\":120000}
      {\"source\":\"clone-fort/depot\",\"skillId\":\"skill-commun\",\"name\":\"Nom fort\",\"installs\":350000}
      {\"source\":\"org/depot\",\"skillId\":\"sous-seuil\",\"name\":\"Sous seuil\",\"installs\":99999}
    </script>'''.encode()
    client, _ = _client(source, contenu)

    articles = collecteur_pour(source)(source, client, MAINTENANT)

    assert [(article.titre, article.extra["installations"]) for article in articles] == [
        ("Nom fort", 350_000),
    ]
    assert articles[0].url == "https://skills.sh/clone-fort/depot/skill-commun"


def test_skills_sh_fixture_reelle_passe_de_600_a_431_entrees():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "skills-sh")
    html = (FIXTURES / "skills-sh.html").read_text()

    avant = skills_sh._depuis_donnees_embarquees(source, html)
    client, _ = _client(source, html.encode())
    apres = collecteur_pour(source)(source, client, MAINTENANT)

    assert len(avant) == 600
    assert len(apres) == 431


def test_skills_sh_repli_dom_tolere_href_absent_et_reste_sur_le_meme_hote():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "skills-sh")
    contenu = b"""<html><body>
      <a href>sans valeur</a>
      <a href="https://evil.test/a/b/c">externe</a>
      <a href="/auteur/depot/competence">interne</a>
      <a href="https://skills.sh/autre/depot/skill">absolu interne</a>
    </body></html>"""
    client, _ = _client(source, contenu)
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    assert {article.url for article in articles} == {
        "https://skills.sh/auteur/depot/competence",
        "https://skills.sh/autre/depot/skill",
    }


def test_llms_txt():
    _verifier_collecteur_atypique("claude-code-marketplaces", "claude-code-marketplaces.txt")


def test_llms_txt_reconnait_les_sections_par_prefixe():
    source = next(s for s in charger_sources(RACINE / "sources.yaml") if s.id == "claude-code-marketplaces")
    contenu = b"## Top skills (nouveau classement)\n- [Skill](https://a.test/skill): utile\n"
    client, _ = _client(source, contenu)
    articles = collecteur_pour(source)(source, client, MAINTENANT)
    assert len(articles) == 1 and articles[0].extra["categorie"] == "skill"


def test_collecteur_pour():
    assert all(callable(collecteur_pour(s)) for s in charger_sources(RACINE / "sources.yaml") if s.actif)
    inconnue = Source(id="x", nom="X", famille="F", priorite="P1", type="scrape", adaptateur="inconnu",
                      url="https://a.test", officiel=False, certitude="basse")
    with pytest.raises(ValueError, match="inconnu"):
        collecteur_pour(inconnue)
