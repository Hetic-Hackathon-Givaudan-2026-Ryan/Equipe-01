# Base prospects Givaudan – pipeline v13

Classe les entreprises agroalimentaires françaises du plus au moins prioritaire pour les commerciaux Givaudan,
selon les **5 critères officiels Givaudan** : potentiel commercial (30), budget (20), timing (20), faisabilité (15), dynamique (15).
Aucun score n'est saisi à la main : tout est recalculé par des règles écrites à partir de `data/raw/`.

## Installation (Windows, une seule fois)
```powershell
cd C:\chemin\vers\givaudan-prospects
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Lancer
```powershell
python run_all.py              # hors ligne, à partir des instantanés de data/raw (≈ 5 s)
python run_all.py --refresh    # re-télécharge INSEE + BODACC d'abord (≈ 3 min, Internet requis)
```
Résultats dans `output/` : Excel, CSV, JSON (format `/api/prospects` du démo), CSV pour le ML, base SQLite, PDF de méthodologie.

## Tester
```powershell
python -m pytest -v tests
```
- `tests/test_regles.py` : les règles de score (ex. 70 M€ → 26,9 pts, plafond 150 M€, Innovation 5/7/8/9).
- `tests/test_sorties.py` : les 6 fichiers ont les mêmes lignes, le même ordre, les mêmes scores ; SIREN uniques ; 5 critères bornés et sommés ; une seule tête par groupe ; exclus absents.

## Étapes du pipeline (`src/`)
| Étape | Script | Entrée → sortie | Rôle |
|---|---|---|---|
| 1 | `step1_sources_v11.py` | `raw/scores_prospects_v10.xlsx` → `interim/…v11.xlsx` | Ajoute les sources (SIREN, URL presse, sites) et les alertes |
| 2 | `step2_rules_v12.py` | v11 → `interim/…v12.xlsx` | Corrections (SILL, Vandencasteele, Dumortier, LEGAL) et recalcul des règles v7 |
| 3 | `step4_scoring_v13.py` | v12 + `raw/sirene_api_*.psv` + `raw/bodacc_*.json` | SIREN homonymes, exclusions BODACC, groupes, concurrents, **score 5 critères**, rangs |
| 4 | `step5_export.py` | → `output/` | Excel, CSV, JSON, dataset ML, SQLite |
| 5 | `step6_pdf.py` | → `output/…pdf` | Rapport de méthodologie |
| – | `engine.py` | | Règles de calcul (Fit, Taille, Innovation, Opportunité) |
| – | `fetch_sirene.py`, `fetch_bodacc.py` | Internet → `raw/` | Rafraîchissement des données officielles (option `--refresh`) |

## Données sources (`data/raw/`)
- `scores_prospects_v10.xlsx` : pack de données de départ (v10 de l'équipe).
- `sirene_api_2026-12-01.psv` : extrait de l'API officielle recherche-entreprises.api.gouv.fr (état, NAF, ville, effectif, Bio, comptes publiés).
  Colonnes : `siren|etat|naf|tranche|categorie|annee_creation|ville|departement|bio|mission|epv|nb_etab|nb_dir|finances` (finances = `année:CA:résultat;…`).
- `bodacc_2026-12-01.json` : procédures collectives depuis 2021 (`exclure` / `alerte` / `plan`).

## Modifier le score
Poids et facteurs : `src/step4_scoring_v13.py`, section « 7. Les 5 critères » (dictionnaires `FITF`, `REG`, fonctions `capf`, `margef`).
Relancer `python run_all.py` puis `python -m pytest tests`.

## Limites
C4 est un proxy sectoriel à valider par Givaudan ; C2 est neutre (0,5) sans comptes publiés ; les dates d'événements ne sont pas stockées ;
aucun contact (Accessibilité hors score). Détails dans le PDF.

## Entraîner un modèle
Cible = résultat commercial réel (`rdv_obtenu`, `projet_ouvert`… dans `dataset_ml_givaudan_v13.csv`), pas `score_givaudan_100` (baseline).
Validation croisée par groupe (`GroupKFold` sur `groupe`).
