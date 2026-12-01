"""Enrichissement des candidats en signaux datés et sourcés.

Pour chaque entreprise retenue par la découverte (SIREN connu, non rejetée) :
  1. annonces légales BODACC des 12 derniers mois (par SIREN : source officielle) ;
  2. articles de presse des 12 derniers mois qui la citent dans leur titre, pris :
     - dans l'archive des flux RSS des médias spécialisés (veille/flux_rss.json), enrichie à chaque passage :
       plus l'outil tourne, plus l'historique est long ;
     - dans le flux de recherche par mot de ces médias, quand le site en propose un ;
     - dans Google Actualités, seulement si son robots.txt l'autorise (ce n'est pas le cas aujourd'hui) ;
     puis classés par Qwen en local ou, à défaut, par mots-clés.

Chaque signal est classé dans une catégorie (celles du site de démonstration : reformulation,
lancement, investissement, recrutement…), daté, et garde son lien. Les annonces sans intérêt
commercial (dépôt des comptes) et les articles hors sujet sont ignorés.

Commande : python -m veille enrichir [--limite N] [--force] [--region …] [--sans-ia]
Une entreprise enrichie il y a moins de 7 jours est sautée (sauf --force).
"""

import json
import re
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests

from veille import analyse, decouverte, store, web
from veille.sources import BODACC_URL, BODACC_FAMILLES, court, mentionne, normaliser

JOURS = 365
DELAI_REENRICHISSEMENT = 7
MAX_ARTICLES_IA = 10  # articles analysés par Qwen par entreprise (les plus récents) ; au-delà, ignorés

# Catégories affichées (alignées sur le site de démonstration) et force indicative
CATEGORIES = {
    "reformulation": ("Reformulation / contrainte", "très fort"),
    "reglementation": ("Reformulation / contrainte", "très fort"),
    "lancement_produit": ("Lancement / innovation", "fort"),
    "innovation": ("Lancement / innovation", "fort"),
    "investissement": ("Investissement / levée de fonds", "fort"),
    "recrutement": ("Recrutement", "moyen"),
    "expansion": ("Expansion / nouvel établissement", "moyen"),
    "partenariat": ("Partenariat", "moyen"),
    "acquisition_cession": ("Rachat / cession", "faible"),
    "changement_structure": ("Changement de direction ou de structure", "faible"),
    "resultats_financiers": ("Résultats financiers", "information"),
    "risque": ("Risque (difficulté, procédure)", "risque"),
}

SUFFIXES = {"SAS", "SA", "SASU", "SARL", "SNC", "SCA", "SCEA", "FRANCE", "PRODUCTION", "INDUSTRIES",
            "INDUSTRIE", "GROUPE", "HOLDING", "ET", "CIE", "&"}
# Premiers mots trop génériques pour servir de nom court (« Laiterie … », « Les … »)
GENERIQUES = {"LES", "LA", "LE", "L", "SOCIETE", "STE", "ETABLISSEMENTS", "ETS", "LAITERIE", "LAITERIES",
              "FROMAGERIE", "FROMAGERIES", "BISCUITERIE", "CHOCOLATERIE", "BRASSERIE", "BRASSERIES", "MAISON",
              "CAFES", "CAFE", "GROUPE", "NOUVELLE", "COMPAGNIE", "CIE", "SOC", "SARL", "SAS", "DISTILLERIE",
              "CONFISERIE", "SALAISONS", "CONSERVERIE", "GRANDS", "MOULINS", "EAUX", "SOURCES", "LAITIERE",
              # noms communs : « Union » trouvait « Lact'Union », « Chocolat » trouvait « Saga Chocolat »
              "UNION", "COOPERATIVE", "CHOCOLAT", "CHOCOLATS", "BISCUITS", "BISCUIT", "FROMAGES", "FROMAGERE",
              "DISTILLERIES", "LABORATOIRE", "LABORATOIRES", "INDUSTRIELLE", "EUROPEENNE", "FRANCAISE",
              "INTERNATIONAL", "CENTRALE", "NUTRITION", "SANTE", "SAVEURS", "DELICES", "TERROIRS", "GLACES",
              "GLACIERS", "PATISSERIES", "CONFISERIES", "VINAIGRES", "SAUCES", "CUISINE", "JUS", "FERME", "LAIT"}
