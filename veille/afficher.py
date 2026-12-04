"""Afficher tout ce que la veille a collecté : chaque entreprise avec ses informations, ses signaux et ses sources.

La base est ouverte en LECTURE SEULE : ce script ne modifie rien.

Utilisation (depuis la racine du projet) :
    python -m veille.afficher                      # résumé des tables + toutes les fiches dans le terminal
    python -m veille.afficher --nom <mot>         # seulement les entreprises dont le nom contient ce mot
    python -m veille.afficher --segment aromes     # seulement le segment arômes (Taste & Wellbeing)
    python -m veille.afficher --tous               # inclure les rejetées
    python -m veille.afficher --avec-signaux       # seulement les entreprises qui ont au moins un signal
    python -m veille.afficher --taille TPE PME GE --par-taille 5   # les 5 plus intéressantes de chaque taille
    python -m veille.afficher --taille TPE --region Bretagne        # filtres combinables (+ --categorie Dairy)
    python -m veille.afficher --tables             # contenu brut de chaque table (20 premières lignes)
    python -m veille.afficher --html               # page web data/exports/donnees_veille.html, ouverte dans le navigateur
"""

import argparse
import html
import json
import sqlite3
import webbrowser
from pathlib import Path

from veille.config import DB_PATH, ROOT_DIR
from veille.decouverte import TRANCHES

EXPORT_HTML = ROOT_DIR / "data" / "exports" / "donnees_veille.html"

# Libellés lisibles des colonnes de la table candidats
LIBELLES = {
    "id": "Identifiant", "nom": "Nom", "siren": "SIREN", "naf": "Code NAF", "secteur": "Secteur",
    "segment": "Segment Givaudan", "categorie": "Catégorie Givaudan", "ville": "Ville", "adresse": "Adresse",
    "departement": "Département", "region": "Région", "region_code": "Code région",
    "tranche": "Effectif", "categorie_entreprise": "Taille (INSEE)", "nb_etablissements": "Établissements",
    "ca": "Chiffre d'affaires (€)", "annee_ca": "Année du CA", "croissance_ca": "Croissance du CA (%/an)",
    "resultat_net": "Résultat net (€)", "finances": "Historique financier",
    "score": "Score de découverte", "detail": "Détail du score", "raisons": "Raisons", "sources": "Sources",
    "statut": "Statut", "decouvert_le": "Découvert le", "maj_le": "Mis à jour le", "enrichi_le": "Enrichi le",
}


def ouvrir() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise SystemExit(f"Base introuvable : {DB_PATH}\nLance d'abord : python -m veille decouvrir")
    conn = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)  # lecture seule
    conn.row_factory = sqlite3.Row
    return conn


def tables(conn) -> list[str]:
    return [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                       "AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def compter(conn, table: str) -> int:
    return conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]


def lisible(valeur) -> str:
    """Rend lisible une valeur : JSON déplié, grands nombres avec espaces."""
    if valeur is None or valeur == "":
        return ""
    if isinstance(valeur, float) and valeur.is_integer():
        valeur = int(valeur)
    if isinstance(valeur, int) and abs(valeur) >= 10_000:
        return f"{valeur:,}".replace(",", " ")
    if isinstance(valeur, str) and valeur[:1] in "[{":
        try:
            obj = json.loads(valeur)
        except ValueError:
            return valeur
        if isinstance(obj, list):
            return " | ".join(lisible(json.dumps(x, ensure_ascii=False) if isinstance(x, (dict, list)) else x)
                              for x in obj)
        if isinstance(obj, dict):
            return " | ".join(f"{k} : {v}" for k, v in obj.items())
    return str(valeur)


SEGMENTS = {"aromes": "Taste & Wellbeing", "parfums": "Fragrance & Beauty"}


