"""Stockage SQLite de la veille : entreprises suivies, documents vus, signaux, passages."""

import hashlib
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone

from veille.config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS entreprises (
    id TEXT PRIMARY KEY, nom TEXT NOT NULL, alias TEXT, sirens TEXT, segment TEXT, actif INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,               -- empreinte de l'URL : un document n'est traité qu'une fois
    entreprise_id TEXT, source TEXT, source_type TEXT, url TEXT, titre TEXT, extrait TEXT,
    date_publication TEXT, date_collecte TEXT, fiabilite TEXT
);
CREATE TABLE IF NOT EXISTS signaux (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT UNIQUE REFERENCES documents(id),
    entreprise_id TEXT, type_signal TEXT, polarite TEXT, resume TEXT, opportunite_givaudan TEXT,
    date_evenement TEXT, date_publication TEXT, source TEXT, url TEXT, fiabilite TEXT,
    methode TEXT, detecte_le TEXT, vu INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS passages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, debut TEXT, fin TEXT, bilan TEXT
);
CREATE INDEX IF NOT EXISTS idx_signaux_entreprise ON signaux(entreprise_id, date_publication);
"""


def maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connexion() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def empreinte(url: str) -> str:
    return hashlib.sha256((url or "").encode("utf-8")).hexdigest()[:16]


def enregistrer_entreprise(conn, e: dict) -> None:
    conn.execute(
        "INSERT INTO entreprises (id, nom, alias, sirens, segment, actif) VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET nom=excluded.nom, alias=excluded.alias, "
        "sirens=excluded.sirens, segment=excluded.segment, actif=excluded.actif",
        (e["id"], e["nom"], json.dumps(e.get("alias", []), ensure_ascii=False),
         json.dumps(e.get("sirens", [])), e.get("segment"), int(e.get("actif", True))),
    )


def document_connu(conn, url: str) -> bool:
    return conn.execute("SELECT 1 FROM documents WHERE id = ?", (empreinte(url),)).fetchone() is not None


def enregistrer_document(conn, entreprise_id: str, doc: dict) -> str:
    doc_id = empreinte(doc["url"])
    conn.execute(
        "INSERT OR IGNORE INTO documents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (doc_id, entreprise_id, doc["source"], doc["source_type"], doc["url"], doc["titre"],
         doc.get("extrait", ""), doc.get("date_publication"), maintenant(), doc["fiabilite"]),
    )
    return doc_id


def enregistrer_signal(conn, entreprise_id: str, doc_id: str, doc: dict, analyse: dict) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO signaux (document_id, entreprise_id, type_signal, polarite, resume, "
        "opportunite_givaudan, date_evenement, date_publication, source, url, fiabilite, methode, detecte_le) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (doc_id, entreprise_id, analyse["type_signal"], analyse["polarite"], analyse["resume"],
         analyse["opportunite_givaudan"], analyse["date_evenement"], doc.get("date_publication"),
         doc["source"], doc["url"], doc["fiabilite"], analyse["methode"], maintenant()),
    )


def enregistrer_passage(conn, debut: str, bilan: dict) -> None:
    conn.execute("INSERT INTO passages (debut, fin, bilan) VALUES (?, ?, ?)",
                 (debut, maintenant(), json.dumps(bilan, ensure_ascii=False)))


def lister_signaux(conn, entreprise_id=None, depuis_jours=90, type_signal=None,
                   polarite=None, non_vus=False, limite=200) -> list[dict]:
    conditions = ["COALESCE(s.date_publication, s.detecte_le) >= ?"]
    params: list = [(date.today() - timedelta(days=depuis_jours)).isoformat()]
    for colonne, valeur in (("s.entreprise_id", entreprise_id), ("s.type_signal", type_signal),
                            ("s.polarite", polarite)):
        if valeur:
            conditions.append(f"{colonne} = ?")
            params.append(valeur)
    if non_vus:
        conditions.append("s.vu = 0")
    lignes = conn.execute(
        "SELECT s.*, e.nom AS entreprise FROM signaux s JOIN entreprises e ON e.id = s.entreprise_id "
        f"WHERE {' AND '.join(conditions)} "
        "ORDER BY COALESCE(s.date_publication, s.detecte_le) DESC LIMIT ?", (*params, limite)).fetchall()
    return [dict(l) for l in lignes]
