"""Données d'entreprise à jour depuis les API publiques et commerciales.

Sources, dans l'ordre :
  1. API Recherche d'entreprises (data.gouv)  gratuite, sans clé
  2. Pappers                                   clé PAPPERS_API_KEY (100 crédits offerts, 1 fiche = 1 crédit)
  3. INPI, Registre national des entreprises   INPI_USER et INPI_PASSWORD (compte data.inpi.fr)
  4. Société.com                               clé SOCIETE_API_KEY (500 crédits offerts)

API Entreprise n'est pas utilisée : elle est réservée aux administrations.

Les clés se mettent dans le fichier .env à la racine d'Equipe-01, jamais dans le code.
Une source sans clé est simplement ignorée.

Règles :
  - aucun nom de dirigeant ni de personne n'est conservé (RGPD) ;
  - chaque valeur garde sa source, son lien et la date de récupération ;
  - les réponses sont gardées en cache (data/processed/api_cache.db) pour ne pas
    dépenser deux fois les crédits ; --rafraichir force un nouvel appel.

Exemples :
    python -m veille.api_entreprises --chercher "<nom de la société>"
    python -m veille.api_entreprises --siren <SIREN> <SIREN>
    python -m veille.api_entreprises --classeur data/exports/prospects_givaudan_15_4.xlsx
Sorties :
    data/exports/api_entreprises.csv   une ligne par entreprise (identité + derniers chiffres)
    data/exports/api_finances.csv      une ligne par entreprise, année et source
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
import time
from datetime import date, datetime
from pathlib import Path

import requests

RACINE = Path(__file__).resolve().parent.parent
CACHE = RACINE / "data" / "processed" / "api_cache.db"
SORTIE = RACINE / "data" / "exports"
AUJOURDHUI = date.today().isoformat()

RECHERCHE_URL = "https://recherche-entreprises.api.gouv.fr/search"
PAPPERS_URL = "https://api.pappers.fr/v2"
INPI_URL = "https://registre-national-entreprises.inpi.fr/api"
SOCIETE_URL = "https://api.societe.com/api/v1"

session = requests.Session()
session.headers.update({"User-Agent": "ProspectAI-Equipe01/1.0 (projet etudiant HETIC)"})


# --- configuration ---------------------------------------------------------

def lire_env() -> None:
    """Charge le fichier .env sans dépendance externe (les variables déjà définies gardent la priorité)."""
    chemin = RACINE / ".env"
    if not chemin.exists():
        return
    for ligne in chemin.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        cle, valeur = ligne.split("=", 1)
        os.environ.setdefault(cle.strip(), valeur.strip().strip('"').strip("'"))


def cle(nom: str) -> str | None:
    valeur = os.environ.get(nom, "").strip()
    return valeur or None


# --- cache -----------------------------------------------------------------

def cache_db() -> sqlite3.Connection:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(CACHE)
    db.execute("CREATE TABLE IF NOT EXISTS reponses (source TEXT, requete TEXT, date TEXT, json TEXT,"
               " PRIMARY KEY (source, requete))")
    return db


def en_cache(db, source: str, requete: str, appel, rafraichir: bool):
    if not rafraichir:
        ligne = db.execute("SELECT json FROM reponses WHERE source=? AND requete=?", (source, requete)).fetchone()
        if ligne:
            return json.loads(ligne[0])
    donnees = appel()
    if donnees is not None:
        db.execute("INSERT OR REPLACE INTO reponses VALUES (?,?,?,?)",
                   (source, requete, AUJOURDHUI, json.dumps(donnees, ensure_ascii=False)))
        db.commit()
    return donnees


def get_json(url: str, **kwargs):
    kwargs.setdefault("timeout", 30)
    for essai in range(3):
        r = session.get(url, **kwargs)
        if r.status_code == 429:  # trop de demandes : on attend puis on réessaie
            time.sleep(2 * (essai + 1))
            continue
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"Trop de demandes refusées (429) : {url}")


def siren_valide(siren: str) -> bool:
    """Clé de Luhn du SIREN (même contrôle que dans l'outil de veille)."""
    if not re.fullmatch(r"\d{9}", siren or ""):
        return False
    total = 0
    for i, c in enumerate(reversed(siren)):
        n = int(c) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


# --- 1. API Recherche d'entreprises -----------------------------------------

def recherche(db, q: str, rafraichir=False, par_page=10):
    def appel():
        time.sleep(0.2)  # limite de débit de l'API publique
        return get_json(RECHERCHE_URL, params={"q": q, "per_page": par_page})
    return en_cache(db, "recherche", f"{q}|{par_page}", appel, rafraichir) or {}


def depuis_recherche(db, siren: str, rafraichir=False) -> dict:
    res = recherche(db, siren, rafraichir, par_page=1).get("results") or []
    res = [r for r in res if r.get("siren") == siren]
    if not res:
        return {}
    e = res[0]
    siege = e.get("siege") or {}
    finances = []
    for annee, f in sorted((e.get("finances") or {}).items()):
        finances.append({"annee": int(annee), "ca": f.get("ca"), "resultat_net": f.get("resultat_net"),
                         "cloture": None})
    return {
        "source": "API Recherche d'entreprises (data.gouv)",
        "lien": f"https://annuaire-entreprises.data.gouv.fr/entreprise/{siren}",
        "raison_sociale": e.get("nom_raison_sociale") or e.get("nom_complet"),
        "nom_complet": e.get("nom_complet"),
        "sigle": e.get("sigle"),
        "enseignes": ", ".join(siege.get("liste_enseignes") or []),
        "code_naf": e.get("activite_principale"),
        "categorie_insee": e.get("categorie_entreprise"),
        "annee_categorie": e.get("annee_categorie_entreprise"),
        "tranche_effectif": e.get("tranche_effectif_salarie"),
        "annee_effectif": e.get("annee_tranche_effectif_salarie"),
        "ville": siege.get("libelle_commune"),
        "date_creation": e.get("date_creation"),
        "etat": e.get("etat_administratif"),
        "finances": finances,
    }


# --- 2. Pappers --------------------------------------------------------------

def depuis_pappers(db, siren: str, rafraichir=False) -> dict:
    jeton = cle("PAPPERS_API_KEY")
    if not jeton:
        return {}

    def appel():
        return get_json(f"{PAPPERS_URL}/entreprise", params={"api_token": jeton, "siren": siren})
    e = en_cache(db, "pappers", siren, appel, rafraichir)
    if not e:
        return {}
    finances = []
    for f in e.get("finances") or []:
        finances.append({"annee": f.get("annee"), "ca": f.get("chiffre_affaires"),
                         "resultat_net": f.get("resultat"), "cloture": f.get("date_de_cloture_exercice"),
                         "effectif": f.get("effectif")})
    return {
        "source": "Pappers (comptes déposés au greffe)",
        "lien": f"https://www.pappers.fr/entreprise/{siren}",
        "raison_sociale": e.get("denomination") or e.get("nom_entreprise"),
        "code_naf": e.get("code_naf"),
        "libelle_naf": e.get("libelle_code_naf"),
        "categorie_insee": e.get("categorie_entreprise"),
        "tranche_effectif": e.get("tranche_effectif"),
        "effectif": e.get("effectif"),
        "capital": e.get("capital"),
        "site": ", ".join(e.get("sites_internet") or []),
        "finances": finances,
        # Les dirigeants et bénéficiaires renvoyés par Pappers ne sont volontairement pas repris.
    }


def recherche_pappers(db, q: str, rafraichir=False):
    jeton = cle("PAPPERS_API_KEY")
    if not jeton:
        return []

    def appel():
        return get_json(f"{PAPPERS_URL}/recherche", params={"api_token": jeton, "q": q, "par_page": 10})
    return (en_cache(db, "pappers_recherche", q, appel, rafraichir) or {}).get("resultats") or []


# --- 3. INPI (Registre national des entreprises) -----------------------------

_jeton_inpi: str | None = None


def jeton_inpi() -> str | None:
    global _jeton_inpi
    if _jeton_inpi:
        return _jeton_inpi
    user, mdp = cle("INPI_USER"), cle("INPI_PASSWORD")
    if not (user and mdp):
        return None
    r = session.post(f"{INPI_URL}/sso/login", json={"username": user, "password": mdp}, timeout=30)
    if r.status_code != 200:
        print(f"  INPI : connexion refusée ({r.status_code}). Vérifie INPI_USER et INPI_PASSWORD.")
        return None
    _jeton_inpi = r.json().get("token")
    return _jeton_inpi


def depuis_inpi(db, siren: str, rafraichir=False) -> dict:
    """Liste des comptes annuels déposés (année de clôture, confidentialité).

    Les montants détaillés des bilans saisis demandent un appel par bilan ; on se limite ici
    à savoir quels comptes existent et s'ils sont publics, ce qui explique les CA manquants.
    """
    jeton = jeton_inpi()
    if not jeton:
        return {}

    def appel():
        return get_json(f"{INPI_URL}/companies/{siren}/attachments",
                        headers={"Authorization": f"Bearer {jeton}"})
    a = en_cache(db, "inpi", siren, appel, rafraichir)
    if not a:
        return {}
    bilans = []
    for b in a.get("bilans") or []:
        bilans.append({"cloture": b.get("dateCloture"), "confidentiel": b.get("confidentiality"),
                       "type": b.get("typeBilan")})
    return {"source": "INPI, Registre national des entreprises",
            "lien": f"https://data.inpi.fr/entreprises/{siren}", "bilans": bilans}


# --- 4. Société.com -----------------------------------------------------------

def depuis_societe(db, siren: str, rafraichir=False) -> dict:
    """Informations légales. Le format exact est à vérifier dans la documentation de ton compte :
    en cas d'erreur, la source est ignorée sans bloquer les autres."""
    jeton = cle("SOCIETE_API_KEY")
    if not jeton:
        return {}

    def appel():
        return get_json(f"{SOCIETE_URL}/entreprise/{siren}/infoslegales",
                        headers={"X-Authorization": f"socapi {jeton}"})
    try:
        e = en_cache(db, "societe", siren, appel, rafraichir)
    except requests.HTTPError as err:
        print(f"  Société.com : {err}. Vérifie la clé et l'adresse de l'API dans ta documentation.")
        return {}
    if not e:
        return {}
    data = e.get("data") or e
    return {"source": "Société.com", "lien": f"https://www.societe.com/societe/x-{siren}.html",
            "raison_sociale": data.get("denoinsee") or data.get("deno"),
            "code_naf": data.get("nafinsee") or data.get("naf"),
            "brut": {k: v for k, v in data.items() if "dir" not in k.lower()}}


# --- assemblage ----------------------------------------------------------------

def derniers_chiffres(*sources: dict) -> dict:
    """Prend l'année la plus récente avec un CA, toutes sources confondues."""
    meilleur = None
    for s in sources:
        for f in s.get("finances") or []:
            if f.get("ca") in (None, "") or not f.get("annee"):
                continue
            if meilleur is None or int(f["annee"]) > int(meilleur["annee"]):
                meilleur = {**f, "source": s["source"], "lien": s["lien"]}
    return meilleur or {}


def fiche(db, siren: str, rafraichir=False) -> tuple[dict, list[dict]]:
    print(f"- {siren}")
    rech = depuis_recherche(db, siren, rafraichir)
    pap = depuis_pappers(db, siren, rafraichir)
    inpi = depuis_inpi(db, siren, rafraichir)
    soc = depuis_societe(db, siren, rafraichir)
    dernier = derniers_chiffres(pap, rech)

    def premier(champ):
        for s in (pap, rech, soc):
            if s.get(champ):
                return s[champ]
        return None

    ligne = {
        "siren": siren,
        "raison_sociale": premier("raison_sociale"),
        "sigle": rech.get("sigle"),
        "enseignes_registre": rech.get("enseignes"),
        "code_naf": premier("code_naf"),
        "libelle_naf": pap.get("libelle_naf"),
        "categorie_insee_groupe": premier("categorie_insee"),
        "annee_categorie": rech.get("annee_categorie"),
        "tranche_effectif": rech.get("tranche_effectif"),
        "annee_effectif": rech.get("annee_effectif"),
        "effectif_pappers": pap.get("effectif"),
        "ville": rech.get("ville"),
        "etat": rech.get("etat"),
        "site": pap.get("site"),
        "ca_dernier_eur": dernier.get("ca"),
        "resultat_dernier_eur": dernier.get("resultat_net"),
        "annee_dernier_ca": dernier.get("annee"),
        "cloture_dernier_ca": dernier.get("cloture"),
        "source_chiffres": dernier.get("source"),
        "lien_chiffres": dernier.get("lien"),
        "comptes_inpi": "; ".join(f"{b['cloture']}{' (confidentiel)' if b.get('confidentiel') else ''}"
                                  for b in inpi.get("bilans", [])),
        "sources_utilisees": ", ".join(s["source"] for s in (rech, pap, inpi, soc) if s),
        "date_recuperation": AUJOURDHUI,
    }
    finances = []
    for s in (pap, rech):
        for f in s.get("finances") or []:
            finances.append({"siren": siren, "annee": f.get("annee"), "cloture": f.get("cloture"),
                             "ca_eur": f.get("ca"), "resultat_net_eur": f.get("resultat_net"),
                             "source": s["source"], "lien": s["lien"], "date_recuperation": AUJOURDHUI})
    if not rech:
        print("  introuvable dans le registre public : vérifie le SIREN")
    elif dernier:
        print(f"  {ligne['raison_sociale']} : CA {float(dernier['ca']) / 1e6:.1f} M€ "
              f"({dernier['annee']}, {dernier['source']})")
    else:
        print(f"  {ligne['raison_sociale']} : aucun CA publié")
    return ligne, finances


def ecrire_csv(chemin: Path, lignes: list[dict]) -> None:
    if not lignes:
        return
    chemin.parent.mkdir(parents=True, exist_ok=True)
    colonnes = list(dict.fromkeys(k for l in lignes for k in l))
    with chemin.open("w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig : accents lisibles dans Excel
        w = csv.DictWriter(f, fieldnames=colonnes, delimiter=";")
        w.writeheader()
        w.writerows(lignes)
    print(f"Écrit : {chemin.relative_to(RACINE)} ({len(lignes)} lignes)")


def sirens_du_classeur(chemin: Path) -> list[str]:
    import pandas as pd
    df = pd.read_excel(chemin, sheet_name="Prospects", header=2, dtype={"SIREN": str})
    return [s.strip() for s in df["SIREN"].dropna() if siren_valide(str(s).strip())]


def chercher(db, q: str, rafraichir=False) -> None:
    """Affiche les sociétés qui portent ce nom, pour choisir la société principale d'un groupe."""
    print(f"Sociétés trouvées pour « {q} » (registre public), triées par effectif :")
    res = recherche(db, q, rafraichir).get("results") or []
    ordre = {t: i for i, t in enumerate(["NN", "00", "01", "02", "03", "11", "12", "21", "22", "31", "32",
                                          "41", "42", "51", "52", "53"])}
    res.sort(key=lambda e: ordre.get(e.get("tranche_effectif_salarie") or "NN", 0), reverse=True)
    for e in res:
        fin = e.get("finances") or {}
        annee = max(fin) if fin else None
        ca = fin[annee].get("ca") if annee else None
        ca_txt = f"{ca / 1e6:,.1f} M€ ({annee})".replace(",", " ") if ca else "CA non publié"
        print(f"  {e.get('siren')}  {e.get('nom_complet')[:55]:55}  NAF {e.get('activite_principale')}  "
              f"{e.get('categorie_entreprise') or '?':4} effectif {e.get('tranche_effectif_salarie') or '?'}  "
              f"{ca_txt}  {e.get('etat_administratif')}")
    for e in recherche_pappers(db, q, rafraichir):
        print(f"  [Pappers] {e.get('siren')}  {e.get('nom_entreprise')}  {e.get('code_naf')}  "
              f"siège {e.get('siege', {}).get('ville')}")


def main() -> None:
    lire_env()
    p = argparse.ArgumentParser(description="Données d'entreprise à jour depuis les API (sources tracées).")
    p.add_argument("--siren", nargs="*", default=[], help="un ou plusieurs SIREN")
    p.add_argument("--classeur", type=Path, help="prendre les SIREN de la feuille Prospects d'un classeur")
    p.add_argument("--chercher", help="lister les sociétés d'un nom (pour trouver la société principale)")
    p.add_argument("--rafraichir", action="store_true", help="ignorer le cache et rappeler les API")
    a = p.parse_args()

    db = cache_db()
    actives = ["Recherche d'entreprises"] + [n for n, k in (("Pappers", "PAPPERS_API_KEY"),
                                                             ("INPI", "INPI_USER"),
                                                             ("Société.com", "SOCIETE_API_KEY")) if cle(k)]
    print("Sources actives :", ", ".join(actives))

    if a.chercher:
        chercher(db, a.chercher, a.rafraichir)
        return

    sirens = list(a.siren)
    if a.classeur:
        sirens += sirens_du_classeur(a.classeur)
    sirens = list(dict.fromkeys(s for s in sirens if siren_valide(s) or print(f"SIREN invalide ignoré : {s}")))
    if not sirens:
        p.error("donne --siren, --classeur ou --chercher")

    lignes, finances = [], []
    for s in sirens:
        try:
            l, f = fiche(db, s, a.rafraichir)
        except requests.RequestException as err:
            print(f"  erreur réseau : {err}")
            continue
        lignes.append(l)
        finances += f
    ecrire_csv(SORTIE / "api_entreprises.csv", lignes)
    ecrire_csv(SORTIE / "api_finances.csv", finances)


if __name__ == "__main__":
    sys.exit(main())
