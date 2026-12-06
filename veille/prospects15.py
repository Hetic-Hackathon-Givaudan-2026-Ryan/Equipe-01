"""Les 15 prospects demandés par l'équipe, rangés dans une base de données.

Ce que fait la commande, à partir de la base de la veille (data/processed/veille.db, ouverte en lecture seule) :
  1. choisit 5 TPE, 5 PME et 5 grandes entreprises parmi les entreprises déjà collectées ;
  2. garde pour chacune ses 3 meilleures actualités, avec la source, la date et le lien ;
  3. range les informations selon les 5 critères de Givaudan, avec la source et la date de chaque donnée ;
  4. écrit le tout dans une base SQLite : data/processed/prospects_15.db (4 tables) ;
  5. exporte aussi chaque table en CSV + le schéma SQL dans data/exports/prospects_15/ (pour Abanoub et le tech).

Le scoring n'est pas fait ici : c'est le rôle d'Abanoub. On fournit les données, leur source et leurs limites.

Utilisation (depuis la racine du projet) :
    python -m veille.prospects15              # crée la base et les CSV, affiche le résumé
    python -m veille.prospects15 --detail     # + affiche chaque fiche dans le terminal
    python -m veille.prospects15 --nombre 3   # 3 par taille au lieu de 5
    python -m veille.prospects15 --completer --excel   # + produits, labels, site web, puis fichier Excel complet

Choix des prospects, dans chaque taille :
    - écartées : entreprises en difficulté (procédure collective, radiation), sans SIREN, rejetées,
      et entreprises individuelles au nom d'une personne (RGPD) ;
    - un article de presse n'est gardé que si son titre cite l'entreprise ;
    - TPE : moins de 10 salariés ET classée PME par l'INSEE (une filiale de groupe n'est pas une TPE) ;
    - priorité aux entreprises qui ont de vraies actualités (presse, signaux forts), puis au plus
      grand nombre de signaux, puis à celles dont le chiffre d'affaires est connu.
"""

import argparse
import json
import sqlite3
from datetime import date

import pandas as pd

import re

from veille import completer as compl
from veille.afficher import entreprises, ouvrir
from veille.enrichir import nom_court
from veille.sources import mentionne, normaliser
from veille.config import ROOT_DIR
from veille.export import concurrents, concurrents_cites

BASE_15 = ROOT_DIR / "data" / "processed" / "prospects_15.db"
DOSSIER_CSV = ROOT_DIR / "data" / "exports" / "prospects_15"

TAILLES = {"TPE": "Très petite entreprise (moins de 10 salariés)",
           "PME": "Petite et moyenne entreprise (moins de 250 salariés)",
           "GE": "Grande entreprise (CA inférieur à 1 Md€ ou non publié)",
           "TGE": "Très grande entreprise (CA d'au moins 1 Md€)"}
# L'INSEE n'a pas de catégorie « très grande entreprise » : c'est une règle du projet.
# Parmi les grandes entreprises (GE de l'INSEE), celles dont le dernier CA publié atteint 1 milliard d'euros.
SEUIL_TGE = 1_000_000_000
SRC_REGISTRE = "SIRENE (INSEE), via l'API Recherche d'entreprises de l'État"
SRC_COMPTES = "Comptes annuels publiés, via l'API Recherche d'entreprises de l'État"
SRC_REGLES = "Règles du projet (code NAF -> catégorie Givaudan, veille/decouverte.json)"
POIDS_FORCE = {"très fort": 4, "fort": 3, "moyen": 2, "risque": 1, "faible": 0}
FORTS = ("très fort", "fort", "moyen")

# RGPD : une entreprise individuelle porte le nom d'une personne (« FREDERIC MOINIER »). On l'écarte.
# La base ne garde pas la forme juridique : on repère les prénoms courants en tête du nom.
PRENOMS = set("""jean pierre michel philippe alain patrick nicolas christophe christian daniel bernard eric
frederic laurent stephane david olivier thierry julien pascal sebastien francois jacques serge dominique
vincent didier gilles bruno denis yves marc franck fabrice guillaume antoine thomas alexandre romain
maxime anthony jerome cedric herve claude gerard rene andre louis paul henri joseph luc mathieu kevin
marie nathalie isabelle sylvie catherine francoise martine christine valerie sandrine sophie celine
veronique patricia stephanie nicole anne monique brigitte laurence julie aurelie caroline emilie
virginie camille elodie chantal florence helene corinne pauline lea manon sarah laura catalina roshanak
yannick fabien arnaud ludovic gregory jeremy florian damien loic benoit hugues xavier lionel""".split())


def est_personne(nom: str) -> bool:
    mots = re.sub(r"\([^)]*\)", " ", nom or "").lower().replace("-", " ").split()
    return bool(mots) and mots[0] in PRENOMS and 2 <= len(mots) <= 4
TYPES_TIMING = ("lancement", "investissement", "expansion", "innovation", "direction", "rachat", "cession")
TYPES_DYNAMIQUE = ("rachat", "cession", "expansion", "investissement", "lancement")

