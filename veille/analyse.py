"""Analyse d'un document : est-ce un signal commercial pour Givaudan, et lequel ?

Trois niveaux, du plus sûr au plus souple :
1. La source dit déjà de quoi il s'agit (BODACC, offre d'emploi) : règle directe.
2. Le modèle local (Qwen via Ollama) lit le titre et l'extrait et répond en JSON contrôlé.
3. Si le modèle est indisponible ou répond mal : classement par mots-clés.

Le modèle n'invente rien : il ne voit que le document, et sa réponse est rejetée
si le type de signal n'est pas dans la liste autorisée.
"""

import json

import requests

from veille.config import MODE_ANALYSE, MODELE, OLLAMA_URL
from veille.sources import normaliser

TYPES = {
    "reformulation": "Reformulation (sucre, sel, Nutri-Score, allergène, clean label)",
    "recrutement": "Recrutement",
    "lancement_produit": "Lancement de produit",
    "investissement": "Investissement",
    "expansion": "Expansion ou ouverture",
    "partenariat": "Partenariat",
    "acquisition_cession": "Acquisition ou cession",
    "changement_structure": "Changement de direction ou de structure",
    "innovation": "Innovation ou R&D",
    "resultats_financiers": "Résultats financiers",
    "reglementation": "Réglementation",
    "risque": "Risque (difficulté, procédure)",
    "autre": "Autre",
}

POLARITES = {"opportunite", "information", "risque"}

# Classement de secours par mots-clés (texte normalisé, sans accents)
MOTS_CLES = [
    ("reformulation", ["reformule", "reformulation", "reformuler", "moins de sucre", "reduction du sucre",
                       "reduire le sucre", "sans sucre ajoute", "nutri score", "nutriscore", "moins de sel",
                       "sans additif", "sans additifs", "clean label", "allergene", "allergenes", "sans nitrite"]),
    ("recrutement", ["recrute", "recrutement", "embauche", "offre d emploi", "hiring", "postes"]),
    ("lancement_produit", ["lance", "lancement", "nouvelle gamme", "nouveau produit", "launch", "collection"]),
    ("investissement", ["investit", "investissement", "millions d euros", "leve", "levee de fonds", "usine"]),
    ("expansion", ["ouvre", "ouverture", "nouveau magasin", "s implante", "international", "expansion"]),
    ("partenariat", ["partenariat", "partenaire", "collaboration", "s associe", "alliance"]),
    ("acquisition_cession", ["rachat", "rachete", "acquisition", "acquiert", "cession", "cede", "fonds"]),
    ("innovation", ["innovation", "brevet", "r d", "recherche", "formulation", "biotech"]),
    ("resultats_financiers", ["chiffre d affaires", "resultats", "croissance", "benefice", "ventes"]),
    ("reglementation", ["reglementation", "interdiction", "norme", "directive", "loi"]),
    ("risque", ["redressement", "liquidation", "plan social", "licenciement", "rappel", "fermeture"]),
]
POLARITE_PAR_TYPE = {"risque": "risque", "resultats_financiers": "information",
                     "changement_structure": "information", "reglementation": "information",
                     "autre": "information"}

CONSIGNE = """Tu fais de la veille commerciale pour Givaudan (arômes et parfums pour l'alimentaire,
les boissons, la beauté et l'hygiène). On te donne UN document sur une entreprise.
Dis s'il contient un signal utile à un commercial, uniquement d'après le document.
N'invente aucun fait, chiffre ni date.
Règles de classement :
- pertinent = true seulement si l'événement peut créer un besoin d'arômes ou de parfums : nouveau produit
  ou recette, reformulation (sucre, sel, Nutri-Score, allergènes, naturalité), nouvelle usine ou ligne,
  investissement, rachat, expansion, recrutement en R&D, innovation ou achats.
- emballage, informatique, RSE, logistique, sponsoring, résultats boursiers seuls : pertinent = false.
- nomination ou départ d'un dirigeant : changement_structure (pas recrutement).
- recrutement : uniquement des embauches ou offres d'emploi.
- reformulation : changement de recette d'un produit existant (moins de sucre, sans additif…).
Réponds en JSON, en français :
{"pertinent": true/false,
 "type_signal": un de [""" + ", ".join(TYPES) + """],
 "polarite": "opportunite" | "information" | "risque",
 "resume": "une phrase factuelle de moins de 30 mots",
 "opportunite_givaudan": "en une phrase, pourquoi c'est utile pour Givaudan, ou vide",
 "date_evenement": "AAAA-MM-JJ si le document la donne, sinon vide"}"""