def entreprises(conn, nom: str | None, avec_signaux: bool, segment: str | None = None,
                tous: bool = False) -> list[dict]:
    """Par défaut, les mêmes entreprises que l'export pour Abanoub : toutes sauf les rejetées."""
    if "candidats" not in tables(conn):
        return []
    lignes = [dict(r) for r in conn.execute("SELECT * FROM candidats ORDER BY nom")]
    if not tous:
        lignes = [l for l in lignes if l.get("statut") != "rejete" and l.get("siren")]
    if segment:
        lignes = [l for l in lignes if l.get("segment") == SEGMENTS[segment]]
    if nom:
        lignes = [l for l in lignes if nom.lower() in (l.get("nom") or "").lower()]
    for l in lignes:
        l["_signaux"] = signaux_de(conn, l)
        l["_taille"] = taille(l)
        l["tranche"] = TRANCHES.get(l.get("tranche") or "", (l.get("tranche"), 0))[0]  # code INSEE -> libellé
    if avec_signaux:
        lignes = [l for l in lignes if l["_signaux"]]
    return lignes


FIABILITE = {"registre": "Haute (officielle)", "annonces": "Haute (officielle)",
             "presse": "Moyenne (presse)", "emploi": "Haute (officielle)"}
POIDS_FORCE = {"fort": 3, "moyen": 2, "risque": 1, "faible": 0}


def signaux_de(conn, ent: dict) -> list[dict]:
    """Signaux de l'entreprise, du plus récent au plus ancien.
    enrichir les range dans la colonne « sources » de candidats ; l'ancienne table « signaux » sert de secours."""
    try:
        bruts = json.loads(ent.get("sources") or "[]")
    except ValueError:
        bruts = []
    signaux = [{"date": x.get("date") or "", "type": x.get("categorie") or x.get("type_signal") or x.get("type") or "",
                "force": x.get("force") or "", "titre": x.get("titre") or x.get("resume") or "",
                "source": x.get("media") or x.get("type") or x.get("canal") or "",
                "fiabilite": FIABILITE.get(x.get("canal"), "Moyenne (presse)"), "url": x.get("url") or "",
                "canal": x.get("canal") or ""}
               for x in bruts if isinstance(x, dict) and x.get("url")]
    if not signaux and "signaux" in tables(conn):
        ids = [x for x in (ent.get("id"), ent.get("siren")) if x]
        if ids:
            for r in conn.execute(f"SELECT * FROM signaux WHERE entreprise_id IN ({','.join('?' * len(ids))})", ids):
                r = dict(r)
                signaux.append({"date": r.get("date_evenement") or r.get("date_publication") or "",
                                "type": r.get("type_signal") or "", "force": "", "titre": r.get("resume") or "",
                                "source": r.get("source") or "", "fiabilite": r.get("fiabilite") or "",
                                "url": r.get("url") or "", "canal": ""})
    return sorted(signaux, key=lambda x: x["date"], reverse=True)


def taille(ent: dict) -> str:
    """TPE / PME / ETI / GE. L'INSEE range les TPE dans « PME » : on les reconnaît à l'effectif."""
    cat = ent.get("categorie_entreprise") or ""
    if ent.get("tranche") in ("01", "02", "03") and cat in ("PME", ""):
        return "TPE"
    return cat or "inconnue"


def interet(ent: dict) -> tuple:
    """Pour trier : d'abord les vraies actualités (presse, signaux forts), puis le nombre de signaux, puis le CA connu."""
    sig = ent["_signaux"]
    utiles = sum(1 for x in sig if x["canal"] == "presse" or x["force"] in ("fort", "moyen"))
    return (utiles, len(sig), ent.get("ca") is not None)


# ---------------------------------------------------------------- Terminal

def resume_tables(conn) -> None:
    print(f"\nBase : {DB_PATH}\n")
    print(f"{'Table':<20}{'Lignes':>8}")
    print("-" * 28)
    for t in tables(conn):
        print(f"{t:<20}{compter(conn, t):>8}")
    print()