SCHEMA = """
CREATE TABLE prospects (
    siren               TEXT PRIMARY KEY,   -- numéro d'identification de l'entreprise (9 chiffres)
    nom                 TEXT NOT NULL,      -- nom officiel (registre)
    nom_usage           TEXT,               -- nom court et lisible (règle : nom_usage() dans ce fichier)
    taille              TEXT NOT NULL,      -- TPE | PME | GE | TGE (CA >= 1 Md€, règle du projet)
    rang_dans_taille    INTEGER,            -- 1 = le plus intéressant de sa taille
    tranche_effectif    TEXT,
    categorie_insee     TEXT,               -- PME | ETI | GE (l'INSEE range les TPE dans PME)
    adresse             TEXT,               -- adresse du siège (entreprise, pas une personne)
    ville               TEXT,
    departement         TEXT,
    region              TEXT,
    pays                TEXT,
    code_naf            TEXT,               -- activité principale (nomenclature INSEE)
    secteur             TEXT,
    segment             TEXT,               -- segment Givaudan (Taste & Wellbeing = arômes)
    categorie_givaudan  TEXT,               -- Savoury | Beverages | Dairy | Sweet Goods
    ca_eur              REAL,               -- dernier chiffre d'affaires publié
    annee_ca            INTEGER,
    croissance_ca_pct   REAL,               -- croissance annuelle moyenne sur les années publiées
    resultat_net_eur    REAL,
    nb_etablissements   INTEGER,
    activite_concurrent TEXT,               -- « Activité avec concurrent X détectée » (demande Product)
    site_web            TEXT,               -- site officiel (Wikidata), vide si inconnu
    portee              TEXT,               -- Locale | Régionale | Internationale (estimation)
    portee_justification TEXT,
    marque_off          TEXT,               -- marque retrouvée dans Open Food Facts
    nb_produits         INTEGER,            -- produits trouvés dans Open Food Facts
    labels              TEXT,               -- ex. « Bio (12), AOP (3) »
    nutriscore          TEXT,               -- répartition, ex. « A:2 B:5 D:1 »
    part_premium_pct    REAL,               -- % de produits Bio / AOP / IGP / Label Rouge / équitable
    part_vegan_pct      REAL,
    pays_de_vente       TEXT,
    nb_actualites       INTEGER,
    source_identite     TEXT,
    date_collecte       TEXT
);
CREATE TABLE actualites (
    id         INTEGER PRIMARY KEY,
    siren      TEXT NOT NULL REFERENCES prospects(siren),
    rang       INTEGER NOT NULL,            -- 1 à 3
    date       TEXT,
    titre      TEXT,
    formalite  INTEGER,                     -- 1 = formalité administrative du BODACC (« Modifications diverses »)
    type       TEXT,                        -- rachat, investissement, changement de direction…
    force      TEXT,                        -- fort | moyen | faible | risque
    canal      TEXT,                        -- presse | annonces (BODACC)
    source     TEXT,                        -- média ou registre
    fiabilite  TEXT,
    url        TEXT
);
CREATE TABLE criteres (
    siren               TEXT NOT NULL REFERENCES prospects(siren),
    critere             TEXT NOT NULL,      -- un des 5 critères Givaudan
    elements            TEXT,               -- ce que disent les données (phrase lisible)
    donnees_utilisees   TEXT,
    source              TEXT,
    date_donnee         TEXT,
    niveau_information  TEXT,               -- complet | partiel | absent
    limite              TEXT,               -- ce qui manque pour bien juger ce critère
    PRIMARY KEY (siren, critere)
);
CREATE TABLE produits (
    siren       TEXT NOT NULL REFERENCES prospects(siren),
    code        TEXT,                       -- code-barres
    nom         TEXT,
    marques     TEXT,
    categorie   TEXT,
    nutriscore  TEXT,
    nova        INTEGER,                    -- degré de transformation (1 à 4)
    labels      TEXT,
    pays        TEXT,
    url         TEXT
);
CREATE TABLE finances (
    siren         TEXT NOT NULL REFERENCES prospects(siren),
    annee         INTEGER,
    ca_eur        REAL,
    source        TEXT
);
CREATE TABLE reglementation (
    categorie   TEXT,                       -- catégorie Givaudan, ou « Toutes »
    texte       TEXT,
    effet       TEXT
);
CREATE TABLE signaux (
    siren       TEXT NOT NULL REFERENCES prospects(siren),
    date        TEXT,
    titre       TEXT,
    type        TEXT,
    force       TEXT,
    canal       TEXT,
    source      TEXT,
    fiabilite   TEXT,
    url         TEXT,
    formalite   INTEGER,                    -- 1 = « Modifications diverses » au BODACC
    doublon     INTEGER,                    -- 1 = même date et même titre qu'un autre signal
    retenu      INTEGER                     -- 1 = fait partie des 3 actualités du prospect
);
CREATE TABLE nettoyage (
    siren       TEXT,
    entreprise  TEXT,
    regle       TEXT,                       -- correction appliquée
    avant       TEXT,
    apres       TEXT
);
CREATE TABLE sources (
    nom          TEXT PRIMARY KEY,
    apporte      TEXT,
    type         TEXT,
    fiabilite    TEXT,
    adresse      TEXT
);
"""

SOURCES = [
    ("SIRENE (INSEE)", "Identité, SIREN, adresse, code NAF, effectif, taille, établissements, chiffre d'affaires publié",
     "Officielle", "Haute", "https://recherche-entreprises.api.gouv.fr"),
    ("BODACC (Bulletin officiel des annonces civiles et commerciales)",
     "Rachats, cessions, changements de dirigeant ou de statuts, procédures collectives, radiations",
     "Officielle", "Haute", "https://www.bodacc.fr"),
    ("Presse spécialisée agroalimentaire (flux RSS)", "Lancements, investissements, usines, rachats",
     "Presse", "Moyenne", "veille/flux_rss.json"),
    ("Open Food Facts", "Produits par marque : catégorie, labels (bio, AOP, vegan), Nutri-Score, NOVA, pays de vente",
     "Base collaborative libre (ODbL)", "Moyenne (saisie par des contributeurs)", "https://world.openfoodfacts.org"),
    ("Wikidata", "Site officiel des entreprises dont le SIREN est renseigné", "Base collaborative libre (CC0)",
     "Moyenne", "https://www.wikidata.org"),
    ("Textes réglementaires (UE, France)", "Contexte réglementaire par catégorie", "Officielle", "Haute",
     "https://eur-lex.europa.eu"),
]


# ---------------------------------------------------------------- Sélection

def alias(nom: str) -> list[str]:
    """Noms sous lesquels la presse peut citer l'entreprise : nom sans parenthèses, sigle, premier mot distinctif."""
    sigles = re.findall(r"\(([^)]*)\)", nom)
    sans = re.sub(r"\([^)]*\)", " ", nom).strip()
    # Le premier mot seul seulement pour un nom long (« EXEMPLE FRANCE BISCUITS… » -> « Exemple ») :
    # pour « SUCRE GLACE », « sucre » serait un mot courant et attraperait n'importe quel article
    court_ = nom_court(nom) if len(sans.split()) >= 3 else None
    return [x for x in [sans, *sigles, court_] if x and len(x) >= 3]


