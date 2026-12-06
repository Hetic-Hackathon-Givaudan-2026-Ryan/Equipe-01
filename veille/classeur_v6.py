"""Version 6 du classeur : les 15 prospects corrigés (v5) + 10 nouveaux prospects (3 GE, 3 PME, 4 TPE).

Lit data/exports/prospects_givaudan_15_v5.xlsx (jamais modifié) et les données de veille/nouveaux_prospects_v6.py,
puis écrit data/exports/prospects_givaudan_25_v6.xlsx. Même structure, mêmes formules, même grille de score.
Ouvrir ensuite le fichier dans Excel et l'enregistrer une fois (calcul des formules) avant neon/charger_excel.py.

Utilisation (depuis la racine du projet) :
    python -m veille.classeur_v5      # si le v5 n'existe pas encore
    python -m veille.classeur_v6
"""

import copy
import re
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.worksheet.table import Table

from veille.nouveaux_prospects_v6 import LIMITES, PROSPECTS  # données réelles : fichier local, jamais sur git

RACINE = Path(__file__).resolve().parent.parent
ENTREE = RACINE / "data" / "exports" / "prospects_givaudan_15_v5.xlsx"
SORTIE = RACINE / "data" / "exports" / "prospects_givaudan_25_v6.xlsx"
DATE_CALCUL = datetime(2026, 12, 4)
CHAMPS = [("Adéquation", "Nom, pays, ville, segment, activité"), ("Potentiel : taille", "CA (dernier publié) et année"),
          ("Potentiel : volume", "Pays où le projet est lancé"), ("Timing : fraîcheur", "Signal le plus récent"),
          ("Timing : urgence", "Date de lancement annoncée"), ("Timing : verrouillage", "Fournisseur d'arômes connu"),
          ("Dynamique", "Croissance"), ("Budget", "Positionnement prix"), ("Budget", "Santé financière"),
          ("Faisabilité", "Besoin technique visible"), ("Faisabilité", "Réglementation qui les touche"),
          ("Faisabilité", "R&D interne")]
journal = []


def table(ws):
    return ws.tables[list(ws.tables)[0]]


def fin(ws, t=None):
    t = t or table(ws)
    return int(re.search(r"\d+$", t.ref).group())


def etendre(ws, t, nouvelle_fin):
    t.ref = re.sub(r"\d+$", str(nouvelle_fin), t.ref)
    if t.autoFilter is not None:
        t.autoFilter.ref = t.ref


def ajouter(ws, valeurs_lignes, liens: dict | None = None, styles: dict | None = None, t=None):
    """Ajoute des lignes à la fin du tableau en copiant le style de la dernière ligne ; renvoie les n° de ligne."""
    t = t or table(ws)
    derniere = fin(ws, t)
    rows = []
    for i, valeurs in enumerate(valeurs_lignes, 1):
        r = derniere + i
        for j, v in enumerate(valeurs, 1):
            c = ws.cell(r, j)
            c._style = copy.copy(ws.cell(derniere, j)._style)
            c.value = v
            if isinstance(v, str) and v.startswith("http"):
                c.hyperlink = v
        rows.append(r)
    etendre(ws, t, derniere + len(valeurs_lignes))
    return rows


def styles_statut(wb):
    """Style de cellule de la feuille Vue par statut du fait (vert, jaune, orange), lu sur les lignes existantes."""
    faits = wb["Faits"]
    statut = {}
    for row in faits.iter_rows(min_row=4, values_only=True):
        if row[0]:
            statut.setdefault(str(row[0]), []).append(row[6])
    vue = wb["Vue par entreprise"]
    styles = {}
    for row in vue.iter_rows(min_row=4, max_row=fin(vue)):
        s = statut.get(str(row[0].value), [])
        for k, c in enumerate(row[4:16]):
            if k < len(s) and s[k] not in styles:
                styles[s[k]] = copy.copy(c._style)
    return styles


