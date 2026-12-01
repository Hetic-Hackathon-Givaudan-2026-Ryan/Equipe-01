# Agent de veille ProspectAI

L'agent **découvre de nouveaux prospects** et surveille en continu en continu une liste d'entreprises et détecte les **signaux commerciaux**
utiles à Givaudan : recrutements, lancements, ouvertures, rachats, changements de structure,
résultats, risques. Chaque signal garde sa **source, son URL et sa date**.

## Comment il travaille

```
Entreprises suivies (veille/entreprises.json)
        │
        ▼  toutes les N minutes
┌──────────────── Sources autorisées ────────────────┐
│ BODACC          annonces légales officielles (SIREN)│
│ GDELT           actualités mondiales, en continu    │
│ France Travail  offres d'emploi (clé gratuite)      │
│ Flux RSS        médias choisis (robots.txt vérifié) │
└─────────────────────────────────────────────────────┘
        │  déjà vu ? -> ignoré (déduplication par URL)
        ▼
Analyse : règle directe (BODACC, offres) · Qwen local · repli par mots-clés
        │
        ▼
data/processed/veille.db  ->  API /veille/...  et alertes dans le terminal
```

| Source | Ce qu'elle apporte | Fréquence de mise à jour | Accès |
|---|---|---|---|
| BODACC (DILA) | Ventes et cessions, créations, modifications, dépôts des comptes, procédures | Chaque jour ouvré | Open data, sans clé |
| GDELT | Articles de presse du monde entier citant l'entreprise | En continu | API ouverte, sans clé |
| France Travail | Offres d'emploi publiées par l'entreprise | Temps réel | Clé gratuite sur francetravail.io |
| Flux RSS | Actualités de médias choisis | Selon le média | Uniquement si le robots.txt l'autorise |

« Temps réel » signifie ici : un passage toutes les N minutes (30 par défaut). Un signal
apparaît au plus tard N minutes après sa publication par la source.

## Utilisation

Depuis la racine du projet, environnement activé :

```powershell
python -m veille sources                    # état des sources et entreprises suivies
python -m veille lancer                     # un passage maintenant
python -m veille surveiller --minutes 30    # veille continue (Ctrl+C pour arrêter)
python -m veille signaux --jours 30         # afficher les signaux
python -m veille ajouter "Groupe Rocher"    # suivre une entreprise (choix des SIREN guidé)
```

Les signaux sont aussi disponibles dans l'API ProspectAI (`python -m crm.api`, puis
http://127.0.0.1:8001/docs, section **veille**) :

| Route | Rôle |
|---|---|
| `GET /veille/signaux` | Signaux filtrables (entreprise, période, type, polarité, non lus) |
| `GET /veille/entreprises` | Entreprises suivies, nombre de signaux, date du dernier |
| `POST /veille/lancer` | Lance un passage en arrière-plan |
| `GET /veille/passages` | Bilan des derniers passages |
| `POST /veille/signaux/{id}/vu` | Marquer un signal comme lu |

## Analyse des documents

1. **La source fait foi** quand elle dit déjà de quoi il s'agit : une annonce BODACC
   « Ventes et cessions » devient un signal *acquisition_cession* ; une offre France Travail,
   un signal *recrutement*. Aucun modèle n'intervient.
2. **Qwen (Ollama, local)** lit le titre et un court extrait des articles, et répond en JSON
   contrôlé : pertinent ou non, type de signal (liste fermée), polarité, résumé, intérêt pour
   Givaudan. Une réponse hors liste est rejetée.
3. **Repli par mots-clés** si le modèle est indisponible ou répond mal. Le titre fait foi,
   l'extrait ne sert que si le titre ne dit rien.

Le champ `methode` de chaque signal indique qui l'a classé (`regles` ou `llm:<modèle>`).

## Conformité

- **robots.txt respecté** pour toute page web et tout flux RSS ; en cas de doute, on s'abstient.
  Les API officielles (BODACC, GDELT, France Travail) sont faites pour un usage programmatique
  et utilisées selon leurs conditions.
