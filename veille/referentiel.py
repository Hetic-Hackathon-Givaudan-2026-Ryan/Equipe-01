"""Référentiels et calculs sur les données du registre officiel.

- Régions françaises (code INSEE -> nom), pour le filtre par territoire.
- Catégorie d'entreprise INSEE (PME, ETI, GE).
- Chiffre d'affaires publié et croissance annuelle moyenne (numpy).

La catégorie Givaudan de chaque code NAF (Beverages, Dairy…, mêmes libellés que le
service de prospection du front) est réglée dans decouverte.json, champ « categorie ».
"""

import numpy as np

# Code région INSEE (découpage 2016) -> nom
REGIONS = {
    "01": "Guadeloupe", "02": "Martinique", "03": "Guyane", "04": "La Réunion", "06": "Mayotte",
    "11": "Île-de-France", "24": "Centre-Val de Loire", "27": "Bourgogne-Franche-Comté",
    "28": "Normandie", "32": "Hauts-de-France", "44": "Grand Est", "52": "Pays de la Loire",
    "53": "Bretagne", "75": "Nouvelle-Aquitaine", "76": "Occitanie", "84": "Auvergne-Rhône-Alpes",
    "93": "Provence-Alpes-Côte d'Azur", "94": "Corse",
}

CATEGORIES_ENTREPRISE = {
    "PME": "PME (moins de 250 salariés)",
    "ETI": "ETI (250 à 4 999 salariés)",
    "GE": "Grande entreprise (5 000 salariés et plus)",
}


def code_region(valeur: str | None) -> str | None:
    """Accepte un code (« 11 ») ou un nom (« Île-de-France », « ile de france »)."""
    if not valeur:
        return None
    v = str(valeur).strip()
    if v in REGIONS:
        return v
    from veille.sources import normaliser
    cible = normaliser(v)
    return next((c for c, nom in REGIONS.items() if normaliser(nom) == cible), None)


def finances_propres(finances: dict | None) -> dict[int, float]:
    """{année: chiffre d'affaires} pour les années où un CA positif est publié."""
    propres = {}
    for annee, valeurs in (finances or {}).items():
        ca = (valeurs or {}).get("ca")
        if str(annee).isdigit() and isinstance(ca, (int, float)) and ca > 0:
            propres[int(annee)] = float(ca)
    return dict(sorted(propres.items()))


def croissance_ca(finances: dict | None) -> dict:
    """Dernier CA publié et croissance annuelle moyenne (TCAM) sur les années disponibles.

    TCAM = (CA dernière année / CA première année) ^ (1 / nombre d'années) - 1.
    Il faut au moins deux années publiées ; sinon la croissance vaut None (donnée absente,
    pas zéro)."""
    ca = finances_propres(finances)
    if not ca:
        return {"ca": None, "annee_ca": None, "croissance_ca": None, "annees_ca": 0}
    annees = np.array(list(ca.keys()))
    valeurs = np.array(list(ca.values()))
    resultat = {"ca": float(valeurs[-1]), "annee_ca": int(annees[-1]), "croissance_ca": None,
                "annees_ca": int(len(annees))}
    ecart = annees[-1] - annees[0]
    if len(annees) >= 2 and ecart > 0:
        resultat["croissance_ca"] = round(float(np.power(valeurs[-1] / valeurs[0], 1 / ecart) - 1), 4)
    return resultat


def resultat_net(finances: dict | None) -> float | None:
    """Résultat net de la dernière année publiée (None si absent)."""
    annees = sorted((int(a), v) for a, v in (finances or {}).items() if str(a).isdigit() and v)
    for _, valeurs in reversed(annees):
        rn = valeurs.get("resultat_net")
        if isinstance(rn, (int, float)):
            return float(rn)
    return None


def siren_valide(siren: str | None) -> bool:
    """Clé de contrôle du SIREN (algorithme de Luhn). Détecte les erreurs de saisie."""
    s = str(siren or "")
    if len(s) != 9 or not s.isdigit():
        return False
    total = 0
    for i, chiffre in enumerate(reversed(s)):
        n = int(chiffre) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0 or s.startswith("356000000")  # La Poste : exception connue
