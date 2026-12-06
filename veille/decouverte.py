"""Découverte de NOUVEAUX prospects : des entreprises qui partagent les centres d'intérêt
de Givaudan (arômes, parfums, cosmétiques, boissons, alimentation) et qui ne sont pas encore suivies.

Quatre canaux autorisés :
  1. registre   registre officiel des entreprises, filtré par secteur (NAF) et par taille
  2. annonces   annonces légales récentes (créations, rachats) sur les mots du secteur
  3. presse     articles thématiques ; l'IA repère les entreprises citées dans les titres
  4. emploi     offres d'emploi pour des métiers de formulation (si clés France Travail)

Chaque candidat reçoit un score d'adéquation expliqué et garde ses sources.
Le commercial valide ou rejette ; un candidat validé passe en surveillance continue.

Pas de réseaux sociaux : LinkedIn, Instagram ou Facebook interdisent l'aspiration
automatique (conditions d'utilisation et RGPD). Le commercial les consulte à la main.
"""

import json
from datetime import date, datetime, timedelta

import requests

from veille import analyse, config, referentiel, store, web
from veille.config import ENTREPRISES_PATH
from veille.sources import (BODACC_URL, GDELT_URL, FT_SEARCH, _date_gdelt, _jeton_ft, articles_rss, court,
                            france_travail_actif, mentionne, normaliser)

DECOUVERTE_PATH = ENTREPRISES_PATH.parent / "decouverte.json"
REGISTRE_URL = "https://recherche-entreprises.api.gouv.fr/search"

# Tranche d'effectif INSEE -> (libellé, points de taille sur 20)
# Très petites entreprises (moins de 10 salariés) : cherchées à part, sinon elles prennent la place des grandes
CODES_TPE = {"01", "02", "03"}

TRANCHES = {
    "01": ("1 ou 2 salariés", 1), "02": ("3 à 5 salariés", 2), "03": ("6 à 9 salariés", 3),
    "11": ("10 à 19 salariés", 4), "12": ("20 à 49 salariés", 6), "21": ("50 à 99 salariés", 9),
    "22": ("100 à 199 salariés", 11), "31": ("200 à 249 salariés", 13), "32": ("250 à 499 salariés", 14),
    "41": ("500 à 999 salariés", 16), "42": ("1 000 à 1 999 salariés", 17), "51": ("2 000 à 4 999 salariés", 18),
    "52": ("5 000 à 9 999 salariés", 19), "53": ("10 000 salariés et plus", 20),
}

SCHEMA_CANDIDATS = """
CREATE TABLE IF NOT EXISTS candidats (
    id TEXT PRIMARY KEY,              -- SIREN, ou « nom:<nom normalisé> » pour une entreprise étrangère
    nom TEXT, siren TEXT, naf TEXT, secteur TEXT, segment TEXT, ville TEXT, tranche TEXT,
    score REAL, detail TEXT, raisons TEXT, sources TEXT,
    statut TEXT DEFAULT 'nouveau',    -- nouveau | valide | rejete
    decouvert_le TEXT, maj_le TEXT
);
"""

# Colonnes ajoutées après la première version : ajoutées aux bases existantes au démarrage
COLONNES_AJOUTEES = {
    "categorie": "TEXT",  # catégorie Givaudan (Beverages, Dairy…)
    "region_code": "TEXT", "region": "TEXT", "departement": "TEXT",
    "categorie_entreprise": "TEXT",  # PME | ETI | GE (INSEE)
    "ca": "REAL", "annee_ca": "INTEGER", "croissance_ca": "REAL", "finances": "TEXT",
    "adresse": "TEXT", "nb_etablissements": "INTEGER", "resultat_net": "REAL",
    "enrichi_le": "TEXT",             # dernière recherche de signaux (python -m veille enrichir)
}


def reglages() -> dict:
    return json.loads(DECOUVERTE_PATH.read_text(encoding="utf-8"))