CONTEXTE = ["aliment", "agroaliment", "usine", "marque", "recette", "gamme", "produit", "lait", "laitier",
            "fromage", "chocolat", "biscuit", "boisson", "cafe", "the", "plats", "glace", "confiserie",
            "snack", "epicerie", "condiment", "sauce", "jus", "eau", "bio", "nutrition", "industriel"]


def nom_court(nom_officiel: str) -> str | None:
    """Premier mot distinctif du nom officiel (« LINDT ET SPRUNGLI » -> « LINDT »), ou None."""
    mots = re.sub(r"\([^)]*\)", " ", nom_officiel).split()
    while len(mots) > 1 and mots[-1].upper().strip(".") in SUFFIXES:
        mots.pop()
    if len(mots) > 1 and mots[0].upper() not in GENERIQUES and len(mots[0]) >= 4:
        return mots[0]
    return None


def noms_partages(noms: list[str]) -> set[str]:
    """Noms courts portés par plusieurs entreprises (filiales d'un même groupe : « NESTLE … ») :
    un article sur « Nestlé » ne peut pas être attribué à l'une plutôt qu'à l'autre."""
    from collections import Counter
    compte = Counter(normaliser(n) for n in map(nom_court, noms) if n)
    return {n for n, k in compte.items() if k > 1}


def noms_recherche(nom_officiel: str, interdits: set[str] | None = None) -> tuple[str, list[str]]:
    """Nom à chercher et autres noms acceptés dans un titre.
    « COCA-COLA EUROPACIFIC PARTNERS FRANCE (CCEP FRANCE) » -> « Coca-Cola Europacific Partners », [CCEP]."""
    parentheses = re.findall(r"\(([^)]*)\)", nom_officiel)
    principal = re.sub(r"\([^)]*\)", " ", nom_officiel).split()
    while len(principal) > 1 and principal[-1].upper().strip(".") in SUFFIXES:
        principal.pop()
    mots_principaux = principal[:]
    principal = " ".join(principal).strip(" -")
    alias = [principal]
    # Nom court : la presse écrit « Lindt » pour « LINDT ET SPRUNGLI », « Mondelez » pour « MONDELEZ FRANCE … »
    court_ = nom_court(nom_officiel)
    if court_ and normaliser(court_) not in (interdits or set()):
        alias.append(court_)
    for groupe in parentheses:
        for morceau in re.split(r"\s+-\s+|,", groupe):
            mots = [m for m in morceau.split() if m.upper().strip(".") not in SUFFIXES]
            candidat = " ".join(mots).replace(".", "").strip()
            if len(candidat) >= 4 and normaliser(candidat) not in {normaliser(a) for a in alias}:
                alias.append(candidat)
    return principal.title() if principal.isupper() else principal, alias


def _ambigu(nom: str) -> bool:
    """Nom court d'un seul mot (« Marie », « Sill », « Prova ») : risque d'homonymes."""
    return len(nom.split()) == 1 and len(nom) <= 6


# ---------------------------------------------------------------- BODACC

def signaux_bodacc(siren: str, nom: str) -> list[dict]:
    debut = (date.today() - timedelta(days=JOURS)).isoformat()
    r = web.get_api(BODACC_URL, params={
        # Le champ « registre » contient le SIREN, avec ou sans espaces selon les annonces
        "where": (f'(registre like "{siren}" or registre like "{siren[:3]} {siren[3:6]} {siren[6:]}") '
                  f'and dateparution >= date\'{debut}\''),
        "order_by": "dateparution desc", "limit": 30})
    r.raise_for_status()
    signaux = []
    for rec in r.json().get("results", []):
        famille = rec.get("familleavis_lib") or rec.get("familleavis") or "Annonce"
        type_signal, polarite = next((v for cle, v in BODACC_FAMILLES if cle in normaliser(famille)),
                                     ("autre", "information"))
        if type_signal in ("resultats_financiers", "autre"):  # dépôt des comptes : pas un signal commercial
            continue
        signaux.append(_signal("annonces", f"Annonce BODACC · {famille}", f"{famille} — {nom}",
                               rec.get("url_complete") or f"https://www.bodacc.fr/ (annonce {rec.get('id')})",
                               rec.get("dateparution"), type_signal, polarite, famille, "regles", "BODACC"))
    return signaux


# ---------------------------------------------------------------- Presse

SCHEMA_ARCHIVE = """
CREATE TABLE IF NOT EXISTS articles_presse (
    url TEXT PRIMARY KEY, titre TEXT, resume TEXT, date TEXT, media TEXT, segment TEXT, vu_le TEXT
);
"""


