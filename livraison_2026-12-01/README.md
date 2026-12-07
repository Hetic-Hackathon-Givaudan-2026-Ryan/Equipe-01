# Livraison Givaudan du 01/12/2026 : 15 prospects validés

Version finale des données et du code de scoring remis à Givaudan (données arrêtées au 01/12/2026).

## Contenu

| Dossier / fichier | Rôle |
|---|---|
| `output/v2/prospects_givaudan_15.xlsx` | Classeur remis à Givaudan (15 entreprises, 14 feuilles) |
| `output/v2/csv/` | Les mêmes données en CSV (prospects, faits, actualités, contacts, questions, calculs, score détaillé, grille) |
| `output/v2/neon/` | Export pour la base Neon (`neon_v2.sql` + 4 CSV) |
| `data/faits_structures.csv` | Faits codés, une ligne par entreprise : entrée du scoring |
| `data/dictionnaire_donnees.csv` | Valeurs autorisées et points de chaque valeur |
| `src/scoring.py` | Calcule le score /100 et le compare au classeur |
| `tests/test_scoring.py` | 26 tests (règles du barème et cohérence avec le classeur) |
| `mission2_preparation.ipynb` | Notebook de préparation des données |

## Lancer

```bash
python src/scoring.py      # écrit output/v2/prospects_scores.csv et a_verifier.csv
python -m pytest tests     # 26 tests
```

Le programme s'arrête en erreur si un score diffère de celui du classeur Excel.
Résultat de la dernière exécution : 0 valeur refusée, scores identiques au classeur pour les 15 entreprises.

## Points d'attention

- Les entreprises sont issues de sources publiques (INSEE, BODACC, sites officiels). La colonne « Statut » de `faits.csv` distingue vérifié et non vérifié.
- `contacts.csv` ne contient que des coordonnées professionnelles génériques publiées par les entreprises (e-mail générique, formulaire de contact), pas de coordonnées de personnes.
- L'équipe avait décidé de ne pas suivre les données d'entreprises dans git. Ce dossier est proposé en Pull Request : les fichiers de données peuvent être retirés avant fusion sans affecter le code.
- Ce dossier est indépendant de `prospect_scoring/` (pipeline v13 sur 642 entreprises).