def nettoyer_signaux(ent: dict) -> None:
    """Un article de presse n'est gardé que si son titre cite l'entreprise (évite « Sucre Glace » -> article sur le sucre)."""
    noms = alias(ent["nom"])
    ent["_signaux"] = [x for x in ent["_signaux"] if x["canal"] != "presse" or mentionne(x["titre"], noms)]


def a_un_risque(ent: dict) -> bool:
    return any(x["force"] == "risque" or "procédure" in x["type"].lower() or "radiation" in x["type"].lower()
               for x in ent["_signaux"])


FORMES_JURIDIQUES = r"\b(SAS|SA|SARL|EURL|SASU|SNC)\b\.?"


PREFIXES_GENERIQUES = r"^(SOCIETE ANONYME (DES |DE |DU )?|SOCIETE (DES |DE |DU )?|STE )"


def nom_usage(nom: str) -> str:
    """Nom court et lisible. Le nom officiel reste dans la colonne « nom » : rien n'est perdu.
    Règles, dans l'ordre :
      1. on retire la forme juridique (SAS, SARL…) ;
      2. on prend le texte entre parenthèses s'il est plus parlant : nom officiel répété, trop long
         (plus de 45 caractères) ou trop court (3 lettres) ; les sigles à points (« F.B.S.A ») sont ignorés,
         et on coupe au tiret (« LA VACHE QUI RIT - FBSA » -> « LA VACHE QUI RIT ») ;
      3. on retire les débuts génériques (« SOCIETE ANONYME DES », « STE »…) ;
      4. majuscule à chaque mot, sauf pour un sigle court (5 lettres au plus)."""
    sigles = [re.sub(FORMES_JURIDIQUES, "", s).split(" - ")[0].strip()
              for s in re.findall(r"\(([^)]*)\)", nom) if "." not in s]
    base = re.sub(FORMES_JURIDIQUES, "", re.sub(r"\s*\([^)]*\)", "", nom)).strip()
    sigle = sigles[-1] if sigles else ""
    if len(sigle) >= 4 and (sigle.upper() == base.upper() or len(base) > 45 or len(base) <= 3):
        base = sigle
    base = re.sub(PREFIXES_GENERIQUES, "", base).strip() or base
    return base if len(base) <= 5 else base.title()


def sans_doublons(signaux: list[dict], journal: list, siren: str, nom: str) -> list[dict]:
    """Garde une seule actualité par (date, titre) : le BODACC publie parfois la même annonce plusieurs fois.
    Chaque doublon retiré est noté dans le journal de nettoyage, avec son lien, pour pouvoir le vérifier."""
    vus, out = {}, []
    for x in signaux:
        cle = (x["date"], normaliser(x["titre"]))
        if cle in vus:
            journal.append({"siren": siren, "entreprise": nom, "regle": "Actualité en double retirée",
                            "avant": f"{x['date']} · {x['titre']} · {x['url']}",
                            "apres": f"gardée : {vus[cle]}"})
            continue
        vus[cle] = x["url"]
        out.append(x)
    return out


def poids_actu(x: dict) -> tuple:
    return (POIDS_FORCE.get(x["force"], 0) + (2 if x["canal"] == "presse" else 0), x["date"])


def interet(ent: dict) -> tuple:
    sig = ent["_signaux"]
    utiles = sum(1 for x in sig if x["canal"] == "presse" or x["force"] in FORTS)
    return (min(len(sig), 3), utiles, len(sig), ent.get("ca") is not None)


def selectionner(ents: list[dict], nombre: int) -> dict[str, list[dict]]:
    for e in ents:
        nettoyer_signaux(e)
    candidats = [e for e in ents if e.get("siren") and not a_un_risque(e)
                  and not (e["_taille"] == "TPE" and est_personne(e["nom"]))]  # les entreprises individuelles sont des TPE
    return {t: sorted([e for e in candidats if groupe(e) == t], key=interet, reverse=True)[:nombre]
            for t in TAILLES}


def groupe(e: dict) -> str:
    """TPE | PME | GE | TGE (règle du projet : GE avec un CA d'au moins 1 Md€)."""
    if e["_taille"] == "GE" and (e.get("ca") or 0) >= SEUIL_TGE:
        return "TGE"
    return e["_taille"]


# ---------------------------------------------------------------- Mise en forme

def euros(v) -> str:
    if v is None:
        return "non publié"
    return (f"{v / 1e6:,.1f} M€" if abs(v) >= 1e6 else f"{v:,.0f} €").replace(",", " ").replace(".", ",")


def contient(x: dict, mots: tuple) -> bool:
    return any(m in x["type"].lower() for m in mots)


def resume_labels(off: dict) -> str:
    return ", ".join(f"{k} ({v})" for k, v in sorted(off.get("labels", {}).items(), key=lambda x: -x[1]))