def archiver_presse(conn) -> int:
    """Ajoute à l'archive les articles actuellement publiés dans les flux RSS des médias suivis."""
    from veille.sources import articles_rss
    conn.executescript(SCHEMA_ARCHIVE)
    avant = conn.execute("SELECT COUNT(*) FROM articles_presse").fetchone()[0]
    for a in articles_rss(JOURS):
        if a.get("url"):
            conn.execute("INSERT OR IGNORE INTO articles_presse VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (a["url"], a["titre"], court(a["resume"], 300), a["date"], a["media"], a.get("segment"),
                          store.maintenant()))
    conn.commit()
    return conn.execute("SELECT COUNT(*) FROM articles_presse").fetchone()[0] - avant


def articles_archive(conn) -> list[dict]:
    limite = (date.today() - timedelta(days=JOURS)).isoformat()
    return [{"titre": l["titre"], "url": l["url"], "date": l["date"], "media": l["media"], "extrait": l["resume"] or ""}
            for l in conn.execute("SELECT * FROM articles_presse WHERE date IS NULL OR date >= ?", (limite,))]


def filtrer(articles: list[dict], alias: list[str]) -> list[dict]:
    """Garde les articles dont le TITRE cite l'entreprise (avec contexte alimentaire si le nom est ambigu)."""
    gardes = []
    for a in articles:
        cites = [n for n in alias if mentionne(a["titre"], [n])]
        if not cites:
            continue
        if all(_ambigu(n) for n in cites) and not any(f" {m}" in f" {normaliser(a['titre'])}" for m in CONTEXTE):
            continue
        gardes.append(a)
    return gardes


_recherche_site: dict[str, bool] = {}


def _lire_flux(url: str, media: str) -> list[dict] | None:
    """Articles d'un flux RSS (None si interdit par robots.txt, indisponible ou pas un flux)."""
    import feedparser
    page = web.get_page(url)
    if page is None or not page.ok:
        return None
    flux = feedparser.parse(page.content)
    if flux.bozo and not flux.entries:
        return None
    articles = []
    for e in flux.entries[:30]:
        publie = e.get("published_parsed") or e.get("updated_parsed")
        articles.append({"titre": e.get("title", ""), "url": e.get("link"),
                         "date": date(*publie[:3]).isoformat() if publie else None, "media": media,
                         "extrait": court(re.sub(r"<[^>]+>", " ", e.get("summary", "")), 300)})
    return articles


def recherche_medias(principal: str) -> list[dict]:
    """Flux de recherche par mot des médias suivis (sites WordPress : ?s=…&feed=rss2), si le site l'autorise.
    Un site qui refuse ou ne répond pas par un flux est désactivé pour tout le passage."""
    from veille.sources import FLUX_RSS_PATH
    sites = json.loads(FLUX_RSS_PATH.read_text(encoding="utf-8")).get("sites", [])
    articles = []
    for s in sites:
        if _recherche_site.get(s["url"]) is False:
            continue
        url = f"{s['url'].rstrip('/')}/?s={quote(principal)}&feed=rss2"
        try:
            lus = _lire_flux(url, s["media"])
        except requests.RequestException:
            lus = None
        _recherche_site[s["url"]] = lus is not None
        articles += lus or []
    return articles


def articles_presse(principal: str, alias: list[str], secteur: str | None) -> list[dict]:
    requete = " OR ".join(f'"{a.title() if a.isupper() else a}"' for a in alias[:3])
    if all(_ambigu(a) for a in alias[:3]) and secteur:
        requete += " " + re.sub(r"^(Fabrication|Production|Préparation|Transformation)\s+(de la|du|de l'|des|de|d')\s*",
                                "", secteur, flags=re.I).split(",")[0]
    url = (f"https://news.google.com/rss/search?q={quote(requete + ' when:1y')}"
           "&hl=fr&gl=FR&ceid=FR:fr")
    if not web.autorise_par_robots(url):   # Google Actualités refuse aujourd'hui la lecture automatique
        return []
    page = web.get_page(url)
    if page is None or not page.ok:
        return []
    import feedparser
    limite = date.today() - timedelta(days=JOURS)
    articles = []
    for e in feedparser.parse(page.content).entries[:40]:
        media = (e.get("source") or {}).get("title") or "Presse"
        titre = e.get("title", "")
        if media and titre.endswith(f" - {media}"):
            titre = titre[: -len(media) - 3]
        try:
            jour = parsedate_to_datetime(e.get("published")).date()
        except (TypeError, ValueError):
            jour = None
        if jour and jour < limite:
            continue
        cites = [a for a in alias if mentionne(titre, [a])]
        if not cites:                             # l'entreprise doit être citée dans le titre
            continue
        if all(_ambigu(a) for a in cites) and not any(f" {m}" in f" {normaliser(titre)}" for m in CONTEXTE):
            continue                              # nom court seul, sans contexte alimentaire : homonyme probable
        articles.append({"titre": titre, "url": e.get("link"), "date": jour.isoformat() if jour else None,
                         "media": media, "extrait": court(re.sub(r"<[^>]+>", " ", e.get("summary", "")), 300)})
    return articles


