"""Collecteurs : chaque source renvoie des documents au même format.

Document = {
    "source": nom lisible, "source_type": officielle | presse | emploi,
    "url", "titre", "extrait" (court), "date_publication" (AAAA-MM-JJ),
    "fiabilite": haute | moyenne | faible,
    "type_suggere" / "polarite_suggeree" : quand la source dit déjà de quoi il s'agit,
}

Les sources qui échouent n'arrêtent pas la veille : l'erreur est notée dans le bilan.
"""

import json
import re
import unicodedata
from datetime import date, datetime, timedelta

import requests

from veille import web
from veille import config
from veille.config import FLUX_RSS_PATH, FRANCE_TRAVAIL_ID, FRANCE_TRAVAIL_SECRET


def normaliser(texte: str) -> str:
    texte = (texte or "").replace("’", " ").replace("'", " ")
    texte = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", texte).split())


def mentionne(texte: str, alias: list[str]) -> bool:
    """Le texte cite-t-il l'entreprise (un de ses alias, en mot entier) ?"""
    t = f" {normaliser(texte)} "
    return any(f" {normaliser(a)} " in t for a in alias if a)


def court(texte: str, n: int = 600) -> str:
    """Extrait court : on ne stocke pas de texte intégral (droit d'auteur)."""
    texte = " ".join((texte or "").split())
    return texte if len(texte) <= n else texte[: n - 1].rsplit(" ", 1)[0] + "…"


def depuis() -> date:
    """Début de la fenêtre de recherche (lue à chaque passage : modifiable par --jours)."""
    return date.today() - timedelta(days=config.FENETRE_JOURS)


# ==================================================================
# 1. BODACC : annonces légales officielles (open data, sans clé)
# ==================================================================

BODACC_URL = ("https://bodacc-datadila.opendatasoft.com/api/explore/v2.1/"
              "catalog/datasets/annonces-commerciales/records")

# Famille d'avis -> (type de signal, polarité)
BODACC_FAMILLES = [
    ("vente", ("acquisition_cession", "opportunite")),
    ("cession", ("acquisition_cession", "opportunite")),
    ("creation", ("expansion", "opportunite")),
    ("immatriculation", ("expansion", "opportunite")),
    ("modification", ("changement_structure", "information")),
    ("depot", ("resultats_financiers", "information")),
    ("procedure", ("risque", "risque")),
    ("radiation", ("risque", "risque")),
    ("conciliation", ("risque", "risque")),
]


def _detail_bodacc(rec: dict) -> str:
    """Les détails BODACC sont des chaînes JSON (acte, modificationsgenerales, depot, jugement)."""
    morceaux = []
    for champ in ("acte", "modificationsgenerales", "depot", "jugement"):
        brut = rec.get(champ)
        if not brut:
            continue
        try:
            detail = json.loads(brut) if isinstance(brut, str) else brut
        except ValueError:
            continue
        if isinstance(detail, dict):
            for cle in ("descriptif", "nature", "typeDepot", "complementJugement", "dateCloture"):
                if detail.get(cle):
                    morceaux.append(str(detail[cle]))
    return " · ".join(morceaux)


def collecter_bodacc(entreprise: dict) -> list[dict]:
    documents = []
    for siren in entreprise.get("sirens", []):
        r = web.get_api(BODACC_URL, params={
            "where": f'registre like "{siren}" and dateparution >= date\'{depuis().isoformat()}\'',
            "order_by": "dateparution desc",
            "limit": 50,
        })
        r.raise_for_status()
        for rec in r.json().get("results", []):
            famille = rec.get("familleavis_lib") or rec.get("familleavis") or "Annonce"
            type_signal, polarite = next(
                (v for cle, v in BODACC_FAMILLES if cle in normaliser(famille)), ("autre", "information"))
            nom = rec.get("commercant") or entreprise["nom"]
            documents.append({
                "source": "BODACC (DILA)",
                "source_type": "officielle",
                "url": rec.get("url_complete") or f"https://www.bodacc.fr/ (annonce {rec.get('id')})",
                "titre": f"{famille} — {nom} (SIREN {siren})",
                "extrait": court(_detail_bodacc(rec) or famille),
                "date_publication": rec.get("dateparution"),
                "fiabilite": "haute",
                "type_suggere": type_signal,
                "polarite_suggeree": polarite,
            })
    return documents


