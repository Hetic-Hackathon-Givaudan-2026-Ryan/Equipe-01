# Rapport de qualité : prospects réels

Généré le 2026-12-01 par `python -m veille exporter`. Données réelles et publiques (registre officiel INSEE, BODACC, presse spécialisée). `Qualification.Est_synthetique = False`.

## Volumes

- Entreprises : **299**
- Signaux : **256** ({'annonces': 242, 'presse': 14})
- Signaux par catégorie : {'Changement de direction ou de structure': 177, 'Rachat / cession': 52, 'Risque (difficulté, procédure)': 18, 'Investissement / levée de fonds': 4, 'Lancement / innovation': 3, 'non classé': 1, 'Expansion / nouvel établissement': 1}
- Activité avec un concurrent de Givaudan détectée : **2** entreprise(s)
- Entreprises avec au moins un signal daté : **144**

## Contrôles

- SIREN valides (clé de Luhn) : **299 / 299**
- Doublons d'identifiant : **0**
- Chiffre d'affaires publié : **245 / 299** (médiane 58.9 M€)

## Taux de remplissage par colonne

| Colonne | Rempli |
|---|---|
| `Identification.Company_ID` | 100 % |
| `Identification.Nom` | 100 % |
| `Identification.Statut` | 100 % |
| `Identification.Site_web` | 0 % |
| `Identification.Pays` | 100 % |
| `Identification.Adresse` | 0 % |
| `Identification.Identifiant_legal` | 100 % |
| `Activite.Secteur` | 100 % |
| `Activite.Description` | 100 % |
| `Activite.Produits` | 0 % |
| `Activite.Marches` | 0 % |
| `Economie.Chiffre_daffaires_M_EUR` | 82 % |
| `Economie.Effectifs` | 100 % |
| `Economie.Croissance_annuelle_pct` | 0 % |
| `Economie.Implantation` | 0 % |
| `Innovation.Nouveaux_produits` | 1 % |
| `Innovation.R_et_D_actif` | 1 % |
| `Innovation.Brevets_deposes` | 0 % |
| `Signaux.Actualites` | 48 % |
| `Signaux.Recrutements_recents` | 0 % |
| `Signaux.Date_du_signal` | 48 % |
| `Contacts.Nom` | 0 % |
| `Contacts.Fonction` | 0 % |
| `Contacts.Profil_LinkedIn` | 0 % |
| `Contacts.Email` | 0 % |
| `Sources.Source_ID` | 100 % |
| `Sources.URL` | 100 % |
| `Sources.Date_publication` | 48 % |
| `Sources.Date_collecte` | 100 % |
| `Sources.Fiabilite` | 100 % |
| `Qualification.Est_synthetique` | 100 % |
| `Qualification.Informations_manquantes` | 100 % |
| `Identification.Ville` | 100 % |
| `Identification.Departement` | 98 % |
| `Identification.Region` | 98 % |
| `Activite.Code_NAF` | 100 % |
| `Activite.Segment` | 100 % |
| `Activite.Categorie_Givaudan` | 99 % |
| `Economie.Categorie_INSEE` | 99 % |
| `Economie.Tranche_effectif` | 100 % |
| `Economie.Annee_CA` | 82 % |
| `Economie.Resultat_net_M_EUR` | 0 % |
| `Signaux.Nombre` | 100 % |
| `Signaux.Canaux` | 100 % |
| `Signaux.Categories` | 48 % |
| `Signaux.Dernier_signal_categorie` | 48 % |
| `Qualification.Activite_concurrent` | 1 % |
| `Qualification.Alerte` | 3 % |

Les colonnes `Scoring.*` sont vides : le score est calculé par l'algorithme de l'équipe. Les colonnes `Contacts.*` sont vides par choix (RGPD : aucune donnée personnelle).

## Répartitions

| Catégorie INSEE | Entreprises | Part |
|---|---|---|
| ETI | 148 | 49% |
| GE | 75 | 25% |
| PME | 72 | 24% |
| inconnu | 4 | 1% |

| Catégorie Givaudan | Entreprises | Part |
|---|---|---|
| Savoury | 95 | 32% |
| Beverages | 92 | 31% |
| Dairy | 58 | 19% |
| Sweet Goods | 50 | 17% |
| inconnu | 4 | 1% |

| Région | Entreprises | Part |
|---|---|---|
| Île-de-France | 45 | 15% |
| Auvergne-Rhône-Alpes | 32 | 11% |
| Nouvelle-Aquitaine | 31 | 10% |
| Bretagne | 28 | 9% |
| Grand Est | 24 | 8% |
| Hauts-de-France | 24 | 8% |
| Occitanie | 22 | 7% |
| Bourgogne-Franche-Comté | 18 | 6% |
| Normandie | 16 | 5% |
| Pays de la Loire | 16 | 5% |

## Empreintes SHA-256 (traçabilité)

- `prospects_reels.csv` : `b1d3679587ba8f528ddc2bdebf804d09d777ae22438992f37e3906a42399e1fd`
- `signaux.csv` : `374643ae2e57a75c4fb2032d61fff454330a2968f6c3a90469e97862df6828ff`