def segments_actifs(regl: dict) -> set[str]:
    """Segments prospectés (par défaut les deux). Product cible d'abord les arômes."""
    return set((regl.get("segments_actifs") or {}).get("liste") or ["Taste & Wellbeing", "Fragrance & Beauty"])


def secteurs_actifs(regl: dict) -> dict:
    actifs = segments_actifs(regl)
    return {k: v for k, v in regl["secteurs"].items() if not k.startswith("_") and v.get("segment") in actifs}


def connexion():
    conn = store.connexion()
    conn.executescript(SCHEMA_CANDIDATS)
    existantes = {l["name"] for l in conn.execute("PRAGMA table_info(candidats)")}
    for nom, type_sql in COLONNES_AJOUTEES.items():
        if nom not in existantes:
            conn.execute(f"ALTER TABLE candidats ADD COLUMN {nom} {type_sql}")
    return conn


# ==================================================================
# Fiche d'un candidat (fusion des canaux)
# ==================================================================

def fiche_depuis_registre(r: dict, secteurs: dict) -> dict:
    siege = r.get("siege") or {}
    naf = r.get("activite_principale") or siege.get("activite_principale")
    secteur = secteurs.get(naf, {})
    nom = (r.get("nom_complet") or r.get("nom_raison_sociale") or "").replace(" ()", "").strip()
    region_code = siege.get("region")
    finances = referentiel.finances_propres(r.get("finances"))
    return {
        "id": r.get("siren"),
        "nom": nom,
        "siren": r.get("siren"),
        "naf": naf,
        "secteur": secteur.get("libelle"),
        "segment": secteur.get("segment"),
        "categorie": secteur.get("categorie"),
        "ville": siege.get("libelle_commune"),
        "region_code": region_code,
        "region": referentiel.REGIONS.get(region_code or ""),
        "departement": siege.get("departement"),
        "adresse": siege.get("adresse"),
        "nb_etablissements": r.get("nombre_etablissements_ouverts"),
        "resultat_net": referentiel.resultat_net(r.get("finances")),
        "tranche": r.get("tranche_effectif_salarie"),
        "categorie_entreprise": r.get("categorie_entreprise"),
        "finances": finances,
        **referentiel.croissance_ca(r.get("finances")),
        "etat": r.get("etat_administratif"),
        "signaux": [],
        "sources": [],
    }


def resoudre(nom: str, secteurs: dict) -> dict | None:
    """Retrouve dans le registre officiel une entreprise citée par son nom.
    None si elle n'existe pas en France (entreprise étrangère) ou si le nom est ambigu."""
    try:
        r = web.get_api(REGISTRE_URL, params={"q": nom, "per_page": 5, "etat_administratif": "A"})
        r.raise_for_status()
        resultats = r.json().get("results", [])
    except (requests.RequestException, ValueError):
        return None
    cible = normaliser(nom)
    if not cible:
        return None

    def correspond(res: dict) -> bool:
        # Nom identique, ou nom officiel qui COMMENCE par le nom cité (« Exemple » -> « EXEMPLE FRANCE … »).
        # Un nom cité qui n'apparaît qu'au milieu (« Moulins » dans « … DE MOULINS ») est refusé.
        noms = [normaliser(res.get(c) or "") for c in ("nom_complet", "nom_raison_sociale", "sigle")]
        return any(n == cible or n.startswith(cible + " ") for n in noms if n)

    valides = [res for res in resultats if correspond(res)]
    # Si plusieurs, préférer une entreprise d'un secteur cible
    valides.sort(key=lambda res: (res.get("activite_principale") not in secteurs))
    return fiche_depuis_registre(valides[0], secteurs) if valides else None


def resoudre_siren(siren: str, secteurs: dict) -> dict | None:
    try:
        r = web.get_api(REGISTRE_URL, params={"q": siren, "per_page": 1})
        r.raise_for_status()
        res = next((x for x in r.json().get("results", []) if x.get("siren") == siren), None)
    except (requests.RequestException, ValueError):
        return None
    return fiche_depuis_registre(res, secteurs) if res else None