# ==================================================================
# 2. GDELT : actualités mondiales (API ouverte, mise à jour continue)
# ==================================================================

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"


def _date_gdelt(valeur: str) -> str | None:
    try:
        return datetime.strptime(valeur, "%Y%m%dT%H%M%SZ").date().isoformat()
    except (TypeError, ValueError):
        return None


def _extrait_article(url: str) -> str:
    """Quelques lignes de l'article, seulement si son robots.txt l'autorise."""
    try:
        import trafilatura
        page = web.get_page(url)
        if page is None or not page.ok:
            return ""
        return court(trafilatura.extract(page.text, include_comments=False) or "", 600)
    except Exception:  # extraction facultative : ne bloque jamais la veille
        return ""


def collecter_gdelt(entreprise: dict, lire_articles: bool = True) -> list[dict]:
    alias = entreprise.get("alias") or [entreprise["nom"]]
    requete = " OR ".join(f'"{a}"' for a in alias)
    if len(alias) > 1:
        requete = f"({requete})"
    r = web.get_api(GDELT_URL, params={
        "query": requete, "mode": "ArtList", "format": "json",
        "maxrecords": 50, "sort": "DateDesc", "timespan": f"{min(config.FENETRE_JOURS, 365)}d",
    })
    r.raise_for_status()
    try:
        articles = r.json().get("articles", [])
    except ValueError:  # GDELT renvoie parfois un texte d'erreur au lieu de JSON
        raise RuntimeError(f"Réponse GDELT non JSON : {r.text[:120]}")

    documents = []
    for a in articles:
        titre = a.get("title", "")
        if not mentionne(titre, alias):
            continue  # article qui ne parle pas vraiment de l'entreprise
        documents.append({
            "source": a.get("domain") or "GDELT",
            "source_type": "presse",
            "url": a.get("url"),
            "titre": titre,
            "extrait": _extrait_article(a["url"]) if lire_articles and a.get("url") else "",
            "date_publication": _date_gdelt(a.get("seendate")),
            "fiabilite": "moyenne",
        })
    return documents


# ==================================================================
# 3. France Travail : offres d'emploi (API officielle, clé gratuite)
# ==================================================================

FT_TOKEN = "https://entreprise.francetravail.fr/connexion/oauth2/access_token"
FT_SEARCH = "https://api.francetravail.io/partenaire/offresdemploi/v2/offres/search"
_ft_jeton: dict = {}


def france_travail_actif() -> bool:
    return bool(FRANCE_TRAVAIL_ID and FRANCE_TRAVAIL_SECRET)


def _jeton_ft() -> str:
    if _ft_jeton.get("expire", datetime.min) > datetime.now():
        return _ft_jeton["valeur"]
    r = requests.post(FT_TOKEN, params={"realm": "/partenaire"}, timeout=20, data={
        "grant_type": "client_credentials", "client_id": FRANCE_TRAVAIL_ID,
        "client_secret": FRANCE_TRAVAIL_SECRET, "scope": "api_offresdemploiv2 o2dsoffre",
    })
    r.raise_for_status()
    donnees = r.json()
    _ft_jeton.update(valeur=donnees["access_token"],
                     expire=datetime.now() + timedelta(seconds=donnees.get("expires_in", 1400) - 60))
    return _ft_jeton["valeur"]


