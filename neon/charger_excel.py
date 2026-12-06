"""Charge un classeur Excel dans la base Neon (PostgreSQL), sans toucher aux tables du site.

Chaque tableau Excel (les tableaux filtrables, ex. « T_prospects ») devient une table PostgreSQL dans un
schéma à part, « data_givaudan » par défaut. Les tables du site de Ryan (public.prospects, signals…)
ne sont jamais modifiées.

Ce que fait le script, dans l'ordre :
  1. lit l'adresse de connexion NEON_DATABASE_URL dans le fichier .env (jamais sur GitHub) ;
  2. lit chaque tableau du classeur (avec les résultats des formules) ;
  3. devine le type de chaque colonne : texte, nombre entier, nombre décimal ou date
     (le SIREN reste du texte, pour garder les zéros du début) ;
  4. recrée chaque table (DROP + CREATE) dans le schéma, puis y verse les lignes ;
  5. crée une table « colonnes » qui garde le nom d'origine de chaque colonne Excel ;
  6. affiche le nombre de lignes de chaque table pour vérifier.

Utilisation (depuis la racine du projet) :
    pip install "psycopg[binary]" openpyxl
    python neon/charger_excel.py data/exports/prospects_givaudan_15_4.xlsx
    python neon/charger_excel.py fichier.xlsx --schema data_givaudan --essai   # lit sans rien écrire
    python neon/charger_excel.py fichier.xlsx --exclure journal_v5 journal_v6  # tableaux non chargés
"""

import argparse
import datetime as dt
import os
import re
import sys
import unicodedata
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import range_boundaries

RACINE = Path(__file__).resolve().parent.parent
COLONNES_TEXTE = {"siren", "siret", "code_naf", "annee_ca", "annee"}  # identifiants : toujours du texte


def lire_env(nom: str) -> str | None:
    """Lit une variable dans l'environnement, sinon dans le fichier .env à la racine du projet."""
    if os.environ.get(nom):
        return os.environ[nom]
    env = RACINE / ".env"
    if env.exists():
        for ligne in env.read_text(encoding="utf-8").splitlines():
            ligne = ligne.strip()
            if ligne.startswith(f"{nom}="):
                return ligne.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def nom_sql(texte: str) -> str:
    """« Score /100 » -> « score_100 » ; « Année CA » -> « annee_ca » (minuscules, sans accent)."""
    t = unicodedata.normalize("NFKD", str(texte)).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "_", t).strip("_") or "colonne"
    return ("c_" + t if t[0].isdigit() else t)[:60]


def type_colonne(nom: str, valeurs: list) -> str:
    vals = [v for v in valeurs if v not in (None, "")]
    if nom in COLONNES_TEXTE or not vals:
        return "TEXT"
    if all(isinstance(v, (dt.datetime, dt.date)) for v in vals):
        return "DATE"
    if all(isinstance(v, bool) for v in vals):
        return "BOOLEAN"
    if all(isinstance(v, int) and not isinstance(v, bool) for v in vals):
        return "BIGINT"
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
        return "DOUBLE PRECISION"
    return "TEXT"  # colonne mélangée (ex. « 94,9 » et « Non publié ») : gardée telle quelle en texte


def convertir(v, typ: str):
    if v in (None, ""):
        return None
    if typ == "TEXT":
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        if isinstance(v, (dt.datetime, dt.date)):
            return v.date().isoformat() if isinstance(v, dt.datetime) else v.isoformat()
        return str(v)
    if typ == "DATE":
        return v.date() if isinstance(v, dt.datetime) else v
    return v


def lire_tableaux(chemin: str) -> list[dict]:
    wb = load_workbook(chemin, data_only=True)  # data_only : résultats des formules, pas les formules
    tableaux = []
    for ws in wb.worksheets:
        for nom, ref in ws.tables.items():
            c0, r0, c1, r1 = range_boundaries(ref)
            entetes = [ws.cell(r0, c).value for c in range(c0, c1 + 1)]
            noms, vus = [], set()
            for e in entetes:  # noms de colonnes SQL uniques
                n = nom_sql(e)
                base, i = n, 2
                while n in vus:
                    n, i = f"{base}_{i}", i + 1
                vus.add(n)
                noms.append(n)
            lignes = [[ws.cell(r, c).value for c in range(c0, c1 + 1)] for r in range(r0 + 1, r1 + 1)]
            types = [type_colonne(n, [l[j] for l in lignes]) for j, n in enumerate(noms)]
            tableaux.append({"onglet": ws.title, "table": nom_sql(re.sub(r"^T_", "", nom)),
                             "entetes": entetes, "colonnes": noms, "types": types,
                             "lignes": [[convertir(v, t) for v, t in zip(l, types)] for l in lignes]})
    return tableaux