def fiche_sans_siren(nom: str, segment: str | None) -> dict:
    return {"id": f"nom:{normaliser(nom)}", "nom": nom, "siren": None, "naf": None, "secteur": None,
            "segment": segment, "categorie": None, "ville": None, "region_code": None, "region": None,
            "departement": None, "adresse": None, "nb_etablissements": None, "resultat_net": None,
            "tranche": None, "categorie_entreprise": None, "finances": {},
            "ca": None, "annee_ca": None, "croissance_ca": None, "annees_ca": 0,
            "etat": None, "signaux": [], "sources": []}


def fusionner(candidats: dict, fiche: dict, signal: dict | None = None) -> None:
    existant = candidats.setdefault(fiche["id"], fiche)
    for cle in ("naf", "secteur", "segment", "categorie", "ville", "region_code", "region", "departement",
                "adresse", "nb_etablissements", "resultat_net",
                "tranche", "categorie_entreprise", "finances", "ca", "annee_ca", "croissance_ca", "annees_ca", "siren"):
        existant[cle] = existant.get(cle) or fiche.get(cle)
    if signal and all(s["url"] != signal["url"] for s in existant["signaux"]):
        existant["signaux"].append(signal)
    canal = signal["canal"] if signal else "registre"
    if canal not in existant["sources"]:
        existant["sources"].append(canal)


# ==================================================================
# Les quatre canaux
# ==================================================================

def canal_registre(regl: dict, candidats: dict, bilan: dict) -> None:
    secteurs = {k: v for k, v in regl["secteurs"].items() if not k.startswith("_")}
    codes = regl["tranches_effectif"]["codes"]
    groupes = [g for g in ([c for c in codes if c not in CODES_TPE], [c for c in codes if c in CODES_TPE]) if g]
    for naf in secteurs_actifs(regl):
        for groupe in groupes:  # d'abord les entreprises de 10 salariés et plus, puis les TPE
            for page in range(1, regl.get("pages_par_secteur", 1) + 1):
                params = {"activite_principale": naf, "etat_administratif": "A", "per_page": 25, "page": page,
                          "tranche_effectif_salarie": ",".join(groupe)}
                if regl.get("region"):
                    params["region"] = regl["region"]
                r = web.get_api(REGISTRE_URL, params=params)
                r.raise_for_status()
                resultats = r.json().get("results", [])
                for res in resultats:
                    fusionner(candidats, fiche_depuis_registre(res, secteurs))
                bilan["registre"] += len(resultats)
                if len(resultats) < 25:
                    break

def canal_annonces(regl: dict, candidats: dict, bilan: dict) -> None:
    secteurs = {k: v for k, v in regl["secteurs"].items() if not k.startswith("_")}
    a = regl["annonces_legales"]
    debut = (date.today() - timedelta(days=a["jours"])).isoformat()
    actifs = segments_actifs(regl)
    for entree in a["mots"]:
        mot = entree["mot"] if isinstance(entree, dict) else entree
        if isinstance(entree, dict) and entree.get("segment") not in actifs:
            continue
        r = web.get_api(BODACC_URL, params={
            "where": f'"{mot}" and (familleavis_lib="Créations" or familleavis_lib="Ventes et cessions") '
                     f"and dateparution >= date'{debut}'",
            "order_by": "dateparution desc", "limit": 50,
        })
        r.raise_for_status()
        for rec in r.json().get("results", []):
            registre = rec.get("registre") or []
            siren = next((x for x in registre if str(x).isdigit() and len(str(x)) == 9), None)
            nom = rec.get("commercant")
            if not (siren and nom):
                continue
            fiche = resoudre_siren(siren, secteurs) or {**fiche_sans_siren(nom, None), "id": siren, "siren": siren}
            fusionner(candidats, fiche, {
                "canal": "annonces", "type": rec.get("familleavis_lib"),
                "titre": f"{rec.get('familleavis_lib')} — {nom} (mot « {mot} »)",
                "url": rec.get("url_complete") or BODACC_URL, "date": rec.get("dateparution"),
            })
            bilan["annonces"] += 1


