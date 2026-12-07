"""Score Givaudan (sur 100) de chaque prospect.

Entrées : data/faits_structures.csv     une ligne par entreprise, faits codés
          data/dictionnaire_donnees.csv  valeurs autorisées et points de chaque valeur
Sorties : output/v2/prospects_scores.csv score, détail, priorité
          output/v2/a_verifier.csv       valeurs refusées, à corriger par l'équipe Data
Le score doit être identique à celui du classeur Excel, sinon le programme s'arrête en erreur.

Lancer : python src/scoring.py
"""
import csv
import re
import sys
from datetime import date
from pathlib import Path

DATE_CALCUL = date(2026, 12, 1)  # "aujourd'hui" pour calculer l'âge des signaux
RACINE = Path(__file__).resolve().parents[1]
FAITS = RACINE / "data" / "faits_structures.csv"
DICTIONNAIRE = RACINE / "data" / "dictionnaire_donnees.csv"
CLASSEUR = RACINE / "output" / "v2" / "csv" / "prospects.csv"
SORTIE = RACINE / "output" / "v2" / "prospects_scores.csv"
A_VERIFIER = RACINE / "output" / "v2" / "a_verifier.csv"

# Les 5 critères et leurs 14 sous-critères, dans l'ordre de la feuille Grille.
CRITERES = {
    "Potentiel": ["taille", "volume", "niveau_naf"],  # 30 points
    "Timing": ["stade_projet", "fraicheur", "fournisseur_aromes"],  # 25
    "Dynamique": ["croissance", "urgence", "conquete"],  # 20
    "Faisabilite": ["besoin_aromatique", "reglementation", "rd"],  # 15
    "Budget": ["positionnement_prix", "sante_financiere"],  # 10
}

# Colonnes chiffrées : (minimum, maximum) acceptés. None = pas de limite.
LIMITES = {
    "ca_meur": (0, None),
    "resultat_net_meur": (None, None),  # négatif = perte, c'est permis
    "croissance_pct": (-100, None),
    "nouvelles_gammes_12m": (0, 20),
}


