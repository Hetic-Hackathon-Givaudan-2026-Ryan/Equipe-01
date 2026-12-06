"""Compléments publics pour les prospects : produits, labels, Nutri-Score, site web, portée, réglementation.

Sources (toutes publiques et gratuites) :
  - Open Food Facts : base collaborative et libre (licence ODbL) des produits alimentaires.
    On cherche les produits par MARQUE (nom de l'entreprise) : nom, catégorie, labels (bio, AOP,
    Label Rouge, vegan), Nutri-Score, NOVA, pays de vente. Limite d'usage : 10 recherches par minute.
  - Wikidata : base libre liée à Wikipédia. On y lit le site officiel des entreprises qui ont
    un SIREN renseigné (surtout les grandes).
  - Réglementation : tableau fixe par catégorie Givaudan (contexte du secteur, pas une donnée
    propre à l'entreprise).

Les résultats sont gardés dans data/processed/complements.db (non versionnée) pour ne pas
réinterroger les services à chaque fois. La base de la veille n'est pas modifiée.

Utilisation :
    python -m veille.completer                # les 15 prospects de veille.prospects15
    python -m veille.completer --tous         # toutes les entreprises (long : ~6 s par entreprise)
    python -m veille.completer --force        # refaire même ce qui est déjà en cache
"""

import argparse
import json
import re
import sqlite3
from datetime import date

import requests

from veille import web
from veille.config import ROOT_DIR
from veille.sources import normaliser

CACHE = ROOT_DIR / "data" / "processed" / "complements.db"
OFF_URL = "https://world.openfoodfacts.org/api/v2/search"
OFF_CHAMPS = ("code,product_name,brands,categories_tags,labels_tags,nutriscore_grade,nova_group,"
              "countries_tags,ingredients_analysis_tags")
WIKIDATA_URL = "https://query.wikidata.org/sparql"
web.PAUSE_PAR_HOTE["world.openfoodfacts.org"] = 6.5  # 10 recherches par minute au maximum

LABELS = {"en:organic": "Bio", "fr:ab-agriculture-biologique": "Bio", "en:eu-organic": "Bio",
          "en:pdo": "AOP", "fr:aop": "AOP", "en:pgi": "IGP", "fr:label-rouge": "Label Rouge",
          "en:fair-trade": "Commerce équitable", "en:no-added-sugar": "Sans sucres ajoutés",
          "en:gluten-free": "Sans gluten", "en:vegan": "Vegan", "en:vegetarian": "Végétarien",
          "en:no-preservatives": "Sans conservateurs", "en:no-artificial-flavors": "Sans arômes artificiels"}
PREMIUM = {"Bio", "AOP", "IGP", "Label Rouge", "Commerce équitable"}
PAYS = {"en:france": "France", "en:belgium": "Belgique", "en:switzerland": "Suisse", "en:germany": "Allemagne",
        "en:spain": "Espagne", "en:italy": "Italie", "en:united-kingdom": "Royaume-Uni",
        "en:united-states": "États-Unis", "en:netherlands": "Pays-Bas", "en:luxembourg": "Luxembourg",
        "en:canada": "Canada", "en:portugal": "Portugal"}

# Contexte réglementaire par catégorie Givaudan (sources : textes européens et français)
REGLEMENTATION = {
    "Toutes": [
        ("Règlement (CE) n° 1334/2008 sur les arômes", "Définit les arômes autorisés et la mention « arôme naturel » : touche directement l'offre Givaudan"),
        ("Règlement (UE) n° 1169/2011 « INCO »", "Information du consommateur : liste des ingrédients, allergènes, étiquetage"),
        ("Nutri-Score", "Logo nutritionnel facultatif en France ; un changement de recette peut faire gagner ou perdre une lettre"),
    ],
    "Beverages": [("Contribution sur les boissons sucrées (France)", "Taxe qui augmente avec la teneur en sucre : pousse à réduire le sucre")],
    "Dairy": [("Dénominations laitières protégées (règlement (UE) n° 1308/2013)", "« Lait », « fromage », « yaourt » réservés aux produits laitiers : contrainte pour les alternatives végétales")],
    "Sweet Goods": [("Interdiction du dioxyde de titane E171 (UE, 2022)", "Colorant blanc interdit : reformulation des confiseries et décors")],
    "Savoury": [("Réduction du sel", "Engagements de réduction du sel dans les plats préparés et assaisonnements")],
}