def criteres(ent: dict, actus: list[dict], concurrent: str, comp: dict | None = None) -> list[dict]:
    comp = comp or {}
    off = comp.get("off") or {}
    n_prod = off.get("nb_produits") or 0
    collecte = (ent.get("enrichi_le") or ent.get("maj_le") or "")[:10]
    annee = f" ({ent['annee_ca']})" if ent.get("annee_ca") else ""
    ca = ent.get("ca")
    sig = ent["_signaux"]
    out = []

    # 1. Potentiel commercial
    out.append({
        "critere": "Potentiel commercial",
        "elements": f"CA {euros(ca)}{annee} · {ent.get('tranche') or 'effectif inconnu'} · "
                    f"taille {ent['_taille']}" + (f" · {ent['nb_etablissements']} établissement(s)"
                                                    if ent.get("nb_etablissements") else ""),
        "donnees_utilisees": "Chiffre d'affaires, effectif, taille INSEE, établissements",
        "source": SRC_COMPTES if ca is not None else SRC_REGISTRE,
        "date_donnee": str(ent.get("annee_ca") or collecte),
        "niveau_information": "complet" if ca is not None else "partiel",
        "limite": "" if ca is not None else "CA non publié : potentiel estimé par l'effectif seulement",
    })

    # 2. Budget et acceptabilité du prix
    rn = ent.get("resultat_net")
    out.append({
        "critere": "Budget et acceptabilité du prix",
        "elements": f"CA {euros(ca)}{annee} · résultat net {euros(rn)} · "
                    "aucune procédure collective ni radiation au BODACC sur 12 mois"
                    + (f" · {round(off['part_premium'] * 100)} % de produits premium (Bio, AOP, Label Rouge…)"
                       if n_prod and off.get("part_premium") is not None else ""),
        "donnees_utilisees": "Chiffre d'affaires, résultat net, annonces BODACC",
        "source": f"{SRC_COMPTES} ; BODACC",
        "date_donnee": collecte,
        "niveau_information": ("complet" if (ca is not None and rn is not None)
                               else "partiel" if (ca is not None or rn is not None) else "absent"),
        "limite": ("Positionnement prix estimé par les labels, pas par les prix réels" if n_prod
                   else "Positionnement prix non collecté (marque absente d'Open Food Facts)")
                  + ("" if rn is not None else " ; résultat net non publié"),
    })

    # 3. Timing (intervenir avant le brief)
    timing = [x for x in sig if contient(x, TYPES_TIMING)]
    forts = [x for x in timing if x["canal"] == "presse" or x["force"] in FORTS]
    choix = sorted(timing, key=lambda x: x["date"], reverse=True)[:3]
    out.append({
        "critere": "Timing (avant le brief)",
        "elements": " | ".join(f"{x['type']} : {x['titre']} ({x['date']})" for x in choix)
                    or "Aucun événement récent détecté (lancement, investissement, changement de direction)",
        "donnees_utilisees": "Actualités datées des 12 derniers mois",
        "source": ", ".join(sorted({x["source"] for x in choix})) or "BODACC ; presse spécialisée",
        "date_donnee": choix[0]["date"] if choix else collecte,
        "niveau_information": "complet" if forts else ("partiel" if timing else "absent"),
        "limite": "Aucune information publique sur un brief ou un appel d'offres en cours ; date de lancement non annoncée",
    })

    # 4. Faisabilité technique et réglementaire
    regles = [t for t, _ in compl.REGLEMENTATION.get(ent.get("categorie") or "", [])] + \
             [t for t, _ in compl.REGLEMENTATION["Toutes"]]
    morceaux = [f"{ent.get('secteur') or 'secteur inconnu'} (NAF {ent.get('naf') or '?'}) "
                f"-> catégorie Givaudan {ent.get('categorie') or '?'}"]
    if n_prod:
        cats = sorted({x["categorie"] for x in off.get("produits", []) if x["categorie"]})[:5]
        morceaux.append(f"{n_prod} produit(s) de la marque « {off['marque']} » : {', '.join(cats)}")
        if off.get("labels"):
            morceaux.append(f"labels : {resume_labels(off)}")
        if off.get("nutriscore"):
            morceaux.append("Nutri-Score : " + " ".join(f"{k}:{v}" for k, v in off["nutriscore"].items()))
    morceaux.append("réglementation du secteur : " + " ; ".join(regles))
    out.append({
        "critere": "Faisabilité technique et réglementaire",
        "elements": " | ".join(morceaux),
        "donnees_utilisees": "Code NAF, produits, labels, Nutri-Score, textes réglementaires du secteur",
        "source": f"{SRC_REGISTRE} ; {SRC_REGLES}" + (" ; Open Food Facts" if n_prod else "")
                  + " ; textes réglementaires UE et France",
        "date_donnee": collecte,
        "niveau_information": "partiel" if not n_prod else "complet",
        "limite": ("Besoin précis du client (goût, texture, cahier des charges) et R&D interne non publics"
                   + ("" if n_prod else " ; marque absente d'Open Food Facts : produits inconnus")),
    })

    # 5. Dynamique du marché et urgence
    dyn = [x for x in sig if contient(x, TYPES_DYNAMIQUE)]
    morceaux = []
    if ent.get("croissance_ca") is not None:
        morceaux.append(f"croissance du CA {ent['croissance_ca']:+.1f} %/an")
    morceaux += [f"{x['type']} : {x['titre']} ({x['date']})" for x in sorted(dyn, key=lambda x: x["date"], reverse=True)[:2]]
    if concurrent:
        morceaux.append(concurrent)
    etrangers = [x for x in off.get("pays", []) if x != "France"]
    if etrangers:
        morceaux.append(f"produits vendus aussi hors de France : {', '.join(etrangers[:5])}")
    out.append({
        "critere": "Dynamique du marché et urgence",
        "elements": " | ".join(morceaux) or "Aucun signe de croissance ou de mouvement détecté",
        "donnees_utilisees": "Historique du CA, rachats, investissements, activité avec un concurrent",
        "source": f"{SRC_COMPTES} ; BODACC ; presse spécialisée",
        "date_donnee": collecte,
        "niveau_information": "complet" if (ent.get("croissance_ca") is not None and dyn) else ("partiel" if morceaux else "absent"),
        "limite": "" if ent.get("croissance_ca") is not None else "Croissance du CA non calculable (une seule année publiée ou aucune)",
    })
    return out


# ---------------------------------------------------------------- Écriture

