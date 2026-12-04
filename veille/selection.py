"""Sélection des 15 prospects demandés par l'équipe : 5 TPE, 5 PME, 5 grandes entreprises,
avec toutes leurs informations, leurs sources et leurs 3 meilleures actualités (date, source, lien).

Lit les fichiers de l'export (data/exports/prospects_reels.csv et signaux.csv) : lance d'abord
`python -m veille exporter`. Ne modifie rien.

Utilisation (depuis la racine du projet) :
    python -m veille.selection              # affiche les 15 fiches dans le terminal
    python -m veille.selection --csv        # + data/exports/selection_15_prospects.csv (une ligne par prospect)
    python -m veille.selection --html       # + data/exports/selection_15_prospects.html, ouverte dans le navigateur
    python -m veille.selection --nombre 3   # 3 par taille au lieu de 5

Choix des prospects, dans chaque taille :
    1. on écarte les entreprises en difficulté (procédure collective ou radiation au BODACC) ;
    2. on garde en priorité celles qui ont de vraies actualités (presse, signaux forts ou moyens) ;
    3. puis celles qui ont le plus de signaux, puis celles dont le chiffre d'affaires est connu.
"""

import argparse
import html
import webbrowser

import pandas as pd

from veille.config import ROOT_DIR

EXPORTS = ROOT_DIR / "data" / "exports"
TAILLES = {"TPE": "Très petites entreprises (moins de 10 salariés)",
           "PME": "Petites et moyennes entreprises (moins de 250 salariés)",
           "GE": "Grandes entreprises"}
TRANCHES_TPE = ("1 ou 2 salariés", "3 à 5 salariés", "6 à 9 salariés")
POIDS_FORCE = {"fort": 3, "moyen": 2, "risque": 1, "faible": 0}
SOURCE_REGISTRE = "SIRENE (INSEE) via l'API Recherche d'entreprises de l'État"
SOURCE_CA = "Comptes annuels publiés, via l'API Recherche d'entreprises de l'État"


def charger() -> tuple[pd.DataFrame, pd.DataFrame]:
    fp, fs = EXPORTS / "prospects_reels.csv", EXPORTS / "signaux.csv"
    if not fp.exists():
        raise SystemExit(f"Fichier introuvable : {fp}\nLance d'abord : python -m veille exporter")
    p = pd.read_csv(fp, dtype=str).fillna("")
    s = pd.read_csv(fs, dtype=str).fillna("") if fs.exists() else pd.DataFrame(columns=["Company_ID"])
    return p, s


def taille(ligne) -> str:
    """TPE / PME / ETI / GE. L'INSEE range les TPE dans « PME » : on les reconnaît à l'effectif."""
    if ligne.get("Economie.Taille_entreprise"):
        return ligne["Economie.Taille_entreprise"]
    cat = ligne.get("Economie.Categorie_INSEE", "")
    if ligne.get("Economie.Tranche_effectif", "") in TRANCHES_TPE and cat in ("PME", ""):
        return "TPE"
    return cat


def actualites(signaux: pd.DataFrame, siren: str, n: int = 3) -> pd.DataFrame:
    """Les n meilleures actualités : d'abord la presse et les signaux forts, puis les plus récentes."""
    a = signaux[signaux["Company_ID"] == siren].copy()
    if a.empty:
        return a
    a["_poids"] = a["Force"].map(POIDS_FORCE).fillna(0) + (a["Canal"] == "presse") * 2
    return a.sort_values(["_poids", "Date"], ascending=False).head(n)


def selectionner(p: pd.DataFrame, s: pd.DataFrame, nombre: int) -> dict[str, pd.DataFrame]:
    p = p.copy()
    p["_taille"] = p.apply(taille, axis=1)
    utiles = s[(s["Canal"] == "presse") | s["Force"].isin(["fort", "moyen"])] if len(s) else s
    p["_actus_utiles"] = p["Identification.Company_ID"].map(utiles.groupby("Company_ID").size()).fillna(0)
    p["_nb_signaux"] = p["Identification.Company_ID"].map(s.groupby("Company_ID").size()).fillna(0)
    p["_ca_connu"] = (p["Economie.Chiffre_daffaires_M_EUR"] != "").astype(int)
    p = p[p["Qualification.Alerte"] == ""]  # pas d'entreprise en difficulté
    ordre = ["_actus_utiles", "_nb_signaux", "_ca_connu"]
    return {t: p[p["_taille"] == t].sort_values(ordre, ascending=False).head(nombre) for t in TAILLES}


