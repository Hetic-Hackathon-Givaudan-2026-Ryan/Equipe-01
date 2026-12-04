"""Export des prospects réels au format de données de l'équipe (schéma d'Abanoub,
givaudan_prospects_mock_v1.csv), pour l'algorithme de scoring.

Trois fichiers dans data/exports/ :
  prospects_reels.csv   une ligne par entreprise : les colonnes du schéma d'Abanoub, dans le même
                        ordre, puis des colonnes complémentaires préfixées de la même façon
  signaux.csv           une ligne par signal (une entreprise peut en avoir zéro ou plusieurs)
  DATA_REPORT_reel.md   rapport de qualité (pandas) et empreintes SHA-256 des deux fichiers

Données réelles et publiques uniquement : registre officiel (INSEE), BODACC, presse.
Aucune donnée personnelle : pas de nom de contact, pas de profil LinkedIn.
Les colonnes Scoring.* sont laissées vides : le score est calculé par l'algorithme de l'équipe.
"""

import hashlib
import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from veille import decouverte, referentiel
from veille.sources import mentionne
from veille.config import ENTREPRISES_PATH

DOSSIER = ENTREPRISES_PATH.parent.parent / "data" / "exports"

# Schéma d'Abanoub (même ordre, mêmes noms)
COLONNES_SCHEMA = [
    "Identification.Company_ID", "Identification.Nom", "Identification.Statut", "Identification.Site_web",
    "Identification.Pays", "Identification.Adresse", "Identification.Identifiant_legal",
    "Activite.Secteur", "Activite.Description", "Activite.Produits", "Activite.Marches",
    "Economie.Chiffre_daffaires_M_EUR", "Economie.Effectifs", "Economie.Croissance_annuelle_pct",
    "Economie.Implantation", "Innovation.Nouveaux_produits", "Innovation.R_et_D_actif",
    "Innovation.Brevets_deposes", "Signaux.Actualites", "Signaux.Recrutements_recents",
    "Signaux.Date_du_signal", "Contacts.Nom", "Contacts.Fonction", "Contacts.Profil_LinkedIn",
    "Contacts.Email", "Sources.Source_ID", "Sources.URL", "Sources.Date_publication",
    "Sources.Date_collecte", "Sources.Fiabilite", "Qualification.Est_synthetique",
    "Qualification.Informations_manquantes", "Scoring.Adequation_Givaudan_40", "Scoring.Taille_potentiel_15",
    "Scoring.Innovation_15", "Scoring.Signaux_detectes_20", "Scoring.Date_recente_10",
    "Scoring.Score_Global_100",
]

# Colonnes complémentaires (données réelles absentes du schéma fictif)
COLONNES_EN_PLUS = [
    "Identification.Ville", "Identification.Departement", "Identification.Region",
    "Activite.Code_NAF", "Activite.Segment", "Activite.Categorie_Givaudan",
    "Economie.Categorie_INSEE", "Economie.Tranche_effectif", "Economie.Annee_CA",
    "Economie.Resultat_net_M_EUR", "Signaux.Nombre", "Signaux.Canaux", "Signaux.Categories",
    "Signaux.Dernier_signal_categorie", "Qualification.Activite_concurrent", "Qualification.Alerte",
    "Economie.Taille_entreprise",
]

# Tranche INSEE -> borne basse de l'effectif (le schéma attend un nombre)
EFFECTIF_MIN = {"01": 1, "02": 3, "03": 6, "11": 10, "12": 20, "21": 50, "22": 100, "31": 200, "32": 250, "41": 500,
                "42": 1000, "51": 2000, "52": 5000, "53": 10000}

FIABILITE = {"registre": "Haute (Officiel)", "annonces": "Haute (Officiel)",
             "presse": "Moyenne (Presse)", "emploi": "Haute (Officiel)"}


def concurrents() -> dict[str, list[str]]:
    return decouverte.reglages().get("concurrents_a_signaler", {}).get("noms", {})


def concurrents_cites(texte: str, nom_entreprise: str, liste: dict[str, list[str]]) -> list[str]:
    """Concurrents de Givaudan cités dans un texte (sauf si c'est l'entreprise elle-même)."""
    return [nom for nom, variantes in liste.items()
            if mentionne(texte, variantes) and not mentionne(nom_entreprise, variantes)]