def construire(selection: dict[str, list[dict]]) -> dict[str, pd.DataFrame]:
    liste_conc = concurrents()
    prospects, actualites, crit, produits, finances, journal, tous = [], [], [], [], [], [], []
    for t, groupe in selection.items():
        for rang, e in enumerate(groupe, 1):
            classees = sorted(e["_signaux"], key=poids_actu, reverse=True)
            actus = sans_doublons(classees[:3] + classees[3:], journal, e["siren"], e["nom"])[:3]
            concurrent = " | ".join(dict.fromkeys(
                f"Activité avec concurrent {n} détectée : {x['titre']} ({x['source']}, {x['date']})"
                for x in e["_signaux"] for n in concurrents_cites(x["titre"], e["nom"], liste_conc)))
            if nom_usage(e["nom"]) != e["nom"]:
                journal.append({"siren": e["siren"], "entreprise": e["nom"], "regle": "Nom d'usage ajouté",
                                "avant": e["nom"], "apres": nom_usage(e["nom"])})
            comp = compl.lire(e["siren"])
            off = comp.get("off") or {}
            portee, justif = compl.portee(off, e.get("nb_etablissements"))
            prospects.append({
                "siren": e["siren"], "nom": e["nom"], "nom_usage": nom_usage(e["nom"]),
                "taille": t, "rang_dans_taille": rang,
                "tranche_effectif": e.get("tranche"), "categorie_insee": e.get("categorie_entreprise"),
                "adresse": e.get("adresse"),
                "ville": e.get("ville"), "departement": e.get("departement"), "region": e.get("region"),
                "pays": "France", "code_naf": e.get("naf"), "secteur": e.get("secteur"), "segment": e.get("segment"),
                "categorie_givaudan": e.get("categorie"), "ca_eur": e.get("ca"), "annee_ca": e.get("annee_ca"),
                "croissance_ca_pct": e.get("croissance_ca"), "resultat_net_eur": e.get("resultat_net"),
                "nb_etablissements": e.get("nb_etablissements"), "activite_concurrent": concurrent,
                "site_web": (comp.get("wikidata") or {}).get("site", ""),
                "portee": portee, "portee_justification": justif,
                "marque_off": off.get("marque") or "", "nb_produits": off.get("nb_produits") or 0,
                "labels": resume_labels(off),
                "nutriscore": " ".join(f"{k}:{v}" for k, v in (off.get("nutriscore") or {}).items()),
                "part_premium_pct": round(off["part_premium"] * 100) if off.get("part_premium") is not None else None,
                "part_vegan_pct": round(off["part_vegan"] * 100) if off.get("part_vegan") is not None else None,
                "pays_de_vente": ", ".join(off.get("pays", [])),
                "nb_actualites": len(actus), "source_identite": SRC_REGISTRE,
                "date_collecte": (e.get("enrichi_le") or e.get("maj_le") or "")[:10],
            })
            for r, x in enumerate(actus, 1):
                actualites.append({"siren": e["siren"], "rang": r, "date": x["date"], "titre": x["titre"],
                                   "type": x["type"], "force": x["force"], "canal": x["canal"],
                                   "source": x["source"], "fiabilite": x["fiabilite"], "url": x["url"],
                                   "formalite": int(x["titre"].startswith("Modifications diverses"))})
            crit += [{"siren": e["siren"], **c} for c in criteres(e, actus, concurrent, comp)]
            retenus, vus = {x["url"] for x in actus}, set()
            for x in sorted(e["_signaux"], key=lambda x: x["date"], reverse=True):
                cle = (x["date"], normaliser(x["titre"]))
                tous.append({"siren": e["siren"], "date": x["date"], "titre": x["titre"], "type": x["type"],
                             "force": x["force"], "canal": x["canal"], "source": x["source"],
                             "fiabilite": x["fiabilite"], "url": x["url"],
                             "formalite": int(x["titre"].startswith("Modifications diverses")),
                             "doublon": int(cle in vus), "retenu": int(x["url"] in retenus)})
                vus.add(cle)
            produits += [{"siren": e["siren"], **x} for x in off.get("produits", [])]
            try:
                histo = json.loads(e.get("finances") or "{}")
            except ValueError:
                histo = {}
            finances += [{"siren": e["siren"], "annee": int(a), "ca_eur": v, "source": SRC_COMPTES}
                         for a, v in sorted(histo.items()) if str(a).isdigit()]
    regl = [{"categorie": cat, "texte": t, "effet": eff}
            for cat, lignes in compl.REGLEMENTATION.items() for t, eff in lignes]
    return {"prospects": pd.DataFrame(prospects), "actualites": pd.DataFrame(actualites),
            "criteres": pd.DataFrame(crit), "produits": pd.DataFrame(produits),
            "finances": pd.DataFrame(finances), "reglementation": pd.DataFrame(regl),
            "signaux": pd.DataFrame(tous),
            "nettoyage": pd.DataFrame(journal, columns=["siren", "entreprise", "regle", "avant", "apres"]),
            "sources": pd.DataFrame(SOURCES, columns=["nom", "apporte", "type", "fiabilite", "adresse"])}


def ecrire(tables: dict[str, pd.DataFrame]) -> None:
    BASE_15.parent.mkdir(parents=True, exist_ok=True)
    if BASE_15.exists():
        BASE_15.unlink()  # la base des 15 est régénérée à chaque fois ; la base de la veille n'est pas touchée
    with sqlite3.connect(BASE_15) as conn:
        conn.executescript(SCHEMA)
        for nom, df in tables.items():
            if not df.empty:
                df.replace("", None).to_sql(nom, conn, if_exists="append", index=False)  # vide -> NULL
    DOSSIER_CSV.mkdir(parents=True, exist_ok=True)
    for nom, df in tables.items():
        df.to_csv(DOSSIER_CSV / f"{nom}.csv", index=False, encoding="utf-8-sig")  # accents lisibles dans Excel
    (DOSSIER_CSV / "schema.sql").write_text(SCHEMA.strip() + "\n", encoding="utf-8")


# ---------------------------------------------------------------- Excel