def ca_lisible(ligne) -> str:
    ca = ligne["Economie.Chiffre_daffaires_M_EUR"]
    if not ca:
        return "non publié"
    annee = f" ({ligne['Economie.Annee_CA']})" if ligne.get("Economie.Annee_CA") else ""
    return f"{float(ca):,.2f} M€{annee}".replace(",", " ").replace(".", ",")


def infos(ligne) -> list[tuple[str, str, str]]:
    """(libellé, valeur, source) de chaque information de la fiche."""
    collecte = ligne.get("Sources.Date_collecte", "")
    return [
        ("SIREN", ligne["Identification.Company_ID"], SOURCE_REGISTRE),
        ("Adresse", ", ".join(x for x in (ligne.get("Identification.Adresse", ""), ligne.get("Identification.Ville", "")) if x), SOURCE_REGISTRE),
        ("Région", ligne.get("Identification.Region", ""), SOURCE_REGISTRE),
        ("Activité (code NAF)", f"{ligne.get('Activite.Secteur', '')} ({ligne.get('Activite.Code_NAF', '')})", SOURCE_REGISTRE),
        ("Catégorie Givaudan", ligne.get("Activite.Categorie_Givaudan", ""), "Déduite du code NAF (règles du projet)"),
        ("Effectif", ligne.get("Economie.Tranche_effectif", ""), SOURCE_REGISTRE),
        ("Taille INSEE", ligne.get("Economie.Categorie_INSEE", ""), SOURCE_REGISTRE),
        ("Chiffre d'affaires", ca_lisible(ligne), SOURCE_CA if ligne["Economie.Chiffre_daffaires_M_EUR"] else "—"),
        ("Résultat net", f"{ligne['Economie.Resultat_net_M_EUR']} M€" if ligne.get("Economie.Resultat_net_M_EUR") else "non publié",
         SOURCE_CA if ligne.get("Economie.Resultat_net_M_EUR") else "—"),
        ("Activité avec un concurrent", ligne.get("Qualification.Activite_concurrent", "") or "aucune détectée", "Presse spécialisée"),
        ("Informations manquantes", ligne.get("Qualification.Informations_manquantes", ""), "Contrôle de l'export"),
        ("Date de collecte", collecte, ""),
    ]


# ---------------------------------------------------------------- Terminal

def afficher(selection: dict, s: pd.DataFrame) -> None:
    for t, groupe in selection.items():
        print("\n" + "#" * 100)
        print(f"  {TAILLES[t]} : {len(groupe)} trouvée(s)")
        print("#" * 100)
        for _, l in groupe.iterrows():
            print(f"\n=== {l['Identification.Nom']} ===")
            for lib, val, src in infos(l):
                if val:
                    print(f"  {lib:<28} {val}" + (f"   [source : {src}]" if src else ""))
            a = actualites(s, l["Identification.Company_ID"])
            print(f"  Actualités ({len(a)}) :")
            if a.empty:
                print("    aucune actualité trouvée")
            for i, (_, x) in enumerate(a.iterrows(), 1):
                print(f"    {i}. [{x['Date']}] {x['Titre']}")
                print(f"       {x['Categorie']} · force {x['Force']} · source : {x['Media']} ({x['Fiabilite']})")
                print(f"       {x['URL']}")


# ---------------------------------------------------------------- Fichiers

def vers_csv(selection: dict, s: pd.DataFrame):
    lignes = []
    for t, groupe in selection.items():
        for _, l in groupe.iterrows():
            d = {"Taille": t, "Nom": l["Identification.Nom"]}
            for lib, val, src in infos(l):
                d[lib] = val
                if src:
                    d[f"Source – {lib}"] = src
            for i, (_, x) in enumerate(actualites(s, l["Identification.Company_ID"]).iterrows(), 1):
                d[f"Actu {i} – date"] = x["Date"]
                d[f"Actu {i} – titre"] = x["Titre"]
                d[f"Actu {i} – type"] = x["Categorie"]
                d[f"Actu {i} – source"] = x["Media"]
                d[f"Actu {i} – fiabilité"] = x["Fiabilite"]
                d[f"Actu {i} – lien"] = x["URL"]
            lignes.append(d)
    chemin = EXPORTS / "selection_15_prospects.csv"
    pd.DataFrame(lignes).to_csv(chemin, index=False, encoding="utf-8-sig")  # utf-8-sig : accents lisibles dans Excel
    print(f"\nCSV créé : {chemin}")