def _plus_recent(signaux: list[dict], canal: str | None = None) -> dict | None:
    choix = [s for s in signaux if s.get("date") and (canal is None or s.get("canal") == canal)]
    return max(choix, key=lambda s: s["date"]) if choix else None


def ligne_prospect(c: dict, liste_concurrents: dict | None = None) -> dict:
    signaux = c["sources"]
    activite = []
    for s in signaux:
        for nom in concurrents_cites(s.get("titre", ""), c["nom"], liste_concurrents or {}):
            activite.append(f"Activité avec concurrent {nom} détectée : {s.get('titre')} "
                            f"({s.get('media') or s.get('canal')}, {s.get('date')})")
    dernier = _plus_recent(signaux)
    recrutements = [s for s in signaux if s.get("type_signal") == "recrutement" or s.get("canal") == "emploi"]
    emploi = max(recrutements, key=lambda s: s.get("date") or "") if recrutements else None
    lancements = sorted((s for s in signaux if s.get("type_signal") in ("lancement_produit", "innovation")),
                        key=lambda s: s.get("date") or "", reverse=True)
    rd = any(s.get("type_signal") in ("innovation", "reformulation") or
             (s.get("type_signal") == "recrutement" and any(m in s.get("titre", "").lower()
              for m in ("r&d", "recherche", "aromatic", "formulat", "innovation", "technolog")))
             for s in signaux)
    siren = c.get("siren") or ""
    annuaire = f"https://annuaire-entreprises.data.gouv.fr/entreprise/{siren}"
    tranche = c.get("tranche") or ""
    l = {
        "Identification.Company_ID": siren,
        "Identification.Nom": c["nom"],
        "Identification.Statut": "Prospect",
        "Identification.Site_web": "",
        "Identification.Pays": "France",
        "Identification.Adresse": c.get("adresse") or "",
        "Identification.Identifiant_legal": f"SIREN {siren}" if siren else "",
        "Activite.Secteur": c.get("secteur") or "",
        "Activite.Description": (f"{c['secteur']} (NAF {c['naf']}), catégorie Givaudan {c.get('categorie') or '?'}"
                                 if c.get("secteur") else ""),
        "Activite.Produits": "",
        "Activite.Marches": "",
        "Economie.Chiffre_daffaires_M_EUR": round(c["ca"] / 1e6, 1) if c.get("ca") else None,
        "Economie.Effectifs": EFFECTIF_MIN.get(tranche),
        "Economie.Croissance_annuelle_pct": (round(c["croissance_ca"] * 100, 1)
                                             if c.get("croissance_ca") is not None else None),
        "Economie.Implantation": (f"{c['nb_etablissements']} établissement(s) ouvert(s) en France"
                                  if c.get("nb_etablissements") else ""),
        "Innovation.Nouveaux_produits": " | ".join(s["titre"] for s in lancements[:3]),
        "Innovation.R_et_D_actif": "Oui" if rd else "",
        "Innovation.Brevets_deposes": None,
        "Signaux.Actualites": dernier["titre"] if dernier else "",
        "Signaux.Recrutements_recents": emploi["titre"] if emploi else "",
        "Signaux.Date_du_signal": dernier["date"] if dernier else "",
        "Contacts.Nom": "", "Contacts.Fonction": "", "Contacts.Profil_LinkedIn": "", "Contacts.Email": "",
        "Sources.Source_ID": f"SRC-{siren}" if siren else "",
        "Sources.URL": dernier["url"] if dernier else annuaire,
        "Sources.Date_publication": dernier["date"] if dernier else "",
        "Sources.Date_collecte": (c.get("maj_le") or "")[:10],
        "Sources.Fiabilite": FIABILITE.get(dernier["canal"], "Moyenne (Presse)") if dernier else "Haute (Officiel)",
        "Qualification.Est_synthetique": False,
        "Identification.Ville": c.get("ville") or "",
        "Identification.Departement": c.get("departement") or "",
        "Identification.Region": c.get("region") or "",
        "Activite.Code_NAF": c.get("naf") or "",
        "Activite.Segment": c.get("segment") or "",
        "Activite.Categorie_Givaudan": c.get("categorie") or "",
        "Economie.Categorie_INSEE": c.get("categorie_entreprise") or "",
        "Economie.Tranche_effectif": c.get("taille") or "",
        "Economie.Annee_CA": c.get("annee_ca"),
        "Economie.Resultat_net_M_EUR": (round(c["resultat_net"] / 1e6, 2)
                                        if c.get("resultat_net") is not None else None),
        "Signaux.Nombre": len(signaux),
        "Signaux.Canaux": ", ".join(c.get("sources_canaux") or []),
        "Signaux.Categories": ", ".join(sorted({s["categorie"] for s in signaux if s.get("categorie")})),
        "Signaux.Dernier_signal_categorie": (dernier or {}).get("categorie", ""),
        "Qualification.Activite_concurrent": " | ".join(dict.fromkeys(activite)),
        "Qualification.Alerte": "; ".join(sorted({f"{s.get('resume') or s.get('titre')} ({s.get('date')})"
                                                   for s in signaux if s.get("type_signal") == "risque"})),
        # L'INSEE range les TPE dans « PME » : on les distingue par l'effectif (moins de 10 salariés).
        # Une petite société d'un groupe (classée ETI ou GE par l'INSEE) garde la taille de son groupe.
        "Economie.Taille_entreprise": ("TPE" if c.get("tranche") in ("01", "02", "03")
                                       and c.get("categorie_entreprise") in ("PME", None, "")
                                       else c.get("categorie_entreprise") or ""),
    }
    manquantes = [nom for nom, cle in (
        ("site web", "Identification.Site_web"), ("adresse", "Identification.Adresse"),
        ("chiffre d'affaires", "Economie.Chiffre_daffaires_M_EUR"),
        ("croissance", "Economie.Croissance_annuelle_pct"), ("effectif", "Economie.Effectifs"),
        ("signal", "Signaux.Actualites"), ("produits", "Activite.Produits"), ("marchés", "Activite.Marches"),
        ("brevets", "Innovation.Brevets_deposes"), ("contact", "Contacts.Email"),
    ) if l[cle] in ("", None)]
    l["Qualification.Informations_manquantes"] = ", ".join(manquantes) or "Aucune"
    for col in COLONNES_SCHEMA:
        l.setdefault(col, None)  # Scoring.* vides
    return l