FICHIER_EXCEL = ROOT_DIR / "data" / "exports" / "prospects_15.xlsx"
ONGLETS = [  # (table, nom de l'onglet, explication)
    ("prospects", "Prospects", "Une ligne par entreprise : identité, adresse du siège, taille, finances, produits, portée"),
    ("actualites", "Actualités", "Les 3 actualités retenues par prospect, avec date, source et lien"),
    ("signaux", "Signaux", "TOUS les signaux trouvés pour chaque prospect (les 3 retenus ont Retenu = 1)"),
    ("criteres", "Critères Givaudan", "Pour chaque prospect, ce que disent les données sur chacun des 5 critères, avec source, date et limite"),
    ("produits", "Produits", "Produits de la marque trouvés dans Open Food Facts (lien vers chaque fiche produit)"),
    ("finances", "Finances", "Chiffre d'affaires publié par année"),
    ("reglementation", "Réglementation", "Contexte réglementaire par catégorie Givaudan"),
    ("limites", "Limites", "Ce qui manque ou n'est pas fiable, mesuré sur les prospects retenus"),
    ("nettoyage", "Nettoyage", "Journal de chaque correction faite par le code : règle, valeur avant, valeur après"),
    ("sources", "Sources", "D'où viennent les données"),
    ("dictionnaire", "Dictionnaire", "Signification de chaque colonne de chaque onglet, et d'où vient la valeur"),
]

# Dictionnaire des colonnes : (signification, d'où vient la valeur). Une entrée par nom de colonne ;
# une entrée « onglet.colonne » remplace l'entrée générale pour cet onglet.
DICTIONNAIRE = {
    "siren": ("Numéro officiel à 9 chiffres qui identifie l'entreprise en France", "SIRENE (INSEE)"),
    "nom": ("Nom officiel de l'entreprise, tel qu'il est inscrit au registre", "SIRENE (INSEE)"),
    "nom_usage": ("Nom court et lisible : sans forme juridique (SAS, SARL…), ou le sigle entre parenthèses s'il est plus parlant. Le nom officiel reste dans « Nom »", "Calculé par le code (règle nom_usage)"),
    "entreprise": ("Nom officiel de l'entreprise concernée par la ligne", "SIRENE (INSEE)"),
    "taille": ("Groupe de taille : TPE (moins de 10 salariés), PME (moins de 250), GE (grande entreprise), TGE (grande entreprise dont le CA atteint 1 Md€)", "Catégorie INSEE + effectif ; TGE = règle du projet"),
    "rang_dans_taille": ("Classement dans son groupe de taille : 1 = celui qui a le plus d'actualités (d'abord la presse et les signaux forts)", "Calculé par le code"),
    "tranche_effectif": ("Nombre de salariés, par tranche (l'INSEE ne publie pas le chiffre exact)", "SIRENE (INSEE)"),
    "categorie_insee": ("Catégorie officielle : PME, ETI ou GE. L'INSEE range les TPE dans PME", "SIRENE (INSEE)"),
    "adresse": ("Adresse du siège de l'entreprise (pas celle d'une personne)", "SIRENE (INSEE)"),
    "sources.adresse": ("Adresse web de la source", "—"),
    "ville": ("Commune du siège", "SIRENE (INSEE)"),
    "departement": ("Numéro du département du siège", "SIRENE (INSEE)"),
    "region": ("Région du siège", "SIRENE (INSEE)"),
    "pays": ("Pays du siège", "SIRENE (INSEE)"),
    "produits.pays": ("Pays où le produit est vendu", "Open Food Facts"),
    "code_naf": ("Code de l'activité principale (nomenclature d'activités française de l'INSEE)", "SIRENE (INSEE)"),
    "secteur": ("Libellé de l'activité principale", "SIRENE (INSEE)"),
    "segment": ("Segment Givaudan : Taste & Wellbeing = arômes alimentaires", "Règle du projet (code NAF)"),
    "categorie_givaudan": ("Catégorie Givaudan : Savoury (salé), Beverages (boissons), Dairy (produits laitiers), Sweet Goods (sucré)", "Règle du projet (code NAF -> catégorie)"),
    "ca_eur": ("Chiffre d'affaires : total des ventes de l'année, en euros (vide = non publié)", "Comptes annuels publiés"),
    "annee_ca": ("Année du chiffre d'affaires", "Comptes annuels publiés"),
    "croissance_ca_pct": ("Croissance annuelle moyenne du CA, en % (vide si une seule année publiée)", "Calculée sur les comptes publiés"),
    "resultat_net_eur": ("Résultat net : bénéfice (ou perte si négatif) de la dernière année publiée, en euros", "Comptes annuels publiés"),
    "nb_etablissements": ("Nombre d'établissements ouverts (usines, sites, boutiques…)", "SIRENE (INSEE)"),
    "activite_concurrent": ("« Activité avec concurrent X détectée » : un concurrent de Givaudan est cité dans une actualité de l'entreprise (demande de Product)", "Presse ; liste des concurrents du projet"),
    "site_web": ("Site officiel (vide = inconnu)", "Wikidata"),
    "portee": ("Portée estimée : Locale, Régionale ou Internationale", "Estimation : pays de vente (Open Food Facts) et nombre d'établissements"),
    "portee_justification": ("Pourquoi cette portée a été estimée", "Calculé par le code"),
    "marque_off": ("Marque retrouvée dans Open Food Facts", "Open Food Facts"),
    "nb_produits": ("Nombre de produits de la marque trouvés", "Open Food Facts"),
    "labels": ("Labels des produits et nombre de produits concernés (Bio, AOP, Label Rouge, Vegan…)", "Open Food Facts"),
    "nutriscore": ("Répartition des Nutri-Score des produits (A = meilleur, E = moins bon)", "Open Food Facts"),
    "produits.nutriscore": ("Nutri-Score du produit (A = meilleur, E = moins bon)", "Open Food Facts"),
    "part_premium_pct": ("% de produits Bio, AOP, IGP, Label Rouge ou commerce équitable : indice de positionnement haut de gamme", "Calculé sur Open Food Facts"),
    "part_vegan_pct": ("% de produits dont les ingrédients sont vegan", "Calculé sur Open Food Facts"),
    "pays_de_vente": ("Pays où les produits de la marque sont vendus", "Open Food Facts"),
    "nb_actualites": ("Nombre d'actualités retenues (3 au maximum)", "Calculé par le code"),
    "source_identite": ("Source des informations d'identité", "—"),
    "date_collecte": ("Date à laquelle les données ont été collectées", "Outil de veille"),
    "rang": ("Ordre de l'actualité : 1 = la plus marquante (presse et signaux forts d'abord, puis la plus récente)", "Calculé par le code"),
    "date": ("Date de l'événement ou de la publication", "BODACC ou presse"),
    "titre": ("Titre de l'annonce BODACC ou de l'article de presse", "BODACC ou presse"),
    "type": ("Type d'événement : rachat, investissement, lancement, changement de direction, risque…", "Classement par règles ou par l'IA (Qwen)"),
    "sources.type": ("Nature de la source", "—"),
    "force": ("Intérêt commercial du signal : très fort, fort, moyen, faible, ou risque (entreprise en difficulté)", "Classement par règles ou par l'IA (Qwen)"),
    "canal": ("D'où vient le signal : annonces (BODACC) ou presse", "Outil de veille"),
    "source": ("Nom de la source (média, BODACC, registre)", "—"),
    "fiabilite": ("Fiabilité de la source : Haute (officielle), Moyenne (presse)…", "Règle du projet"),
    "sources.fiabilite": ("Fiabilité de la source", "Règle du projet"),
    "url": ("Lien pour vérifier l'information à la source", "BODACC, presse ou Open Food Facts"),
    "formalite": ("1 = formalité administrative du BODACC (« Modifications diverses ») : signal faible ; 0 = vraie actualité", "Calculé par le code"),
    "doublon": ("1 = même date et même titre qu'un autre signal (le BODACC publie parfois plusieurs fois la même chose)", "Calculé par le code"),
    "retenu": ("1 = fait partie des 3 actualités du prospect (onglet Actualités)", "Calculé par le code"),
    "critere": ("Un des 5 critères des commerciaux Givaudan", "Réponses officielles de Givaudan"),
    "elements": ("Ce que disent les données sur ce critère (assemblé à partir des autres onglets, rien n'est ajouté)", "Calculé par le code"),
    "donnees_utilisees": ("Données utilisées pour ce critère", "—"),
    "date_donnee": ("Date de la donnée la plus récente utilisée", "—"),
    "niveau_information": ("complet = les données suffisent ; partiel = une partie manque ; absent = aucune donnée", "Calculé par le code"),
    "limite": ("Ce qui manque pour bien juger", "Calculé par le code"),
    "annee": ("Année des comptes", "Comptes annuels publiés"),
    "categorie": ("Catégorie Givaudan concernée (« Toutes » = toutes les catégories)", "—"),
    "produits.categorie": ("Catégorie du produit", "Open Food Facts"),
    "texte": ("Texte réglementaire", "Textes européens et français"),
    "effet": ("Ce que ce texte change pour l'entreprise ou pour Givaudan", "Résumé du projet, à faire relire"),
    "regle": ("Correction appliquée par le code", "Code de nettoyage"),
    "avant": ("Valeur avant la correction", "—"),
    "apres": ("Valeur après la correction", "—"),
    "apporte": ("Ce que la source apporte", "—"),
    "ampleur": ("Combien de prospects sont concernés", "Calculé par le code"),
    "critere_concerne": ("Critère Givaudan touché par cette limite", "—"),
    "explication": ("Pourquoi cette donnée manque", "—"),
    "code": ("Code-barres du produit", "Open Food Facts"),
    "marques": ("Marques indiquées sur le produit", "Open Food Facts"),
    "nova": ("Degré de transformation du produit, de 1 (brut) à 4 (ultra-transformé)", "Open Food Facts"),
}


