CREATE TABLE prospects(rang INTEGER, rang_commercial INTEGER, siren TEXT PRIMARY KEY, nom TEXT NOT NULL, nom_officiel TEXT, groupe TEXT, taille_groupe INTEGER, tete_de_groupe INTEGER,
 statut TEXT CHECK(statut IN ('PROSPECT','A_VERIFIER','A_TRANCHER_PRODUCT')), concurrent TEXT, niveau_concurrence TEXT, note_fiche_concurrent TEXT,
 ville TEXT, departement TEXT, naf TEXT, naf_libelle TEXT, naf_categorie TEXT, categorie_entreprise TEXT, tranche_effectif TEXT, annee_creation INTEGER,
 ca_meur REAL, ca_annee INTEGER, ca_source TEXT, ca_estime INTEGER, resultat_net_meur REAL, marge_nette_pct REAL, finances_annee INTEGER,
 est_bio INTEGER, nb_signaux_innovation INTEGER, nb_evenements_12m INTEGER, nb_evenements_montant INTEGER, montant_publie_meur REAL,
 c1_potentiel_30 REAL, c2_budget_20 REAL, c3_timing_20 REAL, c4_faisabilite_15 REAL, c5_dynamique_15 REAL, score_givaudan_100 REAL,
 c2_source TEXT, c4_regle TEXT, fiabilite TEXT, couverture_criteres TEXT, pourquoi TEXT, score_v7_100 REAL, fit_35 INTEGER, taille_15 INTEGER, innovation_10 INTEGER, opportunite_30 REAL,
 site_web TEXT, url_fiche_officielle TEXT, url_source_evenement TEXT, url_source_innovation TEXT, source_evenement_trouvee INTEGER, date_evenement_verifiee REAL,
 procedure_collective_recente TEXT, controle_qualite TEXT, date_extraction TEXT);
CREATE TABLE exclus(siren TEXT PRIMARY KEY, nom TEXT, motif_exclusion TEXT);
CREATE TABLE journal(version TEXT, siren TEXT, nom TEXT, champ TEXT, avant TEXT, apres TEXT, source TEXT);
CREATE TABLE criteres(critere TEXT, points_max INTEGER, formule TEXT, donnees TEXT);
CREATE INDEX ix_score ON prospects(score_givaudan_100 DESC);
