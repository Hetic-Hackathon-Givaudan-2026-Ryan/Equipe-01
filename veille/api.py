"""Routes de la veille, ajoutées à l'API ProspectAI (crm/api.py) sous /veille."""

import json
import threading
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from veille import agent, analyse, decouverte, store

router = APIRouter(prefix="/veille", tags=["veille"])
_en_cours = threading.Lock()


@router.get("/signaux")
def signaux(
    entreprise_id: str | None = Query(None, examples=["aroma-zone"]),
    depuis_jours: int = Query(90, ge=1, le=730),
    type_signal: str | None = Query(None, description=", ".join(analyse.TYPES)),
    polarite: Literal["opportunite", "information", "risque"] | None = None,
    non_vus: bool = False,
    limite: int = Query(100, ge=1, le=500),
):
    """Signaux détectés par la veille, du plus récent au plus ancien, chacun avec sa source."""
    with store.connexion() as conn:
        return store.lister_signaux(conn, entreprise_id, depuis_jours, type_signal, polarite, non_vus, limite)


@router.post("/signaux/{signal_id}/vu")
def marquer_vu(signal_id: int):
    """Marquer un signal comme lu par le commercial."""
    with store.connexion() as conn:
        if conn.execute("UPDATE signaux SET vu = 1 WHERE id = ?", (signal_id,)).rowcount == 0:
            raise HTTPException(404, "Signal introuvable")
    return {"id": signal_id, "vu": True}


@router.get("/entreprises")
def entreprises():
    """Entreprises suivies, avec le nombre de signaux et le dernier signal."""
    resultat = []
    with store.connexion() as conn:
        for e in agent.charger_entreprises():
            ligne = conn.execute(
                "SELECT COUNT(*) AS n, MAX(COALESCE(date_publication, detecte_le)) AS dernier "
                "FROM signaux WHERE entreprise_id = ?", (e["id"],)).fetchone()
            resultat.append({**e, "nb_signaux": ligne["n"], "dernier_signal": ligne["dernier"]})
    return resultat


@router.post("/lancer", status_code=202)
def lancer():
    """Lance un passage de veille en arrière-plan (un seul à la fois)."""
    if not _en_cours.acquire(blocking=False):
        raise HTTPException(409, "Un passage de veille est déjà en cours")

    def tache():
        try:
            agent.passage(verbeux=True)
        finally:
            _en_cours.release()

    threading.Thread(target=tache, daemon=True).start()
    return {"statut": "passage lancé", "suivi": "GET /veille/passages"}


@router.get("/passages")
def passages(limite: int = Query(10, ge=1, le=100)):
    """Derniers passages de la veille et leur bilan."""
    with store.connexion() as conn:
        lignes = conn.execute("SELECT * FROM passages ORDER BY id DESC LIMIT ?", (limite,)).fetchall()
    return [{"id": l["id"], "debut": l["debut"], "fin": l["fin"], "bilan": json.loads(l["bilan"])}
            for l in lignes]


# ------------------------------------------------------------------
# Découverte de nouveaux prospects
# ------------------------------------------------------------------

_decouverte_en_cours = threading.Lock()


@router.get("/candidats", tags=["veille"])
def candidats(
    statut: Literal["nouveau", "valide", "rejete"] | None = "nouveau",
    segment: Literal["Taste & Wellbeing", "Fragrance & Beauty"] | None = None,
    limite: int = Query(20, ge=1, le=200),
    region: str | None = Query(None, description="Territoire : code INSEE (11) ou nom (Île-de-France)"),
):
    """Prospects candidats découverts, du meilleur score au moins bon, avec raisons et sources.
    Chaque candidat porte aussi sa catégorie Givaudan, sa région, sa catégorie INSEE (PME, ETI, GE),
    son dernier chiffre d'affaires publié et sa croissance annuelle moyenne."""
    try:
        return decouverte.lister(statut, segment, limite, region)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.post("/decouverte/lancer", status_code=202, tags=["veille"])
def lancer_decouverte():
    """Lance la découverte sur les 4 canaux (registre, annonces, presse, emploi) en arrière-plan."""
    if not _decouverte_en_cours.acquire(blocking=False):
        raise HTTPException(409, "Une découverte est déjà en cours")

    def tache():
        try:
            decouverte.decouvrir()
        finally:
            _decouverte_en_cours.release()

    threading.Thread(target=tache, daemon=True).start()
    return {"statut": "découverte lancée", "suivi": "GET /veille/candidats"}


@router.post("/candidats/{candidat_id}/valider", tags=["veille"])
def valider(candidat_id: str):
    """Valider un candidat : il est ajouté à la surveillance continue."""
    try:
        return decouverte.changer_statut(candidat_id, "valide")
    except KeyError:
        raise HTTPException(404, "Candidat introuvable")


@router.post("/candidats/{candidat_id}/rejeter", tags=["veille"])
def rejeter(candidat_id: str):
    """Rejeter un candidat : il n'est plus proposé."""
    try:
        return decouverte.changer_statut(candidat_id, "rejete")
    except KeyError:
        raise HTTPException(404, "Candidat introuvable")