- **Pas de texte intégral stocké** : seulement le titre et un extrait de 600 caractères au plus
  (droit d'auteur). L'article complet reste accessible par son URL.
- **Pas de données personnelles collectées** : ni e-mails ni téléphones ; les offres d'emploi
  ne sont gardées que si l'employeur est l'entreprise suivie.
- **Pause polie** entre deux appels à un même service.

## Réglages (variables d'environnement)

| Variable | Défaut | Rôle |
|---|---|---|
| `VEILLE_FENETRE_JOURS` | `30` | Période recherchée à chaque passage |
| `VEILLE_MODELE` | `qwen3.5:4b` | Modèle Ollama pour l'analyse |
| `VEILLE_ANALYSE` | `auto` | `auto` : modèle si disponible · `regles` : jamais de modèle |
| `OLLAMA_URL` | `http://localhost:11434` | Adresse d'Ollama |
| `FRANCE_TRAVAIL_CLIENT_ID` / `_SECRET` | vide | Active la source France Travail |
| `VEILLE_DB` | `data/processed/veille.db` | Base de la veille |

---

## Découverte de nouveaux prospects

En plus de surveiller les entreprises déjà choisies, l'agent **découvre de nouvelles
entreprises** qui partagent les centres d'intérêt de Givaudan et qui ne sont pas encore suivies.

| Canal | Comment il trouve des prospects |
|---|---|
| **Registre** | Registre officiel des entreprises, filtré par secteur (codes NAF : boissons, chocolat, laitier, parfums, cosmétiques, détergents…) et par taille |
| **Annonces** | Annonces légales récentes (créations, rachats) contenant les mots du secteur |
| **Presse** | Médias spécialisés (Premium Beauty News, Cosmétique Mag, Agro Media, RIA, Process Alimentaire : flux RSS trouvés automatiquement sur leur site, si leur robots.txt l'autorise) et presse mondiale (GDELT) ; l'IA repère les entreprises citées dans les titres |
| **Emploi** | Entreprises qui recrutent des formulateurs, aromaticiens, ingénieurs R&D (clés France Travail) |

Chaque candidat est vérifié dans le registre officiel, qui fournit aussi sa **catégorie Givaudan**
(Beverages, Dairy…, mêmes libellés que le service de prospection du front), sa **région** et son
département, sa **catégorie INSEE** (PME, ETI, GE), son **dernier chiffre d'affaires publié** et sa
**croissance annuelle moyenne** (calculée avec numpy sur les années publiées ; absente s'il y a moins
de deux années, ce qui n'est pas compté comme zéro). Il reçoit un **score d'adéquation sur 100**
(secteur 40, taille 20, signaux 25, récence 15) avec ses **raisons** et ses **sources**.
Sont exclus : les concurrents de Givaudan, les entreprises déjà suivies, les entreprises fermées.

```powershell
python -m veille decouvrir                  # cherche sur les 4 canaux
python -m veille candidats                  # les meilleurs candidats, avec raisons et sources
python -m veille candidats --region "Île-de-France"   # filtre par territoire (nom ou code INSEE 11)
python -m veille valider <id>               # le candidat passe en surveillance continue
python -m veille rejeter <id>
```

API : `GET /veille/candidats` (filtres `segment`, `region`), `POST /veille/decouverte/lancer`,
`POST /veille/candidats/{id}/valider` et `/rejeter`.

Tous les réglages (secteurs, tailles, thèmes de presse, métiers, concurrents exclus) sont
dans `veille/decouverte.json`, modifiable sans toucher au code.

**Garde-fou contre les inventions de l'IA** : un nom d'entreprise proposé par le modèle n'est
gardé que s'il figure tel quel dans le titre de l'article.

**Réseaux sociaux** : LinkedIn, Instagram ou Facebook interdisent l'aspiration automatique
(conditions d'utilisation et RGPD). Ils ne sont pas collectés ; le commercial complète à la main
(par exemple avec LinkedIn Sales Navigator) les prospects déjà identifiés par l'agent.


### Périmètre et exclusions

- **Segment prospecté** : l'équipe Product cible d'abord les **arômes** (Taste & Wellbeing). Réglage
  `segments_actifs` dans `decouverte.json` ; ajouter « Fragrance & Beauty » pour prospecter aussi les parfums.
- **Non vérifiée au registre** : une entreprise introuvable au registre français est écartée (identité,
  secteur et taille invérifiables).
- **Hors secteur cible** : une entreprise dont le code NAF officiel n'est pas un secteur cible est écartée,
  même citée par la presse spécialisée. Cela retire les fournisseurs de l'industrie (machines, emballages,
  logiciels, logistique) et les holdings.
- Un nom cité dans un article n'est rattaché à une entreprise que si son nom officiel est identique ou
  commence par ce nom (« Mondelez » → « MONDELEZ FRANCE … », mais pas « Moulins » → « … DE MOULINS »).
- À chaque découverte, les anciens candidats qui ne respectent plus ces règles sont retirés de la base
  (les candidats validés ou rejetés sont conservés).

## Limites connues

- Le BODACC ne fonctionne que pour les entreprises dont les **SIREN** sont renseignés.
- GDELT ne retrouve que les articles dont le **titre** cite l'entreprise (filtre anti-bruit). Depuis certains réseaux partagés, GDELT refuse toutes les requêtes : il est alors ignoré pour le passage, et la presse spécialisée (flux RSS) prend le relais.
- Le classement par mots-clés est grossier ; l'analyse par Qwen est meilleure mais plus lente.
- Les sites qui refusent les robots ne sont pas lus : seuls leur titre et leur URL,
  fournis par GDELT, sont conservés.

## Enrichissement en signaux

```bash
python -m veille enrichir --limite 10    # test sur 10 entreprises
python -m veille enrichir                # toutes les entreprises retenues (20 à 40 min)
```

Pour chaque entreprise retenue (SIREN connu, non rejetée) :
1. **annonces BODACC des 12 derniers mois**, par SIREN (source officielle) ; les dépôts de comptes sont ignorés ;
2. **articles de presse des 12 derniers mois** qui la citent dans leur titre, pris :
   - dans l'**archive des médias spécialisés** (`flux_rss.json` : Agro Media, RIA, Process Alimentaire, LSA,
     Rayon Boissons, Linéaires, Les Marchés, Néo-restauration, Boissons Infos) : chaque passage ajoute les
     articles du moment, l'historique s'allonge donc avec le temps ;
   - dans le **flux de recherche par mot** de ces médias, quand le site en propose un et que son robots.txt
     l'autorise (un site qui refuse est ignoré) ;
   - dans Google Actualités **seulement si son robots.txt l'autorise** : ce n'est pas le cas aujourd'hui,
     il n'est donc pas utilisé.

   La recherche utilise le nom officiel, le nom court (« Lindt ») et les autres noms ; pour un nom court
   ambigu (« Marie », « Bel »), le titre doit aussi parler d'alimentation. Les articles sont classés par
   Qwen en local (les 10 plus récents par entreprise) ou, à défaut, par mots-clés. Qwen écarte ce qui ne peut pas créer un besoin d'arômes (emballage, informatique, RSE…).

Chaque signal reçoit une **catégorie** (Reformulation / contrainte, Lancement / innovation, Investissement /
levée de fonds, Recrutement, Expansion, Partenariat, Rachat / cession, Changement de direction, Risque) et une
**force indicative** (très fort, fort, moyen, faible). Une entreprise enrichie il y a moins de 7 jours est
sautée (`--force` pour tout refaire). `--nettoyer` revérifie seulement, sans Internet, les signaux de presse déjà enregistrés avec les règles actuelles.

Rapprochement des noms : le nom court (« Lindt ») n'est utilisé que s'il est distinctif (pas un nom commun comme « Union » ou « Chocolat ») et porté par une seule entreprise (un article sur « Nestlé » n'est pas attribué à l'une de ses filiales plutôt qu'à une autre). Les procédures collectives et radiations publiées au BODACC sont reprises dans la colonne `Qualification.Alerte` de l'export. Quand un signal cite un concurrent de Givaudan (liste `concurrents_a_signaler` de `decouverte.json` : Firmenich, IFF, Symrise, McCormick…), le prospect n'est pas écarté : la colonne `Qualification.Activite_concurrent` porte la note « Activité avec concurrent X détectée », avec l'article et sa date (demande de l'équipe Product). Les signaux s'ajoutent aux précédents, sans doublon (même lien).

## Export pour l'algorithme de scoring

```bash
python -m veille exporter                       # tous les candidats non rejetés
python -m veille exporter --region "Île-de-France"
```

Produit dans `data/exports/` :

| Fichier | Contenu |
|---|---|
| `prospects_reels.csv` | Une ligne par entreprise, au **format du jeu de données de l'équipe** (`givaudan_prospects_mock_v1.csv`) : mêmes colonnes, même ordre, UTF-8 avec BOM. Suivent des colonnes complémentaires (ville, région, code NAF, segment, catégorie Givaudan, catégorie INSEE, tranche d'effectif, année du CA, résultat net, nombre de signaux, canaux). |
| `signaux.csv` | Une ligne par signal, relié par `Company_ID` (le SIREN) : date, catégorie, force, type, polarité, canal, média, titre, résumé, intérêt pour Givaudan, lien, fiabilité, méthode de classement. |
| `DATA_REPORT_reel.md` | Rapport de qualité (pandas) : volumes, SIREN valides (clé de Luhn), doublons, taux de remplissage par colonne, répartitions, empreintes SHA-256. |

Choix de remplissage :
- `Company_ID` et `Identifiant_legal` : le SIREN ; `Est_synthetique` : `False`.
- `Economie.Effectifs` : borne basse de la tranche INSEE (ex. 250 pour « 250 à 499 salariés ») ; la tranche
  exacte est dans `Economie.Tranche_effectif`.
- `Signaux.*` et `Sources.*` : le signal le plus récent ; tous les signaux sont dans `signaux.csv`.
- `Scoring.*` : vides, le score est calculé par l'algorithme de l'équipe.
- `Contacts.*` : vides par choix (RGPD : aucune donnée personnelle).
- `Qualification.Informations_manquantes` : la liste réelle des champs non trouvés.
