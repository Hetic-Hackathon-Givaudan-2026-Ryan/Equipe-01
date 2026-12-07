# Livraison Givaudan du 01/12/2026

Les 15 prospects validés et envoyés à Givaudan, avec les données arrêtées au 01/12/2026 et le code qui calcule le score.

## Ce qu'il y a dedans

- `output/v2/prospects_givaudan_15.xlsx` : le classeur envoyé à Givaudan
- `output/v2/csv/` : les mêmes données en CSV (prospects, faits, actualités, contacts, questions, calculs, score détaillé, grille)
- `output/v2/neon/` : l'export pour la base Neon (`neon_v2.sql` et 4 CSV)
- `data/faits_structures.csv` : les faits codés, une ligne par entreprise (entrée du scoring)
- `data/dictionnaire_donnees.csv` : les valeurs autorisées et leurs points
- `src/scoring.py` : calcule le score sur 100 et le compare au classeur
- `tests/test_scoring.py` : 26 tests

## Lancer

```bash
python src/scoring.py
python -m pytest tests
```

Le script écrit `output/v2/prospects_scores.csv` et `a_verifier.csv`. Il s'arrête avec une erreur si un score est différent de celui du classeur. Dernier passage : 0 valeur refusée, scores identiques au classeur pour les 15 entreprises, 26 tests OK.

## À savoir

- Les infos viennent de sources publiques (INSEE, BODACC, sites des entreprises). Dans `faits.csv`, la colonne Statut dit si un fait est vérifié, déduit, à confirmer ou non trouvé.
- `contacts.csv` contient seulement des contacts génériques d'entreprise (e-mail général, formulaire, adresse du siège), pas de contacts de personnes.
- On avait décidé de ne pas suivre les données d'entreprises dans git. Les fichiers de `output/v2/` peuvent donc être enlevés avant la fusion sans toucher au code.
- Ce dossier est séparé de `prospect_scoring/` (le pipeline v13 sur 642 entreprises).