SCHEMA = {
    "type": "object",
    "required": ["pertinent", "type_signal", "polarite", "resume"],
    "properties": {
        "pertinent": {"type": "boolean"},
        "type_signal": {"type": "string", "enum": list(TYPES)},
        "polarite": {"type": "string", "enum": sorted(POLARITES)},
        "resume": {"type": "string"},
        "opportunite_givaudan": {"type": "string"},
        "date_evenement": {"type": "string"},
    },
}

_etat_modele = {"disponible": None}


def modele_disponible() -> bool:
    if MODE_ANALYSE == "regles":
        return False
    if _etat_modele["disponible"] is None:
        try:
            noms = [m["name"] for m in requests.get(f"{OLLAMA_URL}/api/tags", timeout=3).json().get("models", [])]
            _etat_modele["disponible"] = MODELE in noms or f"{MODELE}:latest" in noms
        except (requests.RequestException, ValueError):
            _etat_modele["disponible"] = False
        if not _etat_modele["disponible"]:
            print(f"[ANALYSE] Modèle {MODELE} indisponible : classement par règles.", flush=True)
    return _etat_modele["disponible"]


def par_regles(doc: dict) -> dict:
    if doc.get("type_suggere"):
        type_signal = doc["type_suggere"]
        polarite = doc.get("polarite_suggeree") or POLARITE_PAR_TYPE.get(type_signal, "opportunite")
        return _resultat(True, type_signal, polarite, doc["titre"], "", "regles")

    # Le titre fait foi ; l'extrait ne sert que si le titre ne dit rien.
    for texte in (doc["titre"], doc.get("extrait", "")):
        texte = f" {normaliser(texte)} "
        for type_signal, mots in MOTS_CLES:
            if any(f" {m} " in texte for m in mots):
                return _resultat(True, type_signal, POLARITE_PAR_TYPE.get(type_signal, "opportunite"),
                                 doc["titre"], "", "regles")
    return _resultat(False, "autre", "information", doc["titre"], "", "regles")


def _resultat(pertinent, type_signal, polarite, resume, opportunite, methode, date_evenement=None):
    return {
        "pertinent": pertinent,
        "type_signal": type_signal,
        "polarite": polarite,
        "resume": " ".join(resume.split())[:300],
        "opportunite_givaudan": opportunite,
        "date_evenement": date_evenement,
        "methode": methode,
    }


def par_llm(doc: dict, entreprise: dict) -> dict | None:
    contenu = (f"Entreprise : {entreprise['nom']}\nSource : {doc['source']} · {doc.get('date_publication') or 'date inconnue'}\n"
               f"Titre : {doc['titre']}\nExtrait : {doc.get('extrait') or '(aucun)'}")
    corps = {
        "model": MODELE, "stream": False, "format": SCHEMA, "think": False,
        "messages": [{"role": "system", "content": CONSIGNE}, {"role": "user", "content": contenu}],
        "options": {"temperature": 0.1, "num_predict": 300},
    }
    try:
        r = requests.post(f"{OLLAMA_URL}/api/chat", json=corps, timeout=120)
        if r.status_code == 400:   # modèle sans mode « think » : on réessaie sans l'option
            corps.pop("think")
            r = requests.post(f"{OLLAMA_URL}/api/chat", json=corps, timeout=120)
        r.raise_for_status()
        sortie = json.loads(r.json()["message"]["content"])
    except (requests.RequestException, ValueError, KeyError):
        return None

    if (not isinstance(sortie, dict) or sortie.get("type_signal") not in TYPES
            or sortie.get("polarite") not in POLARITES or not str(sortie.get("resume", "")).strip()):
        return None
    date_evenement = str(sortie.get("date_evenement") or "")[:10] or None
    return _resultat(bool(sortie.get("pertinent")), sortie["type_signal"], sortie["polarite"],
                     sortie["resume"], str(sortie.get("opportunite_givaudan") or ""), f"llm:{MODELE}",
                     date_evenement if date_evenement and len(date_evenement) == 10 else None)


def analyser(doc: dict, entreprise: dict) -> dict:
    if doc.get("type_suggere"):           # la source fait foi
        return par_regles(doc)
    if modele_disponible():
        resultat = par_llm(doc, entreprise)
        if resultat:
            return resultat
    return par_regles(doc)