EXTRACTION = """On te donne des titres d'articles numérotés. Liste les ENTREPRISES citées qui fabriquent
ou vendent sous leur marque des produits alimentaires, des boissons, des cosmétiques, des parfums
ou des produits d'hygiène. Ignore les médias, les distributeurs, les personnes et les institutions.
Recopie le nom EXACTEMENT comme dans le titre. Réponds en JSON :
{"entreprises": [{"nom": "...", "titre": numéro}]}"""

SCHEMA_EXTRACTION = {
    "type": "object", "required": ["entreprises"],
    "properties": {"entreprises": {"type": "array", "items": {
        "type": "object", "required": ["nom", "titre"],
        "properties": {"nom": {"type": "string"}, "titre": {"type": "integer"}}}}},
}


def extraire_entreprises(titres: list[str]) -> list[tuple[str, int]]:
    """Noms d'entreprises cités dans les titres (IA). Un nom absent du titre est rejeté."""
    if not titres or not analyse.modele_disponible():
        return []
    contenu = "\n".join(f"{i}. {t}" for i, t in enumerate(titres, 1))
    corps = {"model": config.MODELE, "stream": False, "format": SCHEMA_EXTRACTION, "think": False,
             "messages": [{"role": "system", "content": EXTRACTION}, {"role": "user", "content": contenu}],
             "options": {"temperature": 0, "num_predict": 600}}
    try:
        r = requests.post(f"{config.OLLAMA_URL}/api/chat", json=corps, timeout=180)
        if r.status_code == 400:
            corps.pop("think")
            r = requests.post(f"{config.OLLAMA_URL}/api/chat", json=corps, timeout=180)
        r.raise_for_status()
        liste = json.loads(r.json()["message"]["content"]).get("entreprises", [])
    except (requests.RequestException, ValueError, KeyError, AttributeError):
        return []
    resultat = []
    for e in liste:
        try:
            nom, i = str(e["nom"]).strip(), int(e["titre"])
        except (KeyError, TypeError, ValueError):
            continue
        # Garde-fou anti-invention : le nom doit figurer tel quel dans le titre indiqué
        if 1 <= i <= len(titres) and len(nom) >= 3 and mentionne(titres[i - 1], [nom]):
            resultat.append((nom, i - 1))
    return resultat


def _ajouter_articles(articles: list[dict], segment_defaut, candidats, bilan, secteurs, canal_libelle):
    """Fait extraire par l'IA les entreprises citées dans les titres, par paquets de 25."""
    for debut in range(0, len(articles), 25):
        paquet = articles[debut:debut + 25]
        for nom, i in extraire_entreprises([a["titre"] for a in paquet]):
            a = paquet[i]
            segment = a.get("segment") or segment_defaut
            fiche = resoudre(nom, secteurs) or fiche_sans_siren(nom, segment)
            fiche["segment"] = fiche.get("segment") or segment
            fusionner(candidats, fiche, {"canal": "presse", "type": f"Article · {a['source']}",
                                         "titre": a["titre"], "url": a["url"], "date": a.get("date")})
            bilan["presse"] += 1


