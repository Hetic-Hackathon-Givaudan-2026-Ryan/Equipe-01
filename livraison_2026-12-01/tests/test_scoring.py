"""Tests du calcul de score. Lancer : python -m pytest tests -q"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import scoring as S  # noqa: E402

MONDELEZ = "433085149"


def ligne_type(**changements):
    """Une vraie ligne de faits_structures (Mondelez), avec quelques cases modifiées pour le test."""
    ligne = next(l for l in S.lire_csv(S.FAITS) if l["siren"] == MONDELEZ)
    return {**ligne, **changements}


def score(**changements):
    faits, refus = S.controler(ligne_type(**changements))
    return S.scorer(faits), refus


# Lecture
def test_le_siren_garde_ses_9_chiffres():
    assert all(len(l["siren"]) == 9 for l in S.lire_csv(S.FAITS))


def test_le_dictionnaire_donne_les_points_de_la_grille():
    assert S.POINTS["stade_projet"] == {"precoce": 12, "date": 8, "imminent": 4, "lancement_fait": 4, "aucun": 0}
    assert S.POINTS["sante_financiere"]["procedure"] == 0


def test_chaque_sous_critere_a_ses_points():
    noms = [n for liste in S.CRITERES.values() for n in liste]
    assert len(noms) == 14
    assert all(n in S.CALCULS or n in S.POINTS for n in noms)


# Contrôle des valeurs
def test_ca_vide_donne_3_points_et_pas_12():
    s, refus = score(ca_meur="")
    assert s["Justification"].startswith("taille 3 (CA non publié)") and refus == []


def test_virgule_francaise_acceptee():
    faits, refus = S.controler(ligne_type(ca_meur="44,8"))
    assert faits["ca_meur"] == 44.8 and refus == []


def test_texte_dans_un_nombre_refuse():
    faits, refus = S.controler(ligne_type(ca_meur="N/A"))
    assert faits["ca_meur"] is None and refus[0]["colonne"] == "ca_meur"


def test_ca_negatif_refuse_mais_perte_acceptee():
    faits, refus = S.controler(ligne_type(ca_meur="-5", resultat_net_meur="-6.4"))
    assert faits["ca_meur"] is None and faits["resultat_net_meur"] == -6.4
    assert [r["colonne"] for r in refus] == ["ca_meur"]


def test_majuscule_acceptee():
    faits, refus = S.controler(ligne_type(stade_projet="Precoce"))
    assert faits["stade_projet"] == "precoce" and refus == []


def test_valeur_inconnue_remplacee_par_la_valeur_neutre():
    faits, refus = S.controler(ligne_type(rd="beaucoup"))
    assert faits["rd"] == "inconnu" and refus[0]["colonne"] == "rd"


def test_taille_inconnue_signalee_sans_etre_inventee():
    faits, refus = S.controler(ligne_type(taille="ETI"))
    assert faits["taille"] == "ETI" and refus[0]["colonne"] == "taille"


def test_date_au_format_francais_refusee():
    s, refus = score(date_dernier_signal="24/11/2026")
    assert "fraicheur 0" in s["Justification"] and refus[0]["colonne"] == "date_dernier_signal"


def test_date_dans_le_futur_refusee():
    s, refus = score(date_dernier_signal="2027-01-15")
    assert "fraicheur 0" in s["Justification"] and len(refus) == 1


# Règles
def test_paliers_de_la_taille():
    for ca, points in [("4.9", 3), ("5", 6), ("19.9", 6), ("20", 9), ("100", 12)]:
        faits, _ = S.controler(ligne_type(ca_meur=ca))
        assert S.taille(faits)[0] == points, ca


def test_paliers_de_la_fraicheur():
    for jour, points in [("2026-11-17", 8), ("2026-11-16", 6), ("2026-10-18", 6), ("2026-10-17", 4), ("2026-06-05", 2), ("2026-06-04", 0)]:
        faits, _ = S.controler(ligne_type(date_dernier_signal=jour))
        assert S.fraicheur(faits)[0] == points, jour


def test_levee_de_fonds_vaut_8_meme_si_croissance_negative():
    faits, _ = S.controler(ligne_type(levee_de_fonds="oui", croissance_pct="-20"))
    assert S.croissance(faits)[0] == 8


def test_volume_plafonne_a_10():
    faits, _ = S.controler(ligne_type(nouvelles_gammes_12m="5", nouveau_pays="oui"))
    assert S.volume(faits)[0] == 10


def test_score_maximum_100():
    s, _ = score(ca_meur="500", nouvelles_gammes_12m="3", nouveau_pays="oui", niveau_naf="coeur",
                 stade_projet="precoce", date_dernier_signal="2026-11-30", fournisseur_aromes="aucun",
                 levee_de_fonds="oui", urgence="sous_3_mois", conquete="nouveau_pays", besoin_aromatique="explicite",
                 reglementation="levier", rd="interne", positionnement_prix="premium", sante_financiere="levee")
    assert s["Score_Global_100"] == 100 and s["Priorite"] == "Appeler cette semaine"


def test_priorite():
    assert S.priorite(80, 120) == "À préparer"      # score haut mais signal trop vieux
    assert S.priorite(75, 10) == "Appeler cette semaine"
    assert S.priorite(39, 10) == "Non prioritaire"


# Résultat sur les vraies données
def test_aucune_valeur_refusee_dans_les_donnees():
    assert all(S.controler(l)[1] == [] for l in S.lire_csv(S.FAITS))


def test_identique_au_classeur():
    scores = [S.scorer(S.controler(l)[0]) for l in S.lire_csv(S.FAITS)]
    assert S.comparer_au_classeur(scores) == []


# Cas trouvés à la relecture du 03/12/2026
def test_date_sans_tirets_refusee():
    faits, refus = S.controler(ligne_type(date_dernier_signal="20261124"))
    assert faits["date_dernier_signal"] is None and len(refus) == 1


def test_date_en_semaines_refusee():
    faits, refus = S.controler(ligne_type(date_dernier_signal="2026-W48-2"))
    assert faits["date_dernier_signal"] is None and len(refus) == 1


def test_nombre_de_gammes_decimal_refuse():
    faits, refus = S.controler(ligne_type(nouvelles_gammes_12m="1.5"))
    assert faits["nouvelles_gammes_12m"] is None and refus[0]["colonne"] == "nouvelles_gammes_12m"


def test_espace_insecable_dans_un_nombre():
    faits, refus = S.controler(ligne_type(ca_meur="1 234,5"))
    assert faits["ca_meur"] == 1234.5 and refus == []


def test_colonne_manquante_donne_un_message_clair():
    ligne = ligne_type()
    del ligne["urgence"]
    try:
        S.controler(ligne)
    except ValueError as e:
        assert "urgence" in str(e)
    else:
        raise AssertionError("une colonne manquante doit arrêter le programme")


def test_les_sous_criteres_du_dictionnaire_ont_tous_des_points():
    for liste in S.CRITERES.values():
        for nom in liste:
            if nom not in S.CALCULS:
                assert all(isinstance(p, int) for p in S.POINTS[nom].values()), nom