def afficher_fiche(ent: dict) -> None:
    print("=" * 90)
    print(f"  {ent.get('nom')}  (SIREN {ent.get('siren') or '—'}) · {ent['_taille']} · {ent.get('segment') or 'segment inconnu'}")
    print("=" * 90)
    for col, val in ent.items():
        if col.startswith("_") or col in ("nom", "sources", "detail"):
            continue
        texte = lisible(val)
        if texte:
            print(f"  {LIBELLES.get(col, col):<26} {texte}")
    sig = ent["_signaux"]
    print(f"\n  Actualités et signaux : {len(sig)}")
    for x in sig:
        print(f"   - [{x['date'] or 'date inconnue'}] {x['titre']}")
        print(f"     {x['type']}{' · force ' + x['force'] if x['force'] else ''} · source : {x['source']} "
              f"({x['fiabilite']}) · {x['url']}")
    print()


def afficher_tables(conn, limite: int = 20) -> None:
    for t in tables(conn):
        cur = conn.execute(f'SELECT * FROM "{t}" LIMIT {limite}')
        cols = [c[0] for c in cur.description]
        print(f"\n### Table {t}  (colonnes : {', '.join(cols)})")
        for r in cur:
            print("  " + " | ".join(lisible(v)[:60] for v in r))


# ---------------------------------------------------------------- Page HTML

def lien(url) -> str:
    url = str(url or "")
    if url.startswith(("https://", "http://")):
        return f'<a href="{html.escape(url)}" target="_blank">{html.escape(url[:70])}</a>'
    return html.escape(url)


def page_html(conn, ents: list[dict]) -> str:
    e = html.escape
    resume = "".join(f"<tr><td>{e(t)}</td><td>{compter(conn, t)}</td></tr>" for t in tables(conn))
    nb_sig = sum(len(x["_signaux"]) for x in ents)
    fiches = []
    for ent in ents:
        infos = "".join(f"<tr><th>{e(LIBELLES.get(c, c))}</th><td>{e(lisible(v))}</td></tr>"
                        for c, v in ent.items() if not c.startswith("_") and c not in ("nom", "sources", "detail") and lisible(v))
        sig = "".join(
            f"<tr><td>{e(x['date'])}</td><td>{e(x['type'])}</td><td>{e(x['titre'])}</td>"
            f"<td>{e(x['source'])}</td><td>{e(x['fiabilite'])}</td><td>{lien(x['url'])}</td></tr>"
            for x in ent["_signaux"]) or '<tr><td colspan="6">Aucun signal</td></tr>'
        texte_recherche = e(f"{ent.get('nom')} {ent['_taille']} {ent.get('siren')} {ent.get('ville')} {ent.get('region')} "
                            f"{ent.get('categorie')}".lower())
        fiches.append(f"""
<details class="fiche" data-q="{texte_recherche}">
  <summary><b>{e(ent.get('nom') or '')}</b> · {e(ent['_taille'])} · {e(ent.get('ville') or '')} · {e(ent.get('categorie') or '')}
    <span class="badge">{len(ent['_signaux'])} signal(s)</span></summary>
  <table class="infos">{infos}</table>
  <h4>Signaux et sources</h4>
  <table class="sig"><tr><th>Date</th><th>Type</th><th>Titre</th><th>Source</th><th>Fiabilité</th><th>Lien</th></tr>{sig}</table>
</details>""")
    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8">
