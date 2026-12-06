"""Export SQL des prospects pour les tables du site (prospects, signals, contacts, fiches).

Le fichier produit remplace le contenu des 4 tables du site par les prospects du classeur. C'est l'équipe tech
qui l'applique, après vérification : ce script ne modifie aucune base, il lit seulement.

Sources :
  - le classeur (résultats des formules : l'ouvrir et l'enregistrer une fois dans Excel avant) ;
  - les tables actuelles du site, lues en lecture seule sur la branche Neon de NEON_DATABASE_URL, par l'API SQL
    HTTPS de Neon (port 443 : marche même quand le port 5432 est bloqué) ; on y garde ce que le classeur
    ne contient pas (site web, portée, historique, interlocuteurs, fiches déjà rédigées) ;
  - les données locales des nouveaux prospects (veille/nouveaux_prospects_v6.py, jamais versionné).
Un prospect déjà sur le site dont le SIREN a changé est indiqué par --remplace ANCIEN:NOUVEAU : ses signaux,
interlocuteurs et fiches sont rattachés au nouveau SIREN.

Mêmes règles que l'export précédent :
  - nombre de sources = nombre de liens différents (faits et actualités) ;
  - fiabilité : « élevée » si 2 faits « Non trouvé » ou moins, « moyenne » si 3 ou 4, « faible » au-delà ;
  - zones d'ombre : les faits non trouvés (fournisseur, croissance, prix, budget, réglementation, R&D).

Utilisation (depuis la racine du projet) :
    python neon/export_site.py data/exports/prospects_givaudan_25_v6.xlsx --remplace 437507650:457208619
Sorties (non versionnées) : data/exports/neon_v3_complement.sql (par défaut : compléter l'existant,
         rien n'est effacé) ou data/exports/neon_v3.sql (--tout-remplacer)
"""

import argparse
import json
import re
import sys
import unicodedata
import urllib.request
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse

from openpyxl import load_workbook

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
SORTIE = RACINE / "data" / "exports" / "neon_v3.sql"
HISTOIRE = "Aucun échange connu avec Givaudan."
ORDRE = [("Potentiel commercial", 30), ("Timing, avant le brief", 25), ("Dynamique et urgence", 20), ("Faisabilité", 15),
         ("Budget et prix", 10)]
ZONES = [("Fournisseur d'arômes connu", "Fournisseur actuel", "travaillent-ils déjà avec un aromaticien sur cette gamme ?"),
         ("Croissance", "Croissance", "comment évoluent leurs ventes cette année ?"),
         ("Positionnement prix", "Positionnement prix", "à quel prix leurs produits se vendent-ils ?"),
         ("Santé financière", "Budget", "quelle enveloppe pour les arômes ? Leurs comptes ne sont pas publiés."),
         ("Réglementation qui les touche", "Réglementation",
          "une contrainte (Nutri-Score, sucre, allergènes) pèse-t-elle sur leurs recettes ?"),
         ("R&D interne", "R&D", "peuvent-ils tester des échantillons en interne ?")]
MANQUE = re.compile(r"^(non trouvé|inconnu|comptes non publiés|non publié)", re.I)
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


# --- lecture -------------------------------------------------------------------------------------
def lire_env(nom):
    for ligne in (RACINE / ".env").read_text(encoding="utf-8").splitlines():
        if ligne.startswith(nom + "="):
            return ligne.split("=", 1)[1].strip().strip('"')
    sys.exit(f"{nom} introuvable dans .env")