def main():
    wb = load_workbook(ENTREE)
    nb_avant = fin(wb["Prospects"]) - 3  # 15
    prem = fin(wb["Prospects"]) + 1      # 1re ligne des nouveaux dans Prospects / Vue / Calculs (19)
    der = prem + len(PROSPECTS) - 1      # 28
    sd = wb["Score détaillé"]
    fin_sd = fin(sd) + 14 * len(PROSPECTS)  # 213 + 140 = 353

    # 1. Plages des formules existantes : 18 -> 28 (Prospects, Calculs) et 213 -> 353 (Score détaillé)
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("="):
                    v = re.sub(r"(:\$[A-Z]+\$)213\b", rf"\g<1>{fin_sd}", c.value)
                    v = re.sub(r"(:\$[A-Z]+\$)18\b", rf"\g<1>{der}", v)
                    c.value = v
    journal.append(("", "", "Toutes", f"Plages des formules étendues aux 25 entreprises (lignes 4 à {der}, score détaillé jusqu'à {fin_sd}).", ""))

    style_vue = styles_statut(wb)

    # 2. Calculs
    calc = wb["Calculs"]
    lignes_calc = []
    for i, p in enumerate(PROSPECTS):
        r = prem + i
        lignes_calc.append([p["siren"], p["nom"], p["taille"], p["ca"], p["annee"],
                            p["rn"] if p["rn"] is not None else "n.d.",
                            f'=IF(ISNUMBER(D{r})*ISNUMBER(F{r}),F{r}/D{r},"n.d.")', "n.d.", "n.d.",
                            f'=IF(ISNUMBER(D{r})*ISNUMBER(H{r}),(D{r}/H{r})^(1/(E{r}-I{r}))-1,"n.d.")',
                            p["date_signal"], DATE_CALCUL, f"=L{r}-K{r}",
                            f"=IF(ISNUMBER(D{r}),IF(D{r}<5,3,IF(D{r}<20,6,IF(D{r}<100,9,12))),3)",
                            f"=IF(M{r}<15,8,IF(M{r}<45,6,IF(M{r}<90,4,IF(M{r}<180,2,0))))"])
    assert ajouter(calc, lignes_calc) == list(range(prem, der + 1))

    # 3. Score détaillé (14 lignes par entreprise, dans l'ordre de la Grille)
    grille = [(r[0], r[2], r[3], r[4]) for r in wb["Grille"].iter_rows(min_row=4, max_row=17, values_only=True)]
    lignes_sd = []
    for i, p in enumerate(PROSPECTS):
        rc = prem + i
        age = (DATE_CALCUL - p["date_signal"]).days
        f = p["faits"]
        sources = {  # sous-critère -> fait utilisé comme preuve (index dans CHAMPS)
            0: 1, 1: 2, 2: 0, 3: 4, 4: 3, 5: 5, 6: 6, 7: 4, 8: 2, 9: 9, 10: 10, 11: 11, 12: 7, 13: 8}
        for k, (critere, sous, mn, mx) in enumerate(grille):
            pts = p["points"][k]
            if k == 0:
                val, just = f"=Calculs!N{rc}", (f"CA {str(p['ca']).replace('.', ',')} M€ en {p['annee']}." if isinstance(p["ca"], float)
                                                 else "CA non publié : valeur neutre.")
            elif k == 4:
                val, just = f"=Calculs!O{rc}", f"Dernier signal le {p['date_signal']:%d/%m/%Y}, il y a {age} jours (au {DATE_CALCUL:%d/%m/%Y})."
            else:
                val, just = pts
            fait = f[sources[k]]
            lignes_sd.append([p["siren"], p["nom"], p["taille"], critere, sous, val, mn, mx, just,
                              fait[1], fait[2], fait[3], fait[4]])
    ajouter(sd, lignes_sd)
    # justification de la taille : arrondi lisible
    for row in sd.iter_rows(min_row=fin_sd - 14 * len(PROSPECTS) + 1, max_row=fin_sd):
        if row[4].value == "Taille (CA)" and isinstance(row[8].value, str) and row[8].value.startswith("CA ") and "neutre" not in row[8].value:
            p = next(x for x in PROSPECTS if x["siren"] == row[0].value)
            tranche = "100 M€ ou plus" if p["ca"] >= 100 else "20 à 100 M€" if p["ca"] >= 20 else "5 à 20 M€" if p["ca"] >= 5 else "moins de 5 M€"
            row[8].value = f"CA {p['ca']:,.1f} M€ en {p['annee']} : tranche {tranche}.".replace(",", " ").replace(".", ",")

    # 4. Prospects
    pr = wb["Prospects"]
    lignes_p = []
    for i, p in enumerate(PROSPECTS):
        r = prem + i
        sumifs = lambda crit: (f"=SUMIFS('Score détaillé'!$F$4:$F${fin_sd},'Score détaillé'!$A$4:$A${fin_sd},$A{r},"
                               f"'Score détaillé'!$D$4:$D${fin_sd},\"{crit}\")")
        ca = round(p["ca"], 1) if isinstance(p["ca"], float) else p["ca"]
        lignes_p.append([p["siren"], p["nom"], p["taille"], p["activite"], p["ville"], ca, p["annee"], p["effectif"],
                         f"=SUM(J{r}:N{r})", sumifs("Potentiel commercial"), sumifs("Timing, avant le brief"),
                         sumifs("Dynamique et urgence"), sumifs("Faisabilité"), sumifs("Budget et prix"),
                         f'=IF(J{r}>=20,"Sur-mesure (R&D)",IF(J{r}<12,"Catalogue","Intermédiaire"))',
                         f'=IF(N{r}<4,"Valider le budget arôme","Non")',
                         p["pourquoi"], p["date_signal"], p["source_pourquoi"],
                         "https://annuaire-entreprises.data.gouv.fr/entreprise/" + p["siren"],
                         p["marques"], p["taille_societe"], p["insee"], p["groupe"], p["source_groupe"],
                         f"=VLOOKUP($A{r},Calculs!$A$4:$M${der},13,FALSE)", f'=IF(Z{r}<=122,"Oui","Non")'])
    ajouter(pr, lignes_p)
    for cf in list(pr.conditional_formatting):  # couleurs du score étendues aux nouvelles lignes
        if "I4:I18" in str(cf.sqref):
            for regle in cf.rules:
                pr.conditional_formatting.add(f"I{prem}:I{der}", regle)

    # 5. Vue par entreprise
    vue = wb["Vue par entreprise"]
    rows_v = ajouter(vue, [[p["siren"], p["nom"], p["taille"], f"=VLOOKUP($A{prem + i},Prospects!$A$4:$I${der},9,FALSE)"]
                           + [f[0] for f in p["faits"]] for i, p in enumerate(PROSPECTS)])
    for r, p in zip(rows_v, PROSPECTS):
        for k, fct in enumerate(p["faits"]):
            c = vue.cell(r, 5 + k)
            if fct[1] in style_vue:
                c._style = copy.copy(style_vue[fct[1]])
            if isinstance(fct[4], str) and fct[4].startswith("http"):
                c.hyperlink = fct[4]

    # 6. Faits
    ajouter(wb["Faits"], [[p["siren"], p["nom"], p["taille"], crit, champ, *p["faits"][k]]
                          for p in PROSPECTS for k, (crit, champ) in enumerate(CHAMPS)])

    # 7. Actualités, Contacts, Questions
    ajouter(wb["Actualités"], [[p["siren"], p["nom"], p["taille"], str(n), *a]
                               for p in PROSPECTS for n, a in enumerate(p["actualites"], 1)])
    ajouter(wb["Contacts"], [[p["siren"], p["nom"], p["taille"], c[0], c[1], c[2], c[3], c[4], c[5], DATE_CALCUL, c[6]]
                             for p in PROSPECTS for c in p["contacts"]])
    lignes_q = []
    for p in PROSPECTS:
        for n, (q, lien) in enumerate(p["questions"], 1):
            if lien == "manque":
                txt = "Information manquante (feuille Faits)"
            elif lien == "contacts":
                txt = "Interlocuteurs (feuille Contacts)"
            else:
                a = p["actualites"][lien - 1]
                txt = f"Actualité n° {lien} du {a[0]:%d/%m/%Y} ({a[3]})"
            lignes_q.append([p["siren"], p["nom"], p["taille"], n, q, txt])
    ajouter(wb["Questions à poser"], lignes_q)

    # 8. Méthode : détail des additions pour les 25 entreprises
    regenerer_methode(wb, prem, der)

    # 9. Lisez-moi, Limites, Journal
    finitions(wb, der)
    wb.save(SORTIE)
    print(f"Écrit : {SORTIE.relative_to(RACINE)} ({nb_avant} + {len(PROSPECTS)} entreprises)")
    print("À faire : ouvrir le fichier dans Excel et l'enregistrer une fois (calcul des formules).")