COLONNES_SIGNAUX = ["Company_ID", "Nom", "Date", "Categorie", "Force", "Type_signal", "Polarite", "Canal",
                    "Media", "Titre", "Resume", "Opportunite_Givaudan", "Concurrent_cite", "URL", "Fiabilite", "Methode"]


def lignes_signaux(c: dict, liste_concurrents: dict | None = None) -> list[dict]:
    return [{
        "Concurrent_cite": ", ".join(concurrents_cites(s.get("titre", ""), c["nom"], liste_concurrents or {})),
        "Company_ID": c.get("siren") or "", "Nom": c["nom"], "Date": s.get("date") or "",
        "Categorie": s.get("categorie") or "", "Force": s.get("force") or "", "Type_signal": s.get("type_signal") or "",
        "Polarite": s.get("polarite") or "", "Canal": s.get("canal") or "", "Media": s.get("media") or s.get("type") or "",
        "Titre": s.get("titre") or "", "Resume": s.get("resume") or "",
        "Opportunite_Givaudan": s.get("opportunite_givaudan") or "", "URL": s.get("url") or "",
        "Fiabilite": FIABILITE.get(s.get("canal"), "Moyenne (Presse)"), "Methode": s.get("methode") or "",
    } for s in c["sources"]]


def sha256(chemin: Path) -> str:
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