def lien(url: str) -> str:
    if url.startswith(("https://", "http://")):
        return f'<a href="{html.escape(url)}" target="_blank">ouvrir</a>'
    return html.escape(url)


def vers_html(selection: dict, s: pd.DataFrame):
    e = html.escape
    blocs = []
    for t, groupe in selection.items():
        blocs.append(f"<h2>{e(TAILLES[t])} ({len(groupe)})</h2>")
        for _, l in groupe.iterrows():
            lignes = "".join(f"<tr><th>{e(lib)}</th><td>{e(val)}</td><td class='src'>{e(src)}</td></tr>"
                             for lib, val, src in infos(l) if val)
            a = actualites(s, l["Identification.Company_ID"])
            actus = "".join(f"<tr><td>{e(x['Date'])}</td><td>{e(x['Titre'])}</td><td>{e(x['Categorie'])}</td>"
                            f"<td>{e(x['Force'])}</td><td>{e(x['Media'])}</td><td>{e(x['Fiabilite'])}</td>"
                            f"<td>{lien(x['URL'])}</td></tr>" for _, x in a.iterrows()) \
                or "<tr><td colspan='7'>Aucune actualité trouvée</td></tr>"
            blocs.append(f"""<div class="fiche"><h3>{e(l['Identification.Nom'])}</h3>
<table><tr><th>Information</th><th>Valeur</th><th>Source</th></tr>{lignes}</table>
<h4>3 actualités</h4>
<table><tr><th>Date</th><th>Titre</th><th>Type</th><th>Force</th><th>Source</th><th>Fiabilité</th><th>Lien</th></tr>{actus}</table></div>""")
    page = f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>ProspectAI – 15 prospects</title>
<style>body{{font-family:system-ui,sans-serif;margin:24px;max-width:1150px;color:#222}}
table{{border-collapse:collapse;width:100%;margin:6px 0}}td,th{{border:1px solid #ddd;padding:6px;text-align:left;font-size:14px;vertical-align:top}}
th{{background:#f3f3f3}}.src{{color:#666;font-size:12px}}.fiche{{border:1px solid #ccc;border-radius:8px;padding:10px 14px;margin:12px 0}}
h2{{border-bottom:2px solid #1f4e5f;padding-bottom:4px;margin-top:32px}}</style></head><body>
<h1>ProspectAI – 15 prospects (arômes, France)</h1>
<p>Sources publiques : SIRENE (INSEE), BODACC (Bulletin officiel des annonces civiles et commerciales), presse spécialisée.
Entreprises en difficulté écartées. Aucun contact nominatif (RGPD).</p>{''.join(blocs)}</body></html>"""
    chemin = EXPORTS / "selection_15_prospects.html"
    chemin.write_text(page, encoding="utf-8")
    print(f"Page créée : {chemin}")
    webbrowser.open(chemin.resolve().as_uri())


def main():
    ap = argparse.ArgumentParser(prog="python -m veille.selection", description="5 TPE, 5 PME, 5 grandes entreprises")
    ap.add_argument("--nombre", type=int, default=5, help="nombre d'entreprises par taille (défaut : 5)")
    ap.add_argument("--csv", action="store_true", help="enregistrer aussi un CSV (une ligne par prospect)")
    ap.add_argument("--html", action="store_true", help="enregistrer aussi une page web et l'ouvrir")
    args = ap.parse_args()

    p, s = charger()
    selection = selectionner(p, s, args.nombre)
    afficher(selection, s)
    manque = [t for t, g in selection.items() if len(g) < args.nombre]
    if manque:
        print(f"\nAttention : pas assez d'entreprises pour {', '.join(manque)} "
              "(as-tu lancé enrichir puis exporter après l'ajout des TPE ?)")
    if args.csv:
        vers_csv(selection, s)
    if args.html:
        vers_html(selection, s)


if __name__ == "__main__":
    main()