# ---------------------------------------------------------------- Cache

def cache() -> sqlite3.Connection:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CACHE)
    conn.execute("CREATE TABLE IF NOT EXISTS complements (siren TEXT, source TEXT, donnees TEXT, date TEXT, "
                 "PRIMARY KEY (siren, source))")
    return conn


def lire(siren: str) -> dict:
    """Tous les compléments en cache pour un SIREN : {source: données}."""
    if not CACHE.exists():
        return {}
    with sqlite3.connect(CACHE) as conn:
        return {s: json.loads(d) for s, d in
                conn.execute("SELECT source, donnees FROM complements WHERE siren = ?", (siren,))}


def ecrire(conn, siren: str, source: str, donnees) -> None:
    conn.execute("INSERT OR REPLACE INTO complements VALUES (?, ?, ?, ?)",
                 (siren, source, json.dumps(donnees, ensure_ascii=False), date.today().isoformat()))
    conn.commit()


# ---------------------------------------------------------------- Open Food Facts

FORMES = {"SAS", "SA", "SARL", "EURL", "SNC", "SCA", "SASU", "SCOP", "FRANCE", "STE", "SOC", "SOCIETE", "ETS", "CIE", "ET"}


def marques_possibles(nom: str) -> list[str]:
    """Marques à essayer : sigle entre parenthèses, nom sans forme juridique, premier mot distinctif."""
    sigles = [s.strip() for s in re.findall(r"\(([^)]*)\)", nom)]
    mots = [m for m in re.sub(r"\([^)]*\)", " ", nom).replace("&", " ").split() if m.upper().strip(".") not in FORMES]
    essais = sigles + [" ".join(mots)] + ([mots[0]] if len(mots) >= 3 and len(mots[0]) >= 4 else [])
    vus, out = set(), []
    for e in essais:
        tag = normaliser(e).replace(" ", "-")
        if len(tag) >= 3 and tag not in vus:
            vus.add(tag)
            out.append(tag)
    return out[:3]


def produits_off(nom: str) -> dict:
    """Produits Open Food Facts de la marque de l'entreprise, et leur synthèse."""
    for tag in marques_possibles(nom):
        try:
            r = web.get_api(OFF_URL, params={"brands_tags": tag, "fields": OFF_CHAMPS, "page_size": 100})
            r.raise_for_status()
            produits = r.json().get("products", [])
        except (requests.RequestException, ValueError):
            continue
        if produits:
            return synthese(tag, produits)
    return {"marque": None, "nb_produits": 0, "produits": []}


def synthese(tag: str, produits: list[dict]) -> dict:
    lignes, labels, nutri, pays, vegan = [], {}, {}, set(), 0
    for p in produits:
        labs = sorted({LABELS[t] for t in p.get("labels_tags") or [] if t in LABELS})
        analyse = p.get("ingredients_analysis_tags") or []
        if "en:vegan" in analyse:
            vegan += 1
            labs = sorted(set(labs) | {"Vegan (ingrédients)"})
        for l in labs:
            labels[l] = labels.get(l, 0) + 1
        ns = (p.get("nutriscore_grade") or "").upper()
        if ns in "ABCDE" and ns:
            nutri[ns] = nutri.get(ns, 0) + 1
        pays |= {PAYS.get(c, c.split(":")[-1]) for c in p.get("countries_tags") or []}
        cat = (p.get("categories_tags") or [""])[-1].split(":")[-1].replace("-", " ")
        lignes.append({"code": p.get("code"), "nom": p.get("product_name") or "", "marques": p.get("brands") or "",
                       "categorie": cat, "nutriscore": ns, "nova": p.get("nova_group"),
                       "labels": ", ".join(labs), "pays": ", ".join(sorted(PAYS.get(c, c.split(":")[-1])
                                                                      for c in p.get("countries_tags") or [])),
                       "url": f"https://world.openfoodfacts.org/product/{p.get('code')}"})
    n = len(lignes)
    premium = sum(1 for x in lignes if PREMIUM & set(x["labels"].split(", ")))
    return {"marque": tag, "nb_produits": n, "labels": labels, "nutriscore": dict(sorted(nutri.items())),
            "pays": sorted(pays), "part_premium": round(premium / n, 2) if n else None,
            "part_vegan": round(vegan / n, 2) if n else None, "produits": lignes}