def points_calcules(wb):
    """Points de chaque sous-critère, formules Taille et Fraîcheur évaluées comme dans Excel."""
    calc = {}
    for r in wb["Calculs"].iter_rows(min_row=4):
        if not r[0].value:
            continue
        ca, k, l = r[3].value, r[10].value, r[11].value
        taille = (3 if ca < 5 else 6 if ca < 20 else 9 if ca < 100 else 12) if isinstance(ca, (int, float)) else 3
        age = (l - k).days
        calc[r[0].row] = (taille, 8 if age < 15 else 6 if age < 45 else 4 if age < 90 else 2 if age < 180 else 0)
    pts = {}
    for r in wb["Score détaillé"].iter_rows(min_row=4):
        if not r[0].value:
            continue
        v = r[5].value
        if isinstance(v, str) and v.startswith("=Calculs!"):
            v = calc[int(v[10:])][0 if v[9] == "N" else 1]
        pts.setdefault(str(r[0].value), {}).setdefault(r[3].value, []).append(v)
    return pts


ORDRE = [("Potentiel commercial", 30), ("Timing, avant le brief", 25), ("Dynamique et urgence", 20), ("Faisabilité", 15),
         ("Budget et prix", 10)]


def regenerer_methode(wb, prem, der):
    m = wb["Méthode"]
    t = m.tables["T_exemple"]
    pts = points_calcules(wb)
    noms = {str(r[0].value): (r[1].value, r[2].value) for r in wb["Prospects"].iter_rows(min_row=4, max_row=der)}
    debut = int(re.search(r"\d+", t.ref.split(":")[0]).group()) + 1
    dern = fin(m, t)
    detail = lambda s: " ; ".join(f"{c} : {' + '.join(map(str, pts[s][c]))} = {sum(pts[s][c])} / {mx}" for c, mx in ORDRE)
    # lignes existantes (15) : texte recalculé
    par_nom = {nom: s for s, (nom, _) in noms.items()}
    for r in range(debut, dern + 1):
        s = par_nom.get(m.cell(r, 1).value)
        if s:
            m.cell(r, 3).value = detail(s)
    nouveaux = [s for s in noms if s in {p["siren"] for p in PROSPECTS}]
    lignes = []
    for i, s in enumerate(nouveaux):
        r = dern + 1 + i
        lignes.append([noms[s][0], noms[s][1], detail(s),
                       f"=INDEX(Prospects!$I$4:$I${der},MATCH($A{r},Prospects!$B$4:$B${der},0))"])
    ajouter(m, lignes, t=t)
    journal.append(("", "", "Méthode", "Détail des additions recalculé pour les 25 entreprises (le v5 gardait les additions du v4).", ""))
    return pts