<title>ProspectAI – données de la veille</title>
<style>
 body{{font-family:system-ui,sans-serif;margin:24px;color:#222;max-width:1200px}}
 h1{{margin-bottom:4px}} .sous{{color:#666;margin-top:0}}
 input{{width:100%;padding:10px;font-size:16px;margin:12px 0;box-sizing:border-box}}
 table{{border-collapse:collapse;width:100%;margin:6px 0}} td,th{{border:1px solid #ddd;padding:6px;text-align:left;vertical-align:top;font-size:14px}}
 .infos th{{width:220px;background:#f6f6f6}} .sig th{{background:#f0f0f0}}
 .fiche{{border:1px solid #ccc;border-radius:8px;padding:8px 12px;margin:8px 0}} summary{{cursor:pointer}}
 .badge{{background:#eef;border-radius:10px;padding:2px 8px;font-size:12px;margin-left:8px}}
 .resume{{width:auto}}
</style></head><body>
<h1>ProspectAI – données collectées</h1>
<p class="sous">{len(ents)} entreprises · {nb_sig} signaux · sources publiques (SIRENE/INSEE, BODACC, presse) · base {e(DB_PATH.name)}</p>
<table class="resume"><tr><th>Table</th><th>Lignes</th></tr>{resume}</table>
<input id="q" placeholder="Rechercher une entreprise, un SIREN, une ville, une région…">
{''.join(fiches)}
<script>
document.getElementById('q').addEventListener('input', ev => {{
  const q = ev.target.value.toLowerCase();
  document.querySelectorAll('.fiche').forEach(f => f.style.display = f.dataset.q.includes(q) ? '' : 'none');
}});
</script></body></html>"""


def main():
    p = argparse.ArgumentParser(prog="python -m veille.afficher", description="Afficher les données de la veille")
    p.add_argument("--nom", help="filtrer par nom d'entreprise")
    p.add_argument("--avec-signaux", action="store_true", help="seulement les entreprises qui ont un signal")
    p.add_argument("--segment", choices=list(SEGMENTS), help="aromes (Taste & Wellbeing) ou parfums (Fragrance & Beauty)")
    p.add_argument("--tous", action="store_true", help="inclure aussi les entreprises rejetées ou sans SIREN")
    p.add_argument("--taille", nargs="*", choices=["TPE", "PME", "ETI", "GE"], help="ex. --taille TPE PME GE")
    p.add_argument("--region", help="nom de région (ex. « Bretagne »), partie du nom acceptée")
    p.add_argument("--categorie", choices=["Savoury", "Beverages", "Dairy", "Sweet Goods"], help="catégorie Givaudan")
    p.add_argument("--par-taille", type=int, metavar="N",
                   help="garder les N entreprises les plus intéressantes de chaque taille (ex. 5)")
    p.add_argument("--tables", action="store_true", help="afficher le contenu brut de chaque table")
    p.add_argument("--html", action="store_true", help="générer une page web et l'ouvrir")
    args = p.parse_args()

    conn = ouvrir()
    if args.tables:
        resume_tables(conn)
        afficher_tables(conn)
        return
    ents = entreprises(conn, args.nom, args.avec_signaux, args.segment, args.tous)
    if args.taille:
        ents = [x for x in ents if x["_taille"] in args.taille]
    if args.region:
        ents = [x for x in ents if args.region.lower() in (x.get("region") or "").lower()]
    if args.categorie:
        ents = [x for x in ents if x.get("categorie") == args.categorie]
    if args.par_taille:
        ordre = args.taille or ["TPE", "PME", "ETI", "GE"]
        groupes = {t: sorted([x for x in ents if x["_taille"] == t], key=interet, reverse=True)[:args.par_taille]
                   for t in ordre}
        ents = [x for t in ordre for x in groupes[t]]
    if args.html:
        EXPORT_HTML.parent.mkdir(parents=True, exist_ok=True)
        EXPORT_HTML.write_text(page_html(conn, ents), encoding="utf-8")
        print(f"Page créée : {EXPORT_HTML}")
        webbrowser.open(EXPORT_HTML.resolve().as_uri())
        return
    resume_tables(conn)
    for ent in ents:
        afficher_fiche(ent)
    print(f"{len(ents)} entreprise(s) affichée(s).")
    for titre, cle in (("taille", "_taille"), ("segment", "segment")):
        compte = {}
        for ent in ents:
            compte[ent.get(cle) or "inconnu"] = compte.get(ent.get(cle) or "inconnu", 0) + 1
        print(f"  Par {titre} : " + " · ".join(f"{k} {v}" for k, v in sorted(compte.items())))


if __name__ == "__main__":
    main()