# ---------------------------------------------------------------- Wikidata

def sites_wikidata(sirens: list[str]) -> dict[str, str]:
    """{SIREN: site officiel} pour les entreprises présentes dans Wikidata (propriété P1616 = SIREN)."""
    valeurs = " ".join(f'"{s}"' for s in sirens if s and s.isdigit())
    if not valeurs:
        return {}
    requete = f"SELECT ?siren ?site WHERE {{ VALUES ?siren {{ {valeurs} }} ?e wdt:P1616 ?siren ; wdt:P856 ?site . }}"
    try:
        r = web.get_api(WIKIDATA_URL, params={"query": requete, "format": "json"})
        r.raise_for_status()
        return {b["siren"]["value"]: b["site"]["value"] for b in r.json()["results"]["bindings"]}
    except (requests.RequestException, ValueError, KeyError):
        return {}


# ---------------------------------------------------------------- Lancement

def portee(off: dict, nb_etablissements) -> tuple[str, str]:
    """Portée estimée (valeurs du site : Locale, Régionale, Internationale) et sa justification."""
    etrangers = [p for p in off.get("pays", []) if p != "France"]
    if len(etrangers) >= 1:
        return "Internationale", f"produits vendus hors de France ({', '.join(etrangers[:5])}) selon Open Food Facts"
    if (nb_etablissements or 0) >= 3:
        return "Régionale", f"{nb_etablissements} établissements ouverts (SIRENE)"
    return "Locale", f"{nb_etablissements or 1} établissement(s) ouvert(s) (SIRENE), pas de vente à l'étranger connue"


def completer(entreprises: list[dict], force: bool = False) -> dict:
    bilan = {"traitees": 0, "avec_produits": 0, "avec_site": 0}
    conn = cache()
    a_faire = [e for e in entreprises if e.get("siren") and (force or "off" not in lire(e["siren"]))]
    print(f"[COMPLÉMENTS] {len(entreprises)} entreprises, {len(a_faire)} à interroger "
          f"(Open Food Facts : environ {len(a_faire) * 7 // 60 + 1} min)", flush=True)
    sites = sites_wikidata([e["siren"] for e in entreprises])
    for e in entreprises:
        if e["siren"] in sites:
            ecrire(conn, e["siren"], "wikidata", {"site": sites[e["siren"]]})
    for i, e in enumerate(a_faire, 1):
        off = produits_off(e["nom"])
        ecrire(conn, e["siren"], "off", off)
        print(f"  {i:>3}/{len(a_faire)} {e['nom'][:45]:<45} {off['nb_produits']:>3} produit(s)"
              + (f" (marque « {off['marque']} »)" if off["marque"] else ""), flush=True)
    for e in entreprises:
        c = lire(e["siren"])
        bilan["traitees"] += 1
        bilan["avec_produits"] += bool(c.get("off", {}).get("nb_produits"))
        bilan["avec_site"] += "wikidata" in c
    conn.close()
    print(f"\nBilan : {bilan['avec_produits']}/{bilan['traitees']} avec des produits Open Food Facts · "
          f"{bilan['avec_site']}/{bilan['traitees']} avec un site officiel (Wikidata)")
    return bilan


def main():
    ap = argparse.ArgumentParser(prog="python -m veille.completer", description="Compléments publics des prospects")
    ap.add_argument("--tous", action="store_true", help="toutes les entreprises, pas seulement les 15 prospects")
    ap.add_argument("--force", action="store_true", help="réinterroger même ce qui est en cache")
    args = ap.parse_args()

    from veille.afficher import entreprises, ouvrir
    from veille import prospects15
    ents = entreprises(ouvrir(), nom=None, avec_signaux=False, segment="aromes")
    if not args.tous:
        ents = [e for groupe in prospects15.selectionner(ents, 5).values() for e in groupe]
    completer(ents, args.force)


if __name__ == "__main__":
    main()