def classer_article(a: dict, nom: str, avec_ia: bool) -> dict | None:
    doc = {"source": a["media"], "titre": a["titre"], "extrait": a["extrait"], "date_publication": a["date"]}
    res = analyse.par_llm(doc, {"nom": nom}) if avec_ia else None
    res = res or analyse.par_regles(doc)
    if not res["pertinent"] or res["type_signal"] not in CATEGORIES:
        return None
    return _signal("presse", f"Article · {a['media']}", a["titre"], a["url"], res.get("date_evenement") or a["date"],
                   res["type_signal"], res["polarite"], res["resume"], res["methode"], a["media"],
                   res.get("opportunite_givaudan") or "")


def _signal(canal, type_lib, titre, url, jour, type_signal, polarite, resume, methode, media, opportunite=""):
    categorie, force = CATEGORIES.get(type_signal, ("Autre", "information"))
    return {"canal": canal, "type": type_lib, "titre": titre, "url": url, "date": jour,
            "type_signal": type_signal, "categorie": categorie, "force": force, "polarite": polarite,
            "resume": resume, "methode": methode, "media": media, "opportunite_givaudan": opportunite}


# ---------------------------------------------------------------- Nettoyage

def nettoyer_presse(conn, candidats: list[dict], interdits: set[str], secteurs: dict) -> int:
    """Revérifie les signaux de presse déjà enregistrés avec les règles actuelles de rapprochement
    des noms, et retire ceux qui ne citent pas vraiment l'entreprise. Sans appel réseau."""
    retires = 0
    for c in candidats:
        _, alias = noms_recherche(c["nom"], interdits)
        gardes = [s for s in c["sources"]
                  if s.get("canal") != "presse" or not s.get("categorie") or filtrer([{"titre": s["titre"]}], alias)]
        if len(gardes) != len(c["sources"]):
            retires += len(c["sources"]) - len(gardes)
            fiche = {**c, "signaux": gardes, "sources": c.get("sources_canaux") or []}
            score, detail, raisons = decouverte.noter(fiche, secteurs)
            conn.execute("UPDATE candidats SET sources = ?, score = ?, detail = ?, raisons = ? WHERE id = ?",
                         (json.dumps(gardes, ensure_ascii=False), score, json.dumps(detail),
                          json.dumps(raisons, ensure_ascii=False), c["id"]))
            c["sources"] = gardes
    conn.commit()
    return retires


# ---------------------------------------------------------------- Passage