def canal_presse(regl: dict, candidats: dict, bilan: dict) -> None:
    secteurs = {k: v for k, v in regl["secteurs"].items() if not k.startswith("_")}
    p = regl["presse"]
    if not analyse.modele_disponible():
        bilan["notes"].append("Presse : le modèle local est nécessaire pour repérer les entreprises dans les titres")
        return

    # a) Médias spécialisés (flux RSS) : tous leurs articles parlent du secteur
    try:
        actifs = segments_actifs(regl)
        rss = [{**a, "source": a["media"]} for a in articles_rss(p["jours"])
               if a.get("url") and (not a.get("segment") or a["segment"] in actifs)]
        bilan["notes"].append(f"Presse spécialisée : {len(rss)} articles récents lus dans les flux RSS autorisés")
        _ajouter_articles(rss, None, candidats, bilan, secteurs, "rss")
    except Exception as e:
        bilan["notes"].append(f"Presse spécialisée : {type(e).__name__} {e}"[:200])

    # b) Presse mondiale (GDELT) : abandonnée pour ce passage dès le premier refus
    for requete in [q for q in p["requetes"] if q.get("segment") in segments_actifs(regl)]:
        try:
            r = web.get_api(GDELT_URL, params={
                "query": f"{requete['q']} sourcelang:{p['langue']}", "mode": "ArtList", "format": "json",
                "maxrecords": 50, "sort": "DateDesc", "timespan": f"{p['jours']}d"})
            r.raise_for_status()
            articles = r.json().get("articles", [])
        except (requests.RequestException, ValueError) as e:
            bilan["notes"].append(f"Presse mondiale (GDELT) indisponible depuis ce réseau, ignorée pour ce passage "
                                  f"({type(e).__name__})")
            return
        _ajouter_articles([{"titre": a.get("title", ""), "url": a.get("url"), "source": a.get("domain", "GDELT"),
                            "date": _date_gdelt(a.get("seendate"))} for a in articles if a.get("url")],
                          requete["segment"], candidats, bilan, secteurs, "gdelt")


def canal_emploi(regl: dict, candidats: dict, bilan: dict) -> None:
    if not france_travail_actif():
        bilan["notes"].append("Emploi : clés France Travail absentes, canal ignoré")
        return
    secteurs = {k: v for k, v in regl["secteurs"].items() if not k.startswith("_")}
    for entree in regl["emploi"]["metiers"]:
        metier = entree["metier"] if isinstance(entree, dict) else entree
        if isinstance(entree, dict) and entree.get("segment") not in segments_actifs(regl):
            continue
        r = web.get_api(FT_SEARCH, params={"motsCles": metier, "range": "0-49"},
                        headers={"Authorization": f"Bearer {_jeton_ft()}", "Accept": "application/json"})
        if r.status_code == 204:
            continue
        r.raise_for_status()
        for o in r.json().get("resultats", []):
            employeur = (o.get("entreprise") or {}).get("nom")
            if not employeur:
                continue  # offre anonyme
            fiche = resoudre(employeur, secteurs) or fiche_sans_siren(employeur, None)
            fusionner(candidats, fiche, {
                "canal": "emploi", "type": f"Recrute : {metier}", "titre": o.get("intitule"),
                "url": (o.get("origineOffre") or {}).get("urlOrigine")
                       or f"https://candidat.francetravail.fr/offres/recherche/detail/{o.get('id')}",
                "date": (o.get("dateCreation") or "")[:10] or None,
            })
            bilan["emploi"] += 1


CANAUX = {"registre": canal_registre, "annonces": canal_annonces, "presse": canal_presse, "emploi": canal_emploi}


# ==================================================================
# Score d'adéquation expliqué (sur 100)
# ==================================================================

def noter(c: dict, secteurs: dict) -> tuple[float, dict, list[str]]:
    raisons, detail = [], {}

    # Adéquation au secteur (40)
    secteur = secteurs.get(c.get("naf") or "")
    if secteur:
        pts = 40 * secteur["poids"]
        raisons.append(f"Secteur « {secteur['libelle']} » ({c['naf']}), cible {secteur['segment']}")
    elif any(s["canal"] == "presse" for s in c["signaux"]):
        pts = 20
        raisons.append("Citée dans la presse sur un thème Givaudan (secteur officiel non vérifié)")
    elif c.get("naf"):
        pts = 8
        raisons.append(f"Activité officielle {c['naf']} hors des secteurs cibles : à vérifier")
    else:
        pts = 12
        raisons.append("Secteur inconnu (entreprise non trouvée dans le registre français)")
    detail["adequation"] = round(pts, 1)

    # Taille (20)
    libelle, pts = TRANCHES.get(c.get("tranche") or "", (None, 0))
    detail["taille"] = pts
    raisons.append(f"Taille : {libelle}" if libelle else "Taille inconnue")

    # Signaux (25) : un signal récent compte, plusieurs canaux comptent davantage
    canaux = {s["canal"] for s in c["signaux"]}
    detail["signaux"] = min(25, 8 * len(c["signaux"]) + 4 * max(0, len(canaux) - 1))
    for s in c["signaux"][:3]:
        raisons.append(f"{s['type']} ({s.get('date') or 'date inconnue'})")

    # Récence (15)
    dates = [s["date"] for s in c["signaux"] if s.get("date")]
    if dates:
        age = (date.today() - date.fromisoformat(max(dates)[:10])).days
        detail["recence"] = 15 if age <= 30 else 10 if age <= 90 else 5 if age <= 180 else 0
    else:
        detail["recence"] = 0

    total = round(sum(detail.values()), 1)
    detail["canaux"] = sorted(set(c.get("sources", [])) | canaux)
    return total, detail, raisons