def rapport(df: pd.DataFrame, sig: pd.DataFrame, fichiers: dict[str, Path]) -> str:
    n = len(df)
    remplissage = (df[COLONNES_SCHEMA + COLONNES_EN_PLUS].replace("", np.nan).notna().mean() * 100).round(0)
    sirens_ok = df["Identification.Company_ID"].map(referentiel.siren_valide)
    doublons = int(df["Identification.Company_ID"].duplicated().sum())
    def repartition(col, k=10):
        vc = df[col].replace("", "inconnu").fillna("inconnu").value_counts().head(k)
        return "\n".join(f"| {i} | {v} | {v / n:.0%} |" for i, v in vc.items())
    ca = pd.to_numeric(df["Economie.Chiffre_daffaires_M_EUR"], errors="coerce")
    lignes = [
        "# Rapport de qualité : prospects réels",
        "",
        f"Généré le {date.today().isoformat()} par `python -m veille exporter`. Données réelles et publiques "
        "(registre officiel INSEE, BODACC, presse spécialisée). `Qualification.Est_synthetique = False`.",
        "",
        "## Volumes",
        "",
        f"- Entreprises : **{n}**",
        f"- Signaux : **{len(sig)}** ({sig['Canal'].value_counts().to_dict() if len(sig) else {}})",
        f"- Signaux par catégorie : {sig['Categorie'].replace('', 'non classé').value_counts().to_dict() if len(sig) else {}}",
        f"- Activité avec un concurrent de Givaudan détectée : **{int((df['Qualification.Activite_concurrent'] != '').sum())}** entreprise(s)",
        f"- Entreprises avec au moins un signal daté : **{int((df['Signaux.Date_du_signal'] != '').sum())}**",
        "",
        "## Contrôles",
        "",
        f"- SIREN valides (clé de Luhn) : **{int(sirens_ok.sum())} / {n}**",
        f"- Doublons d'identifiant : **{doublons}**",
        f"- Chiffre d'affaires publié : **{int(ca.notna().sum())} / {n}** "
        f"(médiane {ca.median():.1f} M€)" if ca.notna().any() else "- Chiffre d'affaires publié : 0",
        "",
        "## Taux de remplissage par colonne",
        "",
        "| Colonne | Rempli |",
        "|---|---|",
        *[f"| `{c}` | {v:.0f} % |" for c, v in remplissage.items() if not c.startswith("Scoring.")],
        "",
        "Les colonnes `Scoring.*` sont vides : le score est calculé par l'algorithme de l'équipe. "
        "Les colonnes `Contacts.*` sont vides par choix (RGPD : aucune donnée personnelle).",
        "",
        "## Répartitions",
        "",
        "| Catégorie INSEE | Entreprises | Part |", "|---|---|---|", repartition("Economie.Categorie_INSEE"), "",
        "| Catégorie Givaudan | Entreprises | Part |", "|---|---|---|", repartition("Activite.Categorie_Givaudan"), "",
        "| Région | Entreprises | Part |", "|---|---|---|", repartition("Identification.Region"), "",
        "## Empreintes SHA-256 (traçabilité)",
        "",
        *[f"- `{nom}` : `{sha256(chemin)}`" for nom, chemin in fichiers.items()],
        "",
    ]
    return "\n".join(lignes)


def exporter(region: str | None = None, dossier: Path = DOSSIER) -> dict:
    """Exporte les candidats non rejetés (nouveaux et validés)."""
    # Seules les entreprises identifiées au registre (SIREN) sont exportées
    candidats = [c for c in decouverte.lister(statut=None, limite=100000, region=region)
                 if c["statut"] != "rejete" and c.get("siren")]
    liste = concurrents()
    df = pd.DataFrame([ligne_prospect(c, liste) for c in candidats], columns=COLONNES_SCHEMA + COLONNES_EN_PLUS)
    for col in ("Economie.Effectifs", "Economie.Annee_CA", "Innovation.Brevets_deposes", "Signaux.Nombre"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")  # entiers, vides si inconnus
    sig = pd.DataFrame([s for c in candidats for s in lignes_signaux(c, liste)], columns=COLONNES_SIGNAUX)
    sig = sig.sort_values(["Company_ID", "Date"], ascending=[True, False])
    dossier.mkdir(parents=True, exist_ok=True)
    fichiers = {"prospects_reels.csv": dossier / "prospects_reels.csv", "signaux.csv": dossier / "signaux.csv"}
    # UTF-8 avec BOM, comme le jeu fictif : les accents s'ouvrent correctement dans Excel
    df.to_csv(fichiers["prospects_reels.csv"], index=False, encoding="utf-8-sig")
    sig.to_csv(fichiers["signaux.csv"], index=False, encoding="utf-8-sig")
    chemin_rapport = dossier / "DATA_REPORT_reel.md"
    chemin_rapport.write_text(rapport(df, sig, fichiers), encoding="utf-8")
    return {"entreprises": len(df), "signaux": len(sig), "dossier": str(dossier),
            "fichiers": [str(p) for p in (*fichiers.values(), chemin_rapport)]}