def collecter_france_travail(entreprise: dict) -> list[dict]:
    if not france_travail_actif():
        return []
    alias = entreprise.get("alias") or [entreprise["nom"]]
    r = web.get_api(FT_SEARCH, params={"motsCles": entreprise["nom"], "range": "0-49"},
                    headers={"Authorization": f"Bearer {_jeton_ft()}", "Accept": "application/json"})
    if r.status_code == 204:  # aucune offre
        return []
    r.raise_for_status()
    documents = []
    for o in r.json().get("resultats", []):
        employeur = (o.get("entreprise") or {}).get("nom", "")
        if not mentionne(employeur, alias):
            continue  # offre qui cite le nom sans être publiée par l'entreprise
        lieu = (o.get("lieuTravail") or {}).get("libelle", "")
        documents.append({
            "source": "France Travail",
            "source_type": "emploi",
            "url": (o.get("origineOffre") or {}).get("urlOrigine")
                   or f"https://candidat.francetravail.fr/offres/recherche/detail/{o.get('id')}",
            "titre": f"Offre d'emploi : {o.get('intitule', '')} ({lieu})",
            "extrait": court(o.get("description", "")),
            "date_publication": (o.get("dateCreation") or "")[:10] or None,
            "fiabilite": "haute",
            "type_suggere": "recrutement",
            "polarite_suggeree": "opportunite",
        })
    return documents


# ==================================================================
# 4. Flux RSS de médias (robots.txt vérifié pour chaque site et chaque flux)
# ==================================================================

_flux_trouves: dict[str, str | None] = {}


def trouver_flux(site: str) -> str | None:
    """Trouve le flux RSS annoncé sur la page d'accueil d'un média
    (balise <link rel="alternate" type="application/rss+xml">)."""
    if site not in _flux_trouves:
        _flux_trouves[site] = None
        page = web.get_page(site)
        if page is not None and page.ok:
            from bs4 import BeautifulSoup
            from urllib.parse import urljoin
            for lien in BeautifulSoup(page.text, "html.parser").find_all("link", rel="alternate"):
                if "rss" in (lien.get("type") or "") or "atom" in (lien.get("type") or ""):
                    _flux_trouves[site] = urljoin(site, lien.get("href"))
                    break
    return _flux_trouves[site]


def liste_flux() -> list[dict]:
    """Tous les flux à lire : adresses connues + flux trouvés sur les sites des médias."""
    if not FLUX_RSS_PATH.exists():
        return []
    conf = json.loads(FLUX_RSS_PATH.read_text(encoding="utf-8"))
    flux = list(conf.get("flux", []))
    for s in conf.get("sites", []):
        url = trouver_flux(s["url"])
        if url:
            flux.append({**s, "url": url})
    return flux


def articles_rss(jours: int | None = None) -> list[dict]:
    """Articles récents de tous les flux autorisés : {titre, resume, url, date, media, segment}."""
    import feedparser
    limite = date.today() - timedelta(days=jours or config.FENETRE_JOURS)
    articles = []
    for f in liste_flux():
        page = web.get_page(f["url"])
        if page is None or not page.ok:
            continue  # interdit par le robots.txt ou indisponible
        for e in feedparser.parse(page.content).entries:
            publie = e.get("published_parsed") or e.get("updated_parsed")
            jour = date(*publie[:3]) if publie else None
            if jour and jour < limite:
                continue
            articles.append({
                "titre": e.get("title", ""), "resume": re.sub(r"<[^>]+>", " ", e.get("summary", "")),
                "url": e.get("link"), "date": jour.isoformat() if jour else None,
                "media": f.get("media", "Flux RSS"), "segment": f.get("segment"),
            })
    return articles


def collecter_rss(entreprise: dict) -> list[dict]:
    alias = entreprise.get("alias") or [entreprise["nom"]]
    return [{
        "source": a["media"], "source_type": "presse", "url": a["url"], "titre": a["titre"],
        "extrait": court(a["resume"]), "date_publication": a["date"], "fiabilite": "moyenne",
    } for a in articles_rss() if a["url"] and mentionne(f"{a['titre']} {a['resume']}", alias)]


COLLECTEURS = {
    "bodacc": collecter_bodacc,
    "gdelt": collecter_gdelt,
    "france_travail": collecter_france_travail,
    "rss": collecter_rss,
}