# ==================================================================
# Passage de découverte
# ==================================================================

def deja_suivies() -> tuple[set, list]:
    donnees = json.loads(ENTREPRISES_PATH.read_text(encoding="utf-8"))
    sirens, noms = set(), []
    for e in donnees["entreprises"]:
        sirens.update(e.get("sirens", []))
        noms.extend(a for a in e.get("alias", []) + [e["nom"]] if a)
    return sirens, noms


def raison_exclusion(c: dict, exclusions: list, clients: list, sirens_suivis: set,
                     noms_suivis: list, tailles: set, secteurs: dict | None = None,
                     actifs: set | None = None) -> str | None:
    """Pourquoi un candidat n'est pas proposé (None s'il l'est)."""
    if not c.get("nom") or c.get("etat") == "C":
        return "fermée ou sans nom"
    if mentionne(c["nom"], exclusions):
        return "concurrent"
    if clients and mentionne(c["nom"], clients):
        return "client connu"
    # « Groupe Rocher Operations » contient « Groupe Rocher », déjà suivi
    if c.get("siren") in sirens_suivis or mentionne(c["nom"], noms_suivis):
        return "déjà suivie"
    # Trouvée seulement par une annonce légale : il faut une taille connue et suffisante
    # (évite les petits commerces : boulangeries, boutiques…)
    if set(c.get("sources", [])) <= {"annonces"} and c.get("tranche") not in tailles:
        return "trop petite ou taille inconnue"
    if secteurs is not None:
        # Introuvable au registre français : identité, secteur et taille impossibles à vérifier
        if not c.get("siren"):
            return "non vérifiée au registre"
        # Secteur officiel connu mais hors cible : fournisseur de l'industrie (machines, emballages,
        # logiciels, logistique…) cité par la presse spécialisée, pas un client d'arômes
        if c.get("naf") and c["naf"] not in secteurs:
            return "hors secteur cible"
    if actifs is not None and c.get("segment") and c["segment"] not in actifs:
        return "hors segment prospecté"
    return None