def finitions(wb, der):
    pts = points_calcules(wb)
    total = {s: sum(sum(v) for v in c.values()) for s, c in pts.items()}
    for p in PROSPECTS:
        journal.append((p["siren"], p["nom"], "Toutes", f"Nouveau prospect ({p['taille']}) : 12 faits, {len(p['actualites'])} "
                        f"actualité(s), {len(p['contacts'])} contact(s) généraux, 4 questions ; score {total[p['siren']]}/100.",
                        p["source_pourquoi"]))
    lm = wb["Lisez-moi"]
    lm["A1"].value = "Prospects Givaudan - 25 entreprises (version 6, données au 04/12/2026)"
    for row in lm.iter_rows(min_row=4):
        if row[0].value == "Objectif":
            row[1].value = ("25 vraies entreprises du segment Taste & Wellbeing : 8 GE, 8 PME, 9 TPE (15 de la version 4, "
                            "corrigées en version 5, et 10 nouvelles en version 6).")
    ajouter(lm, [("Journal v6", "Les 10 entreprises ajoutées en version 6, avec la source de leur signal.")])
    lim = wb["Limites"]
    for row in lim.iter_rows(min_row=4):
        if row[0].value == "Périmètre":
            row[1].value = ("25 entreprises : 8 GE, 8 PME, 9 TPE. Les Maîtres Laitiers du Cotentin ont été retirés "
                            "(aucun besoin aromatique visible) et remplacés par Bel. 10 entreprises ajoutées le 04/12/2026.")
    ajouter(lim, LIMITES)  # textes propres aux entreprises : dans le fichier de données (non versionné)
    ws = wb.create_sheet("Journal v6", 2)
    ws["A1"] = "Journal de la version 6 (04/12/2026) : 10 entreprises ajoutées"
    ws["A1"].font = copy.copy(wb["Prospects"]["A1"].font)
    for j, titre in enumerate(["SIREN", "Entreprise", "Feuille", "Modification", "Source"], 1):
        ws.cell(3, j, titre)._style = copy.copy(wb["Prospects"]["A3"]._style)
    for i, ligne in enumerate(journal, 4):
        for j, v in enumerate(ligne, 1):
            c = ws.cell(i, j, v)
            c._style = copy.copy(wb["Prospects"]["E4"]._style)
            if isinstance(v, str) and v.startswith("http"):
                c.hyperlink = v
    for col, w in zip("ABCDE", (12, 34, 14, 100, 70)):
        ws.column_dimensions[col].width = w
    t = Table(displayName="T_journal_v6", ref=f"A3:E{3 + len(journal)}")
    t.tableStyleInfo = copy.copy(wb["Prospects"].tables["T_prospects"].tableStyleInfo)
    ws.add_table(t)


if __name__ == "__main__":
    main()