def lire_csv(chemin):
    """Toutes les valeurs restent du texte ; une case vide vaut ""."""
    with open(chemin, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def lire_dictionnaire():
    """Renvoie la liste des colonnes de faits_structures et, pour les colonnes à choix,
    {colonne: {valeur: points}} (points à None quand la valeur ne rapporte rien à elle seule)."""
    colonnes, points = [], {}
    for ligne in lire_csv(DICTIONNAIRE):
        if ligne["fichier"] != "faits_structures":
            continue
        if ligne["colonne"] not in colonnes:
            colonnes.append(ligne["colonne"])
        if ligne["type"] == "choix":
            p = int(ligne["points"]) if ligne["points"] else None
            points.setdefault(ligne["colonne"], {})[ligne["valeur"]] = p
    return colonnes, points


COLONNES, POINTS = lire_dictionnaire()


def valeur_prudente(colonne):
    """Valeur retenue quand la case est fausse : "inconnu" (neutre), sinon "non", sinon celle qui rapporte
    le moins. Pour une colonne sans points (la taille), on ne remplace rien : la case reste telle quelle."""
    valeurs = POINTS[colonne]
    for v in ("inconnu", "non"):
        if v in valeurs:
            return v
    if all(p is None for p in valeurs.values()):
        return None
    return min(valeurs, key=valeurs.get)


def controler(ligne):
    """Renvoie les faits propres et la liste des valeurs refusées.
    Les nombres deviennent des float (None si vide), la date devient une date (None si fausse)."""
    manquantes = [c for c in COLONNES if c not in ligne]
    if manquantes:
        raise ValueError(f"colonne(s) absente(s) de faits_structures.csv : {', '.join(manquantes)}")
    faits, refus = dict(ligne), []

    def refuser(colonne, raison):
        refus.append({"siren": ligne["siren"], "nom": ligne["nom"], "colonne": colonne,
                      "valeur": ligne[colonne], "raison": raison})

    if not re.fullmatch(r"[0-9]{9}", ligne["siren"]):
        refuser("siren", "le SIREN doit compter 9 chiffres")

    for colonne, valeurs in POINTS.items():
        bonne_ecriture = {v.lower(): v for v in valeurs}  # "Precoce" est lu comme "precoce"
        valeur = bonne_ecriture.get(ligne[colonne].strip().lower())
        if valeur is None:
            remplacement = valeur_prudente(colonne)
            refuser(colonne, f"valeur absente du dictionnaire, remplacée par {remplacement}" if remplacement
                    else "valeur absente du dictionnaire")
            valeur = remplacement or ligne[colonne]
        faits[colonne] = valeur

    for colonne, (mini, maxi) in LIMITES.items():
        # "1 234,5" devient "1234.5" (espaces normaux ou insécables, virgule française)
        texte = ligne[colonne].replace(" ", "").replace("\u00a0", "").replace("\u202f", "").replace(",", ".")
        faits[colonne] = None
        if texte == "":
            continue  # non publié : valeur neutre
        try:
            nombre = float(texte)
        except ValueError:
            refuser(colonne, "ce n'est pas un nombre, valeur neutre retenue")
            continue
        if (mini is not None and nombre < mini) or (maxi is not None and nombre > maxi):
            refuser(colonne, "valeur hors limites, valeur neutre retenue")
            continue
        if colonne == "nouvelles_gammes_12m" and not nombre.is_integer():
            refuser(colonne, "un nombre de gammes doit être entier, valeur neutre retenue")
            continue
        faits[colonne] = nombre

    # Seul AAAA-MM-JJ est accepté : 03/12/2026 peut vouloir dire 3 décembre ou 12 mars.
    # Le test du format vient avant fromisoformat, qui accepte aussi 20261124 ou 2026-W48-2.
    texte = ligne["date_dernier_signal"].strip()
    faits["date_dernier_signal"] = None
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", texte):
        refuser("date_dernier_signal", "date absente ou pas au format AAAA-MM-JJ, fraîcheur à 0")
        return faits, refus
    try:
        jour = date.fromisoformat(texte)
    except ValueError:  # ex. 2026-02-30
        refuser("date_dernier_signal", "date impossible, fraîcheur à 0")
        return faits, refus
    if jour > DATE_CALCUL:
        refuser("date_dernier_signal", "date dans le futur, fraîcheur à 0")
    else:
        faits["date_dernier_signal"] = jour
    return faits, refus


# Les 4 sous-critères calculés. Les 10 autres lisent leurs points dans le dictionnaire.
# Chaque fonction renvoie (points, détail lisible).

def taille(f):
    ca = f["ca_meur"]
    if ca is None:  # tester le vide avant de comparer
        return 3, "CA non publié"
    return (3 if ca < 5 else 6 if ca < 20 else 9 if ca < 100 else 12), f"CA {ca:g} M€"


def volume(f):
    gammes = int(f["nouvelles_gammes_12m"] or 0)
    pays = f["nouveau_pays"] == "oui"
    return min(3 + 3 * gammes + 3 * pays, 10), f"{gammes} gamme(s), nouveau pays : {f['nouveau_pays']}"


def fraicheur(f):
    if f["date_dernier_signal"] is None:
        return 0, "date à vérifier"
    age = (DATE_CALCUL - f["date_dernier_signal"]).days
    return (8 if age < 15 else 6 if age < 45 else 4 if age < 90 else 2 if age < 180 else 0), f"{age} jours"


def croissance(f):
    if f["levee_de_fonds"] == "oui":
        return 8, "levée de fonds"
    c = f["croissance_pct"]
    if c is None:
        return 4, "inconnue"
    return (8 if c >= 10 else 6 if c >= 5 else 3 if c >= 0 else 0), f"{c:g} %"


CALCULS = {"taille": taille, "volume": volume, "fraicheur": fraicheur, "croissance": croissance}


def sous_critere(nom, f):
    if nom in CALCULS:
        return CALCULS[nom](f)
    return POINTS[nom][f[nom]], f[nom]


def priorite(total, age):
    if total >= 75 and age is not None and age < 90:
        return "Appeler cette semaine"
    if total >= 60:
        return "À préparer"
    if total >= 40:
        return "À surveiller"
    return "Non prioritaire"


def scorer(f):
    """Une ligne du fichier de sortie pour une entreprise."""
    notes, detail = {}, []
    for critere, noms in CRITERES.items():
        notes[critere] = 0
        for nom in noms:
            points, texte = sous_critere(nom, f)
            notes[critere] += points
            detail.append(f"{nom} {points} ({texte})")
    total = sum(notes.values())
    age = (DATE_CALCUL - f["date_dernier_signal"]).days if f["date_dernier_signal"] else None
    inconnus = [f["ca_meur"] is None, f["croissance_pct"] is None] + [
        f[c] == "inconnu" for c in ("fournisseur_aromes", "reglementation", "rd", "positionnement_prix", "sante_financiere")]
    potentiel = notes["Potentiel"]
    return {
        "Company_ID": f["siren"], "Nom": f["nom"], "Taille": f["taille"],
        "Score_Global_100": total, "Potentiel_30": potentiel, "Timing_25": notes["Timing"],
        "Dynamique_20": notes["Dynamique"], "Faisabilite_15": notes["Faisabilite"], "Budget_10": notes["Budget"],
        "Priorite": priorite(total, age),
        "Confiance_pct": round(100 * (14 - sum(inconnus)) / 14),
        "Type_projet": "Sur-mesure (R&D)" if potentiel >= 20 else "Catalogue" if potentiel < 12 else "Intermédiaire",
        "Alerte_budget": "Oui" if notes["Budget"] < 4 else "Non",
        "Date_dernier_signal": f["date_dernier_signal"].isoformat() if f["date_dernier_signal"] else "",
        "Justification": " | ".join(detail),
    }


def comparer_au_classeur(scores):
    """Liste des écarts entre ce programme et le classeur Excel (vide si tout est identique)."""
    classeur = {l["SIREN"]: l for l in lire_csv(CLASSEUR)}
    colonnes = [("Score_Global_100", "Score /100"), ("Potentiel_30", "Potentiel /30"), ("Timing_25", "Timing /25"),
                ("Dynamique_20", "Dynamique /20"), ("Faisabilite_15", "Faisabilité /15"), ("Budget_10", "Budget /10"),
                ("Type_projet", "Type de projet"), ("Alerte_budget", "Alerte budget")]
    ecarts = []
    for s in scores:
        ligne = classeur.get(s["Company_ID"])
        if ligne is None:
            ecarts.append(f"{s['Nom']} : absent du classeur")
            continue
        for col_python, col_excel in colonnes:
            if str(s[col_python]) != ligne[col_excel]:
                ecarts.append(f"{s['Nom']} : {col_excel} = {ligne[col_excel]} dans Excel, {s[col_python]} ici")
    return ecarts


def ecrire_csv(chemin, lignes, colonnes):
    with open(chemin, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=colonnes)
        w.writeheader()
        w.writerows(lignes)


def main():
    scores, refus = [], []
    for ligne in lire_csv(FAITS):
        faits, r = controler(ligne)
        refus += r
        scores.append(scorer(faits))
    # À score égal : signal le plus récent d'abord, puis confiance la plus haute.
    scores.sort(key=lambda s: (s["Score_Global_100"], s["Date_dernier_signal"], s["Confiance_pct"]), reverse=True)

    if not scores:
        print(f"Aucune entreprise dans {FAITS.name}.")
        return 1
    ecrire_csv(SORTIE, scores, list(scores[0]))
    ecrire_csv(A_VERIFIER, refus, ["siren", "nom", "colonne", "valeur", "raison"])
    for s in scores:
        print(f"{s['Score_Global_100']:>3}  {s['Taille']:<3}  {s['Nom'][:34]:<34}  {s['Priorite']}")
    print(f"\n{len(refus)} valeur(s) refusée(s), détail dans {A_VERIFIER.name}")

    ecarts = comparer_au_classeur(scores)
    if ecarts:
        print("ÉCART AVEC LE CLASSEUR :", *ecarts, sep="\n  ")
        return 1  # code d'erreur : le fichier ne doit pas partir vers Neon
    print(f"Contrôle : scores identiques au classeur pour les {len(scores)} entreprises.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
