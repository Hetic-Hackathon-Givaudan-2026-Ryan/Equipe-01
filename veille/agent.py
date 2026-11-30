"""L'agent de veille : un passage = toutes les sources, pour toutes les entreprises suivies.

Pour chaque document trouvé :
  déjà vu ?  -> ignoré (déduplication par URL)
  nouveau    -> enregistré, analysé (règles ou Qwen), et s'il est pertinent : nouveau signal.
Les nouveaux signaux sont affichés dans le terminal (alerte) et consultables par l'API.
"""

import json
import time
import traceback

from veille import analyse, config, store
from veille.config import ENTREPRISES_PATH
from veille.sources import COLLECTEURS, france_travail_actif

ICONES = {"opportunite": "[+]", "information": "[i]", "risque": "[!]"}


def charger_entreprises() -> list[dict]:
    donnees = json.loads(ENTREPRISES_PATH.read_text(encoding="utf-8"))
    return [e for e in donnees["entreprises"] if e.get("actif", True)]


def passage(sources: list[str] | None = None, verbeux: bool = True) -> dict:
    """Un passage complet. Renvoie un bilan (dict)."""
    sources = sources or list(COLLECTEURS)
    debut = store.maintenant()
    bilan = {"debut": debut, "fenetre_jours": config.FENETRE_JOURS, "entreprises": {},
             "nouveaux_signaux": 0, "erreurs": []}

    if "france_travail" in sources and not france_travail_actif():
        sources = [s for s in sources if s != "france_travail"]
        bilan["erreurs"].append("France Travail ignoré : clés FRANCE_TRAVAIL_CLIENT_ID / SECRET absentes")

    with store.connexion() as conn:
        for entreprise in charger_entreprises():
            store.enregistrer_entreprise(conn, entreprise)
            stats = {"documents_trouves": 0, "documents_nouveaux": 0, "signaux": 0}

            for nom_source in sources:
                try:
                    documents = COLLECTEURS[nom_source](entreprise)
                except Exception as e:  # une source en panne n'arrête pas la veille
                    bilan["erreurs"].append(f"{entreprise['nom']} / {nom_source} : {type(e).__name__} {e}"[:200])
                    continue

                for doc in documents:
                    if not doc.get("url"):
                        continue
                    stats["documents_trouves"] += 1
                    if store.document_connu(conn, doc["url"]):
                        continue
                    stats["documents_nouveaux"] += 1
                    doc_id = store.enregistrer_document(conn, entreprise["id"], doc)
                    resultat = analyse.analyser(doc, entreprise)
                    if not resultat["pertinent"]:
                        continue
                    store.enregistrer_signal(conn, entreprise["id"], doc_id, doc, resultat)
                    stats["signaux"] += 1
                    if verbeux:
                        print(f"  {ICONES.get(resultat['polarite'], '[ ]')} {entreprise['nom']} · "
                              f"{analyse.TYPES.get(resultat['type_signal'], resultat['type_signal'])} · "
                              f"{doc.get('date_publication') or '?'} · {resultat['resume'][:90]} "
                              f"({doc['source']})", flush=True)
                conn.commit()

            bilan["entreprises"][entreprise["nom"]] = stats
            bilan["nouveaux_signaux"] += stats["signaux"]

        store.enregistrer_passage(conn, debut, bilan)

    if verbeux:
        print(f"\nBilan : {bilan['nouveaux_signaux']} nouveau(x) signal(aux).", flush=True)
        for nom, s in bilan["entreprises"].items():
            print(f"  {nom} : {s['documents_trouves']} documents, {s['documents_nouveaux']} nouveaux, "
                  f"{s['signaux']} signaux", flush=True)
        for erreur in bilan["erreurs"]:
            print(f"  Note : {erreur}", flush=True)
    return bilan


def surveiller(intervalle_minutes: int = 30, sources: list[str] | None = None) -> None:
    """Veille continue : un passage toutes les N minutes, jusqu'à Ctrl+C."""
    print(f"Veille continue : un passage toutes les {intervalle_minutes} min (Ctrl+C pour arrêter)\n", flush=True)
    while True:
        print(f"--- Passage du {store.maintenant()} ---", flush=True)
        try:
            passage(sources)
        except Exception:
            traceback.print_exc()
        time.sleep(intervalle_minutes * 60)