def colonne_lisible(c: str) -> str:
    return str(c).replace("_", " ").capitalize()


def dictionnaire(t: dict[str, pd.DataFrame]) -> pd.DataFrame:
    lignes = []
    for table, onglet, _ in ONGLETS:
        if table not in t:
            continue
        colonnes = list(t[table].columns)
        if "siren" in colonnes and table != "prospects" and "entreprise" not in colonnes:
            colonnes.insert(1, "entreprise")
        for c in colonnes:
            sens, origine = DICTIONNAIRE.get(f"{table}.{c}") or DICTIONNAIRE.get(c) or ("(à compléter)", "")
            lignes.append({"onglet": onglet, "colonne": colonne_lisible(c), "signification": sens, "origine": origine})
    return pd.DataFrame(lignes)


def limites(t: dict[str, pd.DataFrame]) -> pd.DataFrame:
    p, c = t["prospects"], t["criteres"]
    n = len(p) or 1
    compte = lambda masque: f"{int(masque.sum())} sur {len(p)}"
    lignes = [
        ("Chiffre d'affaires non publié", compte(p["ca_eur"].isna()), "Potentiel ; Budget",
         "Fréquent pour les TPE (comptes confidentiels autorisés par la loi)"),
        ("Résultat net non publié", compte(p["resultat_net_eur"].isna()), "Budget", ""),
        ("Croissance du CA non calculable", compte(p["croissance_ca_pct"].isna()), "Dynamique",
         "L'API ne donne que la dernière année publiée"),
        ("Moins de 3 actualités", compte(p["nb_actualites"] < 3), "Timing", ""),
        ("Site web inconnu", compte(p["site_web"] == ""), "—", "Wikidata ne couvre surtout que les grandes entreprises"),
        ("Contacts nominatifs", "non collectés", "—", "Choix RGPD : seulement l'adresse du siège"),
        ("Historique avec Givaudan", "impossible", "—", "Donnée interne à Givaudan"),
        ("Fournisseur d'arômes actuel, brief en cours, budget arômes", "impossible", "Timing ; Budget",
         "Confidentiel : à demander en rendez-vous"),
        ("Portée", "estimation", "Potentiel", "Déduite des pays de vente (Open Food Facts) et du nombre d'établissements"),
    ]
    if compl.CACHE.exists():  # seulement si Open Food Facts a vraiment été interrogé (--completer)
        lignes.append(("Marque absente d'Open Food Facts", compte(p["nb_produits"] == 0), "Faisabilité ; Budget",
                       "Nom de marque différent du nom légal, ou produits vendus à des industriels"))
    if not c.empty:
        for crit, g in c.groupby("critere"):
            lignes.append((f"Critère « {crit} » : information absente", compte(g["niveau_information"] == "absent"), crit, ""))
    return pd.DataFrame(lignes, columns=["limite", "ampleur", "critere_concerne", "explication"])