def decouvrir(canaux: list[str] | None = None, verbeux: bool = True) -> dict:
    regl = reglages()
    secteurs = {k: v for k, v in regl["secteurs"].items() if not k.startswith("_")}
    exclusions = regl["exclusions"]["noms"]
    canaux = canaux or list(CANAUX)
    bilan = {"debut": store.maintenant(), "registre": 0, "annonces": 0, "presse": 0, "emploi": 0,
             "candidats": 0, "nouveaux": 0, "exclus": 0, "exclusions": {}, "notes": []}
    candidats: dict[str, dict] = {}

    for nom in canaux:
        if verbeux:
            print(f"[DÉCOUVERTE] Canal {nom}…", flush=True)
        try:
            CANAUX[nom](regl, candidats, bilan)
        except Exception as e:  # un canal en panne n'arrête pas les autres
            bilan["notes"].append(f"{nom} : {type(e).__name__} {e}"[:200])

    sirens_suivis, noms_suivis = deja_suivies()
    clients = regl["exclusions"].get("clients_connus", [])
    tailles = set(regl["tranches_effectif"]["codes"])
    with connexion() as conn:
        for c in candidats.values():
            raison = raison_exclusion(c, exclusions, clients, sirens_suivis, noms_suivis, tailles,
                                      secteurs, segments_actifs(regl))
            if raison:
                bilan["exclus"] += 1
                bilan["exclusions"][raison] = bilan["exclusions"].get(raison, 0) + 1
                conn.execute("DELETE FROM candidats WHERE id = ? AND statut = 'nouveau'", (c["id"],))
                continue
            score, detail, raisons = noter(c, secteurs)
            ancien = conn.execute("SELECT sources, statut FROM candidats WHERE id = ?", (c["id"],)).fetchone()
            signaux = c["signaux"]
            if ancien:
                anciens = json.loads(ancien["sources"])
                ancien_detail = conn.execute("SELECT detail FROM candidats WHERE id = ?", (c["id"],)).fetchone()
                c["sources"] = sorted(set(c["sources"]) | set(json.loads(ancien_detail["detail"]).get("canaux", [])))
                signaux = anciens + [s for s in signaux if all(s["url"] != a["url"] for a in anciens)]
                c["signaux"] = signaux
                score, detail, raisons = noter(c, secteurs)
            else:
                bilan["nouveaux"] += 1
            conn.execute(
                "INSERT INTO candidats (id, nom, siren, naf, secteur, segment, categorie, ville, region_code, region, "
                "departement, tranche, categorie_entreprise, ca, annee_ca, croissance_ca, finances, adresse, "
                "nb_etablissements, resultat_net, score, detail, raisons, sources, decouvert_le, maj_le) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET nom=excluded.nom, score=excluded.score, detail=excluded.detail, "
                "raisons=excluded.raisons, sources=excluded.sources, maj_le=excluded.maj_le, "
                "naf=COALESCE(candidats.naf, excluded.naf), tranche=COALESCE(excluded.tranche, candidats.tranche), "
                "categorie=COALESCE(excluded.categorie, candidats.categorie), "
                "region_code=COALESCE(excluded.region_code, candidats.region_code), "
                "region=COALESCE(excluded.region, candidats.region), "
                "departement=COALESCE(excluded.departement, candidats.departement), "
                "categorie_entreprise=COALESCE(excluded.categorie_entreprise, candidats.categorie_entreprise), "
                "ca=COALESCE(excluded.ca, candidats.ca), annee_ca=COALESCE(excluded.annee_ca, candidats.annee_ca), "
                "croissance_ca=COALESCE(excluded.croissance_ca, candidats.croissance_ca), "
                "finances=CASE WHEN excluded.finances != '{}' THEN excluded.finances ELSE candidats.finances END, "
                "adresse=COALESCE(excluded.adresse, candidats.adresse), "
                "nb_etablissements=COALESCE(excluded.nb_etablissements, candidats.nb_etablissements), "
                "resultat_net=COALESCE(excluded.resultat_net, candidats.resultat_net)",
                (c["id"], c["nom"], c.get("siren"), c.get("naf"), c.get("secteur"), c.get("segment"),
                 c.get("categorie"), c.get("ville"), c.get("region_code"), c.get("region"), c.get("departement"),
                 c.get("tranche"), c.get("categorie_entreprise"), c.get("ca"), c.get("annee_ca"),
                 c.get("croissance_ca"), json.dumps(c.get("finances") or {}), c.get("adresse"),
                 c.get("nb_etablissements"), c.get("resultat_net"), score, json.dumps(detail),
                 json.dumps(raisons, ensure_ascii=False), json.dumps(signaux, ensure_ascii=False),
                 store.maintenant(), store.maintenant()))
            bilan["candidats"] += 1

        # Nettoyage des candidats enregistrés lors des passages précédents qui ne respectent plus les
        # règles (segment retiré, secteur hors cible, entreprise non vérifiée). Validés et rejetés gardés.
        actifs = sorted(segments_actifs(regl))
        codes = sorted(secteurs)
        retires = conn.execute(
            f"DELETE FROM candidats WHERE statut = 'nouveau' AND (siren IS NULL OR siren = '' "
            f"OR (naf IS NOT NULL AND naf NOT IN ({','.join('?' * len(codes))})) "
            f"OR (segment IS NOT NULL AND segment NOT IN ({','.join('?' * len(actifs))})))",
            (*codes, *actifs)).rowcount
        if retires:
            bilan["notes"].append(f"Base nettoyée : {retires} anciens candidats retirés (hors segment, "
                                  f"hors secteur cible ou non vérifiés)")
        bilan["total_base"] = conn.execute("SELECT COUNT(*) FROM candidats WHERE statut = 'nouveau'").fetchone()[0]

    if verbeux:
        print(f"\nBilan découverte : {bilan['candidats']} candidats ({bilan['nouveaux']} nouveaux), "
              f"{bilan['exclus']} écartés. Segments prospectés : {', '.join(sorted(segments_actifs(regl)))}.\n"
              f"  Candidats à traiter dans la base : {bilan['total_base']}")
        for raison, n in sorted(bilan["exclusions"].items(), key=lambda x: -x[1]):
            print(f"  Écartés ({raison}) : {n}")
        print(f"  Trouvés par canal : registre {bilan['registre']} · annonces {bilan['annonces']} · "
              f"presse {bilan['presse']} · emploi {bilan['emploi']}")
        for n in bilan["notes"]:
            print(f"  Note : {n}")
    return bilan


