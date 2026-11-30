"""Réglages de l'agent de veille. Tout est modifiable par variable d'environnement."""

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent

# Base de la veille (non versionnée : data/processed/*.db est dans .gitignore)
DB_PATH = Path(os.environ.get("VEILLE_DB", ROOT_DIR / "data" / "processed" / "veille.db"))

# Liste des entreprises surveillées
ENTREPRISES_PATH = Path(__file__).resolve().parent / "entreprises.json"

# Flux RSS de médias (optionnel) : chaque flux est vérifié dans le robots.txt
FLUX_RSS_PATH = Path(__file__).resolve().parent / "flux_rss.json"

USER_AGENT = "ProspectAI-Veille/1.0 (HETIC hackathon; veille de donnees publiques)"
TIMEOUT = 25
PAUSE_SECONDES = 1.0          # politesse entre deux requêtes vers un même service

# Fenêtre de recherche à chaque passage (en jours)
FENETRE_JOURS = int(os.environ.get("VEILLE_FENETRE_JOURS", "30"))

# Modèle local (Ollama) pour l'analyse des documents
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
MODELE = os.environ.get("VEILLE_MODELE", "qwen3.5:4b")
# "auto" : LLM si disponible, sinon règles · "regles" : jamais de LLM
MODE_ANALYSE = os.environ.get("VEILLE_ANALYSE", "auto")

# France Travail (offres d'emploi) : actif seulement si les clés sont fournies
FRANCE_TRAVAIL_ID = os.environ.get("FRANCE_TRAVAIL_CLIENT_ID", "")
FRANCE_TRAVAIL_SECRET = os.environ.get("FRANCE_TRAVAIL_CLIENT_SECRET", "")