def vers_excel(tables: dict[str, pd.DataFrame]) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    t = {**tables, "limites": limites(tables)}
    t["dictionnaire"] = dictionnaire(t)
    noms = dict(zip(t["prospects"]["siren"], t["prospects"]["nom"])) if not t["prospects"].empty else {}
    FICHIER_EXCEL.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(FICHIER_EXCEL, engine="openpyxl") as xl:
        lisez = pd.DataFrame([(o, e) for _, o, e in ONGLETS], columns=["Onglet", "Contenu"])
        lisez.loc[len(lisez)] = ["Généré le", date.today().isoformat()]
        lisez.loc[len(lisez)] = ["RGPD", "Aucune donnée personnelle : uniquement des informations sur les entreprises"]
        lisez.to_excel(xl, sheet_name="Lisez-moi", index=False)
        for table, onglet, _ in ONGLETS:
            df = t[table].copy()
            if "siren" in df.columns and table != "prospects" and "entreprise" not in df.columns:
                df.insert(1, "entreprise", df["siren"].map(noms))
            df.columns = [colonne_lisible(c) for c in df.columns]
            df.to_excel(xl, sheet_name=onglet, index=False)
        for ws in xl.book.worksheets:
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="1F4E5F")
                cell.alignment = Alignment(wrap_text=True, vertical="center")
            for i, col in enumerate(ws.columns, 1):
                largeur = max(len(str(c.value or "")) for c in list(col)[:60])
                ws.column_dimensions[get_column_letter(i)].width = min(max(10, largeur + 2), 60)
                for c in list(col)[1:]:
                    c.alignment = Alignment(wrap_text=True, vertical="top")
            ws.freeze_panes = "B2" if ws.title != "Lisez-moi" else "A2"
            if ws.max_row > 1:
                ws.auto_filter.ref = ws.dimensions
    print(f"Excel créé : {FICHIER_EXCEL}")


# ---------------------------------------------------------------- Affichage

def resume(tables: dict[str, pd.DataFrame], nombre: int, detail: bool) -> None:
    p, a, c = tables["prospects"], tables["actualites"], tables["criteres"]
    print(f"\nBase créée : {BASE_15}")
    print(f"CSV + schéma SQL : {DOSSIER_CSV}\n")
    for t, lib in TAILLES.items():
        g = p[p["taille"] == t] if not p.empty else p
        print(f"{lib} : {len(g)}/{nombre}")
        for _, l in g.iterrows():
            print(f"  {l['rang_dans_taille']}. {l['nom']:<45} CA {euros(l['ca_eur'] if pd.notna(l['ca_eur']) else None):<12} "
                  f"{int(l['nb_actualites'])} actualité(s)")
    if not c.empty:
        print("\nNiveau d'information par critère (sur les prospects retenus) :")
        tab = c.pivot_table(index="critere", columns="niveau_information", values="siren", aggfunc="count", fill_value=0)
        print(tab.to_string())
    manque = [t for t in TAILLES if (p["taille"] == t).sum() < nombre] if not p.empty else list(TAILLES)
    if manque:
        print(f"\nAttention : pas assez d'entreprises pour {', '.join(manque)}.")
    peu = p[p["nb_actualites"] < 3]["nom"].tolist() if not p.empty else []
    if peu:
        print(f"Moins de 3 actualités trouvées pour : {', '.join(peu)}")
    if detail:
        for _, l in p.iterrows():
            print("\n" + "=" * 90 + f"\n{l['nom']} · {l['taille']} · SIREN {l['siren']} · {l['ville']} ({l['region']})")
            print(f"  {l['secteur']} (NAF {l['code_naf']}) · catégorie Givaudan {l['categorie_givaudan']}")
            print("  Actualités :")
            for _, x in a[a["siren"] == l["siren"]].iterrows():
                print(f"    {x['rang']}. [{x['date']}] {x['titre']}\n       {x['type']} · {x['force']} · "
                      f"source : {x['source']} ({x['fiabilite']}) · {x['url']}")
            print("  Critères Givaudan :")
            for _, x in c[c["siren"] == l["siren"]].iterrows():
                print(f"    - {x['critere']} [{x['niveau_information']}] : {x['elements']}")
                print(f"        source : {x['source']} · date : {x['date_donnee']}"
                      + (f"\n        limite : {x['limite']}" if x["limite"] else ""))


def main():
    ap = argparse.ArgumentParser(prog="python -m veille.prospects15",
                                 description="5 TPE, 5 PME, 5 grandes entreprises -> base de données")
    ap.add_argument("--nombre", type=int, default=5, help="nombre d'entreprises par taille (défaut : 5)")
    ap.add_argument("--detail", action="store_true", help="afficher chaque fiche dans le terminal")
    ap.add_argument("--completer", action="store_true",
                    help="chercher d'abord les compléments publics (Open Food Facts, Wikidata) : ~2 min")
    ap.add_argument("--excel", action="store_true", help="créer aussi data/exports/prospects_15.xlsx (tous les détails)")
    args = ap.parse_args()

    conn = ouvrir()  # base de la veille en lecture seule
    ents = entreprises(conn, nom=None, avec_signaux=False, segment="aromes")
    selection = selectionner(ents, args.nombre)
    if args.completer:
        compl.completer([e for g in selection.values() for e in g])
    tables = construire(selection)
    ecrire(tables)
    resume(tables, args.nombre, args.detail)
    if args.excel:
        vers_excel(tables)


if __name__ == "__main__":
    main()