def main():
    ap = argparse.ArgumentParser(description="Charger un classeur Excel dans Neon (schéma à part)")
    ap.add_argument("fichier", help="classeur .xlsx")
    ap.add_argument("--schema", default="data_givaudan", help="schéma PostgreSQL (défaut : data_givaudan)")
    ap.add_argument("--essai", action="store_true", help="lire et afficher le plan, sans se connecter à Neon")
    ap.add_argument("--exclure", nargs="*", default=[],
                    help="tableaux à ne pas charger, par leur nom de table (ex. journal_v5 journal_v6)")
    args = ap.parse_args()

    if args.schema.lower() == "public":
        sys.exit("Refusé : le schéma « public » contient les tables du site. Choisissez un autre schéma.")
    tableaux = lire_tableaux(args.fichier)
    inconnus = set(args.exclure) - {t["table"] for t in tableaux}
    if inconnus:
        sys.exit(f"Tableaux à exclure introuvables : {', '.join(sorted(inconnus))}")
    if args.exclure:
        print(f"Exclus du chargement : {', '.join(args.exclure)}")
        tableaux = [t for t in tableaux if t["table"] not in args.exclure]
    print(f"{len(tableaux)} tableaux trouvés dans {args.fichier}")
    for t in tableaux:
        print(f"  {args.schema}.{t['table']:<22} {len(t['lignes']):>4} lignes · {len(t['colonnes'])} colonnes (onglet « {t['onglet']} »)")
    if args.essai:
        return

    url = lire_env("NEON_DATABASE_URL")
    if not url:
        sys.exit("NEON_DATABASE_URL introuvable : ajoutez-la dans le fichier .env (voir neon/README.md).")
    import psycopg
    from psycopg import sql

    with psycopg.connect(url) as conn:  # une seule transaction : tout est chargé, ou rien
        with conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(args.schema)))
            for t in tableaux:
                ident = sql.Identifier(args.schema, t["table"])
                cur.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(ident))
                cur.execute(sql.SQL("CREATE TABLE {} ({})").format(ident, sql.SQL(", ").join(
                    sql.SQL("{} {}").format(sql.Identifier(c), sql.SQL(ty)) for c, ty in zip(t["colonnes"], t["types"]))))
                if t["lignes"]:
                    cur.executemany(sql.SQL("INSERT INTO {} VALUES ({})").format(
                        ident, sql.SQL(", ").join(sql.Placeholder() * len(t["colonnes"]))), t["lignes"])
            # Dictionnaire : nom d'origine de chaque colonne Excel
            dico = sql.Identifier(args.schema, "colonnes")
            cur.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(dico))
            cur.execute(sql.SQL("CREATE TABLE {} (table_sql TEXT, colonne_sql TEXT, type_sql TEXT, "
                                "entete_excel TEXT, onglet_excel TEXT)").format(dico))
            cur.executemany(sql.SQL("INSERT INTO {} VALUES (%s, %s, %s, %s, %s)").format(dico),
                            [(t["table"], c, ty, str(e), t["onglet"]) for t in tableaux
                             for c, ty, e in zip(t["colonnes"], t["types"], t["entetes"])])
            print("\nVérification dans Neon :")
            for t in tableaux:
                cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(args.schema, t["table"])))
                n = cur.fetchone()[0]
                print(f"  {args.schema}.{t['table']:<22} {n:>4} lignes" + ("" if n == len(t["lignes"]) else "  <- DIFFÉRENCE"))
    print("\nTerminé. Dans l'éditeur SQL de Neon : SELECT * FROM " + f"{args.schema}.prospects;")


if __name__ == "__main__":
    main()