def enrichir(limite: int | None = None, force: bool = False, region: str | None = None,
             avec_ia: bool = True, verbeux: bool = True, nettoyer_seulement: bool = False) -> dict:
    regl = decouverte.reglages()
    secteurs = {k: v for k, v in regl["secteurs"].items() if not k.startswith("_")}
    avec_ia = avec_ia and analyse.modele_disponible()
    tous = [c for c in decouverte.lister(statut=None, limite=100000) if c["statut"] != "rejete" and c.get("siren")]
    interdits = noms_partages([c["nom"] for c in tous])
    candidats = [c for c in decouverte.lister(statut=None, limite=100000, region=region)
                 if c["statut"] != "rejete" and c.get("siren")]
    seuil = (datetime.now() - timedelta(days=DELAI_REENRICHISSEMENT)).isoformat()
    a_faire = [c for c in candidats if force or not c.get("enrichi_le") or c["enrichi_le"] < seuil]
    sautees = len(candidats) - len(a_faire)
    if limite:
        a_faire = a_faire[:limite]
    bilan = {"entreprises": len(a_faire), "sautees": sautees, "signaux": 0,
             "avec_signal": 0, "par_categorie": {}, "erreurs": 0, "ia": avec_ia}
    if verbeux:
        print(f"[ENRICHISSEMENT] {len(a_faire)} entreprises à traiter "
              f"({bilan['sautees']} déjà à jour) · analyse des articles : {'Qwen' if avec_ia else 'mots-clés'}")
    with decouverte.connexion() as conn:
        retires = nettoyer_presse(conn, candidats, interdits, secteurs)
        if verbeux and retires:
            print(f"  Nettoyage : {retires} signaux de presse retirés (article qui ne cite pas vraiment l'entreprise)")
        if nettoyer_seulement:
            return {**bilan, "nettoyes": retires}
        ajout_archive = archiver_presse(conn)
        archive = articles_archive(conn)
        google = web.autorise_par_robots("https://news.google.com/rss/search?q=test")
        bilan["notes"] = [f"Archive presse : {len(archive)} articles des médias suivis (+{ajout_archive} ce passage)",
                          "Google Actualités : " + ("autorisé" if google else "refusé par son robots.txt, non utilisé")]
        if verbeux:
            for n in bilan["notes"]:
                print(f"  {n}")
        for i, c in enumerate(a_faire, 1):
            principal, alias = noms_recherche(c["nom"], interdits)
            nouveaux = []
            try:
                nouveaux += signaux_bodacc(c["siren"], c["nom"])
            except (requests.RequestException, ValueError):
                bilan["erreurs"] += 1
            try:
                articles = filtrer(archive, alias)
                # Recherche par le nom court quand il existe (« Lindt » plutôt que « Lindt Et Sprungli »)
                terme = alias[1] if len(alias) > 1 and len(alias[1].split()) < len(principal.split()) else principal
                articles += filtrer(recherche_medias(terme.title() if terme.isupper() else terme), alias)
                if google:
                    articles += articles_presse(principal, alias, c.get("secteur"))
                vus, uniques = set(), []
                limite_date = (date.today() - timedelta(days=JOURS)).isoformat()
                for a in articles:
                    if a["url"] and a["url"] not in vus and (not a["date"] or a["date"] >= limite_date):
                        vus.add(a["url"])
                        uniques.append(a)
                articles = sorted(uniques, key=lambda a: a["date"] or "", reverse=True)
                if avec_ia:
                    # Les mots-clés classent mal la presse (« barquettes en papier » -> expansion) :
                    # avec Qwen, on n'analyse que les plus récents et on ignore le reste
                    articles = articles[:MAX_ARTICLES_IA]
                for j, a in enumerate(articles):
                    s = classer_article(a, principal, avec_ia)
                    if s:
                        nouveaux.append(s)
            except (requests.RequestException, ValueError):
                bilan["erreurs"] += 1
            connus = {s["url"] for s in c["sources"]}
            ajoutes = [s for s in nouveaux if s["url"] not in connus]
            signaux = c["sources"] + ajoutes
            fiche = {**c, "signaux": signaux, "sources": c.get("sources_canaux") or []}
            score, detail, raisons = decouverte.noter(fiche, secteurs)
            conn.execute("UPDATE candidats SET sources = ?, score = ?, detail = ?, raisons = ?, enrichi_le = ?, "
                         "maj_le = ? WHERE id = ?",
                         (json.dumps(signaux, ensure_ascii=False), score, json.dumps(detail),
                          json.dumps(raisons, ensure_ascii=False), datetime.now().isoformat(timespec="seconds"),
                          store.maintenant(), c["id"]))
            conn.commit()
            bilan["signaux"] += len(ajoutes)
            bilan["avec_signal"] += bool(signaux)
            for s in ajoutes:
                bilan["par_categorie"][s["categorie"]] = bilan["par_categorie"].get(s["categorie"], 0) + 1
            if verbeux:
                print(f"  {i:>3}/{len(a_faire)} {principal[:45]:<45} +{len(ajoutes)} signal(aux)")
    sites_ok = [u for u, ok in _recherche_site.items() if ok]
    bilan["notes"].append(f"Recherche par mot sur les sites des médias : {len(sites_ok)} site(s) utilisable(s)")
    if verbeux:
        print(f"\n  {bilan['notes'][-1]}")
        print(f"\nBilan : {bilan['signaux']} nouveaux signaux · {bilan['avec_signal']} / {len(a_faire)} entreprises "
              f"avec au moins un signal · erreurs : {bilan['erreurs']}")
        for cat, n in sorted(bilan["par_categorie"].items(), key=lambda x: -x[1]):
            print(f"  {cat} : {n}")
    return bilan