def lister(statut: str | None = "nouveau", segment: str | None = None, limite: int = 20,
           region: str | None = None) -> list[dict]:
    """Candidats triés par score. region : code INSEE (« 11 ») ou nom (« Île-de-France »)."""
    conditions, params = [], []
    if statut:
        conditions.append("statut = ?")
        params.append(statut)
    if segment:
        conditions.append("segment = ?")
        params.append(segment)
    if region:
        code = referentiel.code_region(region)
        if code is None:
            raise ValueError(f"Région inconnue : {region}")
        conditions.append("region_code = ?")
        params.append(code)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with connexion() as conn:
        lignes = conn.execute(f"SELECT * FROM candidats {where} ORDER BY score DESC LIMIT ?",
                              (*params, limite)).fetchall()
    resultat = []
    for l in lignes:
        d = dict(l)
        for cle in ("detail", "raisons", "sources"):
            d[cle] = json.loads(d[cle] or "[]")
        d["finances"] = json.loads(d.get("finances") or "{}")
        d["taille"] = TRANCHES.get(d.get("tranche") or "", ("taille inconnue", 0))[0]
        d["sources_canaux"] = d["detail"].pop("canaux", None) or sorted({s["canal"] for s in d["sources"]})
        resultat.append(d)
    return resultat


def changer_statut(candidat_id: str, statut: str) -> dict:
    """Valider ajoute le candidat à la surveillance continue (veille/entreprises.json)."""
    with connexion() as conn:
        ligne = conn.execute("SELECT * FROM candidats WHERE id = ?", (candidat_id,)).fetchone()
        if not ligne:
            raise KeyError(candidat_id)
        conn.execute("UPDATE candidats SET statut = ?, maj_le = ? WHERE id = ?",
                     (statut, store.maintenant(), candidat_id))
    if statut == "valide":
        donnees = json.loads(ENTREPRISES_PATH.read_text(encoding="utf-8"))
        identifiant = normaliser(ligne["nom"]).replace(" ", "-")
        if all(e["id"] != identifiant for e in donnees["entreprises"]):
            donnees["entreprises"].append({
                "id": identifiant, "nom": ligne["nom"], "alias": [ligne["nom"]],
                "sirens": [ligne["siren"]] if ligne["siren"] else [], "segment": ligne["segment"],
                "actif": True, "origine": f"découverte le {date.today().isoformat()}"})
            ENTREPRISES_PATH.write_text(json.dumps(donnees, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"id": candidat_id, "nom": ligne["nom"], "statut": statut}