def sql_lecture(url, requete):
    """Requête en lecture seule par l'API SQL HTTPS de Neon."""
    if not re.match(r"^\s*select\b", requete, re.I):
        raise ValueError("lecture seule")
    hote = urlparse(url).hostname
    req = urllib.request.Request(f"https://{hote}/sql", data=json.dumps({"query": requete, "params": []}).encode(),
                                 headers={"Neon-Connection-String": url, "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=90))["rows"]


def feuille(wb, nom):
    ws = wb[nom]
    t = ws.tables[list(ws.tables)[0]]
    r0, r1 = (int(x) for x in re.findall(r"\d+", t.ref))
    entetes = [c.value for c in ws[r0]]
    return [dict(zip(entetes, (c.value for c in ws[r]))) for r in range(r0 + 1, r1 + 1)]


# --- mise en forme -------------------------------------------------------------------------------
def lit(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (datetime, date)):
        return f"'{v:%Y-%m-%d}'"
    return "'" + str(v).replace("'", "''") + "'"


def jsonb(v):
    return lit(json.dumps(v, ensure_ascii=False)) + "::jsonb"


def ca_texte(v):
    if not isinstance(v, (int, float)):
        return "Non publié"
    t = f"{v:.1f}".replace(".", ",")
    return "~" + (t[:-2] if t.endswith(",0") else t) + " M€"


def date_fr(d):
    return f"{d.day} {MOIS[d.month - 1]} {d.year}"


def mots(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return [m for m in re.split(r"[^a-z0-9]+", s) if len(m) > 1]


def marques(liste, nom_legal):
    """Marques à afficher (séparées par des virgules), sauf celles déjà dans le nom légal."""
    if not liste:
        return None
    dans = set(mots(nom_legal))
    garde = [m.strip() for m in liste.split(";") if m.strip() and not all(x in dans for x in mots(m))]
    return ", ".join(garde) or None


# --- calculs repris du classeur ----------------------------------------------------------------
def score_axes(lignes):
    axes = []
    for critere, mx in ORDRE:
        items = [l for l in lignes if l["Critère"] == critere]
        axes.append({"label": critere, "value": sum(int(l["Points"]) for l in items), "max": mx,
                     "items": [{"label": l["Sous-critère"], "value": int(l["Points"]), "max": int(l["Max"])} for l in items],
                     "notes": [l["Justification"] for l in items]})
    return axes


def fiabilite(faits):
    nt = sum(1 for f in faits if str(f["Statut"]).strip().lower() == "non trouvé")
    return "élevée" if nt <= 2 else "moyenne" if nt <= 4 else "faible"


def nb_sources(faits, actus):
    liens = {f["Lien"] for f in faits if str(f["Lien"] or "").startswith("http")}
    return len(liens | {a["Lien"] for a in actus if str(a["Lien"] or "").startswith("http")})


def zones_ombre(vue, alerte):
    zones = []
    for col, sujet, texte in ZONES:
        v = str(vue.get(col) or "")
        if MANQUE.match(v):
            m = re.search(r"\((.+)\)\s*$", v)
            zones.append({"sujet": sujet, "texte": texte, **({"detail": m.group(1)} if m else {})})
    if alerte and not any(z["sujet"] == "Budget" for z in zones):
        zones.append({"sujet": "Budget", "texte": "à valider avant de proposer un projet sur-mesure."})
    return zones


COLONNES = ["id", "name", "segment", "activity", "country", "city", "size", "revenue", "reach", "website", "why", "history",
            "brands", "project_type", "budget_alert", "headcount", "official_url", "blind_spots", "score_total",
            "score_trend", "score_reliability", "score_sources", "score_axes"]
# Champs recalculés à partir du classeur pour un prospect déjà sur le site (les autres ne sont pas touchés)
MIS_A_JOUR = ["name", "score_total", "score_reliability", "score_sources", "score_axes", "project_type", "budget_alert",
              "official_url", "blind_spots"]
SIG = ["prospect_id", "position", "kind", "summary", "source", "url", "date"]
CON = ["prospect_id", "position", "name", "role", "since", "buying_role", "why", "email", "phone", "recommended"]
FIC = ["prospect_id", "takeaways", "questions", "model", "origin", "created_at"]


def valeur(col, v):
    return jsonb(v) if col in ("blind_spots", "score_axes", "takeaways", "questions") else lit(v)


def insert(table, cols, ligne, conflit=None):
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(valeur(c, ligne.get(c)) for c in cols)})"
    return sql + (f" ON CONFLICT ({conflit}) DO NOTHING;" if conflit else ";")


def main():
    ap = argparse.ArgumentParser(description="Export SQL des prospects pour le site")
    ap.add_argument("classeur")
    ap.add_argument("--remplace", nargs="*", default=[], help="ANCIEN_SIREN:NOUVEAU_SIREN")
    ap.add_argument("--tout-remplacer", action="store_true",
                    help="vider les 4 tables et tout réinsérer (par défaut : compléter l'existant sans rien effacer)")
    args = ap.parse_args()
    remplace = dict(x.split(":") for x in args.remplace)
    inverse = {v: k for k, v in remplace.items()}

    from veille.nouveaux_prospects_v6 import PROSPECTS, SITE  # données locales, non versionnées
    nouveaux = {p["siren"]: p for p in PROSPECTS}

    wb = load_workbook(args.classeur, data_only=True)
    pros = feuille(wb, "Prospects")
    if any(p["Score /100"] is None for p in pros):
        sys.exit("Résultats des formules absents : ouvrir le classeur dans Excel et l'enregistrer une fois.")
    vue = {str(v["SIREN"]): v for v in feuille(wb, "Vue par entreprise")}
    par = lambda nom: {s: [r for r in feuille(wb, nom) if str(r["SIREN"]) == s] for s in (str(p["SIREN"]) for p in pros)}
    faits, actus, score, questions = par("Faits"), par("Actualités"), par("Score détaillé"), par("Questions à poser")

    url = lire_env("NEON_DATABASE_URL")
    site = {r["id"]: r for r in sql_lecture(url, "select * from public.prospects")}
    sig = sql_lecture(url, f"select {', '.join(SIG)} from public.signals order by prospect_id, position")
    con = sql_lecture(url, f"select {', '.join(CON)} from public.contacts order by prospect_id, position")
    fic = sql_lecture(url, f"select {', '.join(FIC)} from public.fiches order by created_at")
    ids = {str(p["SIREN"]) for p in pros}
    re_id = lambda pid: remplace.get(pid, pid)

    # 1. Une ligne complète par prospect du classeur
    lignes, existants, ajoutes = {}, [], []
    for p in pros:
        s = str(p["SIREN"])
        ancien = site.get(inverse.get(s, s))
        alerte = str(p["Alerte budget"] or "").lower().startswith("valider")
        commun = dict(id=s, name=p["Entreprise"], score_total=int(p["Score /100"]), score_trend=0,
                      score_reliability=fiabilite(faits[s]), score_sources=nb_sources(faits[s], actus[s]),
                      score_axes=score_axes(score[s]), project_type=p["Type de projet"], budget_alert=alerte,
                      official_url=p["Fiche officielle"], blind_spots=zones_ombre(vue[s], alerte))
        if ancien and s not in remplace.values():  # déjà sur le site, même SIREN : on garde ses champs propres
            lignes[s] = {**ancien, **commun, "brands": ancien.get("brands") or marques(p["Marques"], p["Entreprise"])}
            existants.append(s)
        else:  # nouveau prospect, ou SIREN remplacé (l'ancienne ligne sert de base)
            base = ancien or {}
            lignes[s] = {**commun, "segment": "Taste & Wellbeing", "activity": p["Activité"], "country": "France",
                         "city": p["Ville"], "size": p["Taille"], "revenue": ca_texte(p["CA (M€)"]),
                         "reach": SITE[s]["reach"] if s in SITE else base.get("reach", "Nationale"),
                         "website": SITE[s]["website"] if s in SITE else base.get("website", ""),
                         "why": p["Pourquoi maintenant"], "history": base.get("history", HISTOIRE),
                         "brands": marques(p["Marques"], p["Entreprise"]),
                         "headcount": re.sub(r"\s*\(registre \d{4}\)$", "", str(p["Effectif"] or "")) or None}
            ajoutes.append(s)

    # 2. Signaux, interlocuteurs et fiches à ajouter (ceux du site restent, rattachés au nouveau SIREN si besoin)
    deja = {(re_id(r["prospect_id"]), int(r["position"])) for r in sig}
    sig_nouveaux = [dict(prospect_id=s, position=int(a["N°"]), kind=a["Type"], summary=a["Résumé"], source=a["Source"],
                         url=a["Lien"], date=a["Date"]) for s in ids for a in actus[s] if (s, int(a["N°"])) not in deja]
    con_nouveaux = [dict(prospect_id=s, position=i, name="Nom à identifier", role=c[2], since=None, buying_role=c[3],
                         why=f"Rôle à cibler, à joindre via le contact général de l'entreprise. Source : {c[5]}.",
                         email=c[1] if "@" in c[1] else "", phone=c[1] if c[0].startswith("Standard") else None,
                         recommended=c[4] == "Oui")
                    for s, p in nouveaux.items() for i, c in enumerate(p["contacts"], 1)]
    fic_nouvelles = []
    for s in nouveaux:
        tk = SITE[s]["takeaways"]
        qs = []
        for q in sorted(questions[s], key=lambda q: int(q["N°"])):
            lien = q["Liée à"]
            if lien.startswith("Actualité n°"):
                n = int(re.search(r"n° (\d+)", lien).group(1))
                qs.append({"text": q["Question"], "links": [i for i, t in enumerate(tk, 1) if t[3] == n][:1]})
            else:
                qs.append({"text": q["Question"], "links": "contacts" if lien.startswith("Interlocuteurs") else []})
        fic_nouvelles.append(dict(prospect_id=s, takeaways=[{"text": t[0], "source": f"{t[1]} · {date_fr(t[2])}"} for t in tk],
                                  questions=qs, model="equipe-data", origin="seed", created_at="2026-12-04 09:00:00+00"))

    out = [f"-- Généré par neon/export_site.py le {datetime.now():%Y-%m-%d %H:%M} à partir de {Path(args.classeur).name}",
           "BEGIN;",
           "ALTER TABLE prospects ADD COLUMN IF NOT EXISTS brands TEXT, ADD COLUMN IF NOT EXISTS project_type TEXT,\n"
           "  ADD COLUMN IF NOT EXISTS budget_alert BOOLEAN NOT NULL DEFAULT false, ADD COLUMN IF NOT EXISTS headcount TEXT,\n"
           "  ADD COLUMN IF NOT EXISTS official_url TEXT, ADD COLUMN IF NOT EXISTS blind_spots JSONB;",
           "ALTER TABLE signals ADD COLUMN IF NOT EXISTS url TEXT;"]
    if args.tout_remplacer:
        out[0:1] += ["-- Mode « tout remplacer » : vide les 4 tables du site et réinsère tout."]
        out += ["DELETE FROM fiches;", "DELETE FROM contacts;", "DELETE FROM signals;", "DELETE FROM prospects;"]
        out += [insert("prospects", COLONNES, lignes[str(p["SIREN"])]) for p in pros]
        out += [insert("signals", SIG, {**r, "prospect_id": re_id(r["prospect_id"])}) for r in sig if re_id(r["prospect_id"]) in ids]
        out += [insert("signals", SIG, r) for r in sig_nouveaux]
        out += [insert("contacts", CON, {**r, "prospect_id": re_id(r["prospect_id"])}) for r in con if re_id(r["prospect_id"]) in ids]
        out += [insert("contacts", CON, r) for r in con_nouveaux]
        out += [insert("fiches", FIC, {**r, "prospect_id": re_id(r["prospect_id"]), "created_at": str(r["created_at"])})
                for r in fic if re_id(r["prospect_id"]) in ids]
        out += [insert("fiches", FIC, r) for r in fic_nouvelles]
    else:
        out[0:1] += ["-- Mode « compléter » : rien n'est effacé. Les prospects déjà présents gardent leurs champs ; seuls le nom",
                     "-- officiel, le score et son détail, la fiabilité, les sources et les zones d'ombre sont mis à jour.",
                     "-- Les nouveaux prospects, signaux, interlocuteurs et fiches sont ajoutés. Rejouable sans doublon."]
        out.append("-- 1. Prospects ajoutés (dont les SIREN remplacés)")
        out += [insert("prospects", COLONNES, lignes[s], "id") for s in ajoutes]
        if remplace:
            out.append("-- 2. SIREN remplacés : signaux, interlocuteurs et fiches rattachés au nouveau SIREN, ancienne ligne retirée")
            for a, n in remplace.items():
                out += [f"UPDATE {t} SET prospect_id = {lit(n)} WHERE prospect_id = {lit(a)};" for t in ("signals", "contacts", "fiches")]
                out.append(f"DELETE FROM prospects WHERE id = {lit(a)};")
        out.append("-- 3. Prospects déjà présents : mise à jour des champs recalculés")
        for s in existants:
            l = lignes[s]
            champs = MIS_A_JOUR + (["brands"] if not site[s].get("brands") and l.get("brands") else [])
            out.append(f"UPDATE prospects SET {', '.join(f'{c} = {valeur(c, l.get(c))}' for c in champs)} WHERE id = {lit(s)};")
        out.append("-- 4. Signaux, interlocuteurs et fiches ajoutés")
        out += [insert("signals", SIG, r, "prospect_id, position") for r in sig_nouveaux]
        out += [insert("contacts", CON, r, "prospect_id, position") for r in con_nouveaux]
        for r in fic_nouvelles:  # une fiche « seed » par nouveau prospect, si elle n'existe pas déjà
            out.append(f"INSERT INTO fiches ({', '.join(FIC)}) SELECT {', '.join(valeur(c, r[c]) for c in FIC)} "
                       f"WHERE NOT EXISTS (SELECT 1 FROM fiches WHERE prospect_id = {lit(r['prospect_id'])} AND origin = 'seed');")
    out.append("COMMIT;")
    sortie = SORTIE if args.tout_remplacer else SORTIE.with_name("neon_v3_complement.sql")
    sortie.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Écrit : {sortie.relative_to(RACINE)} ({'tout remplacer' if args.tout_remplacer else 'compléter'}) : "
          f"{len(ajoutes)} prospects ajoutés, {len(existants)} mis à jour, {len(sig_nouveaux)} signaux, "
          f"{len(con_nouveaux)} interlocuteurs et {len(fic_nouvelles)} fiches ajoutés")


if __name__ == "__main__":
    main()
