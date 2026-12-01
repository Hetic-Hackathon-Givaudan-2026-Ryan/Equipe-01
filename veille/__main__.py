"""Commandes de l'agent de veille (depuis la racine du projet) :

    python -m veille lancer [--jours 365]   un passage maintenant
    python -m veille surveiller --minutes 30   veille continue
    python -m veille signaux [--jours 30] [--entreprise aroma-zone]
    python -m veille ajouter "Groupe Rocher"   ajoute une entreprise (choix des SIREN guidé)
    python -m veille sources                état des sources

Découverte de nouveaux prospects :
    python -m veille decouvrir              cherche des entreprises sur les 4 canaux
    python -m veille candidats              liste des prospects candidats, du meilleur score au moins bon
    python -m veille valider <id>           le candidat passe en surveillance continue
    python -m veille rejeter <id>
"""

import argparse
import json
import sys

from veille import agent, analyse, config, store
from veille.config import ENTREPRISES_PATH, MODELE
from veille.sources import COLLECTEURS, france_travail_actif, normaliser


def cmd_signaux(args):
    with store.connexion() as conn:
        signaux = store.lister_signaux(conn, args.entreprise, args.jours, non_vus=args.non_vus)
    if not signaux:
        print("Aucun signal sur la période.")
    for s in signaux:
        print(f"{agent.ICONES.get(s['polarite'], '[ ]')} {s['date_publication'] or '?'} · {s['entreprise']} · "
              f"{analyse.TYPES.get(s['type_signal'], s['type_signal'])}\n    {s['resume']}\n"
              f"    Source : {s['source']} · {s['url']}")


def cmd_ajouter(args):
    sys.path.insert(0, str(ENTREPRISES_PATH.parent.parent))
    from research.company_lookup import selectionner_entreprise

    sirens = []
    print("Sélectionne une entité juridique à la fois (0 pour terminer).")
    while True:
        fiche = selectionner_entreprise(args.nom)
        if not fiche:
            break
        sirens.append(fiche["identite"]["siren"])
        print(f"Ajouté : SIREN {sirens[-1]}")

    donnees = json.loads(ENTREPRISES_PATH.read_text(encoding="utf-8"))
    identifiant = normaliser(args.nom).replace(" ", "-")
    donnees["entreprises"] = [e for e in donnees["entreprises"] if e["id"] != identifiant]
    donnees["entreprises"].append({"id": identifiant, "nom": args.nom, "alias": [args.nom],
                                   "sirens": sirens, "segment": args.segment, "actif": True})
    ENTREPRISES_PATH.write_text(json.dumps(donnees, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{args.nom} suivie avec {len(sirens)} SIREN. Ajoute ses autres noms dans « alias » si besoin.")


def cmd_sources(_args):
    print("Sources de la veille :")
    print("  bodacc          annonces légales officielles (sans clé)        actif")
    print("  gdelt           actualités mondiales (sans clé)                actif")
    print(f"  france_travail  offres d'emploi (clé gratuite)                 "
          f"{'actif' if france_travail_actif() else 'inactif : clés absentes'}")
    print("  rss             flux de médias (veille/flux_rss.json)          actif si flux configurés")
    print(f"\nAnalyse : {'modèle ' + MODELE if analyse.modele_disponible() else 'règles (modèle indisponible)'}")
    for e in agent.charger_entreprises():
        print(f"  Suivie : {e['nom']} · SIREN {', '.join(e.get('sirens', [])) or 'aucun (BODACC inactif)'}")


def cmd_candidats(args):
    from veille import decouverte
    try:
        candidats = decouverte.lister(None if args.tous else "nouveau", args.segment, args.limite, args.region)
    except ValueError as e:
        print(e)
        return
    if not candidats:
        print("Aucun candidat : lance d'abord « python -m veille decouvrir » (ou change de filtre).")
    for i, c in enumerate(candidats, 1):
        lieu = " · ".join(x for x in (c.get("ville"), c.get("region")) if x)
        profil = " · ".join(x for x in (c.get("categorie_entreprise"), c["taille"]) if x)
        if c.get("ca"):
            profil += f" · CA {c['ca'] / 1e6:.1f} M€ ({c['annee_ca']})".replace(".", ",")
            if c.get("croissance_ca") is not None:
                profil += f", croissance {c['croissance_ca']:+.0%}/an"
        print(f"{i:>2}. {c['nom']}  ·  score {c['score']:.0f}/100  ·  {c['segment'] or 'segment ?'}"
              f"{' / ' + c['categorie'] if c.get('categorie') else ''}\n    {lieu}  ·  {profil}\n"
              f"    id : {c['id']}  ·  trouvé via : {', '.join(c['sources_canaux']) if c.get('sources_canaux') else ''}")
        for r in c["raisons"][:4]:
            print(f"      - {r}")
        for s in c["sources"][:2]:
            print(f"      source : {s['url']}")


def cmd_enrichir(args):
    from veille import enrichir
    try:
        enrichir.enrichir(args.limite, args.force, args.region, avec_ia=not args.sans_ia,
                          nettoyer_seulement=args.nettoyer)
    except ValueError as e:
        print(e)


def cmd_exporter(args):
    from veille import export
    try:
        r = export.exporter(args.region)
    except ValueError as e:
        print(e)
        return
    print(f"Export : {r['entreprises']} entreprises, {r['signaux']} signaux")
    for f in r["fichiers"]:
        print(f"  {f}")


def cmd_statut(statut):
    def f(args):
        from veille import decouverte
        try:
            r = decouverte.changer_statut(args.id, statut)
        except KeyError:
            print(f"Candidat {args.id} introuvable.")
            return
        print(f"{r['nom']} : {statut}" + (" (ajouté à la surveillance continue)" if statut == "valide" else ""))
    return f


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="python -m veille", description="Agent de veille ProspectAI")
    sp = p.add_subparsers(dest="commande", required=True)

    a = sp.add_parser("lancer", help="un passage maintenant")
    a.add_argument("--sources", nargs="*", choices=list(COLLECTEURS))
    a.add_argument("--jours", type=int, help="période recherchée (défaut : 30 jours)")
    a.set_defaults(fn=lambda x: (setattr(config, "FENETRE_JOURS", x.jours) if x.jours else None,
                                 agent.passage(x.sources)))

    s = sp.add_parser("surveiller", help="veille continue")
    s.add_argument("--minutes", type=int, default=30)
    s.add_argument("--sources", nargs="*", choices=list(COLLECTEURS))
    s.set_defaults(fn=lambda x: agent.surveiller(x.minutes, x.sources))

    g = sp.add_parser("signaux", help="afficher les signaux")
    g.add_argument("--jours", type=int, default=90)
    g.add_argument("--entreprise")
    g.add_argument("--non-vus", action="store_true")
    g.set_defaults(fn=cmd_signaux)

    j = sp.add_parser("ajouter", help="suivre une nouvelle entreprise")
    j.add_argument("nom")
    j.add_argument("--segment", choices=["Taste & Wellbeing", "Fragrance & Beauty"])
    j.set_defaults(fn=cmd_ajouter)

    sp.add_parser("sources", help="état des sources").set_defaults(fn=cmd_sources)

    d = sp.add_parser("decouvrir", help="découvrir de nouveaux prospects")
    d.add_argument("--canaux", nargs="*", choices=["registre", "annonces", "presse", "emploi"])
    d.set_defaults(fn=lambda x: __import__("veille.decouverte", fromlist=["x"]).decouvrir(x.canaux))

    c = sp.add_parser("candidats", help="lister les prospects candidats")
    c.add_argument("--limite", type=int, default=20)
    c.add_argument("--segment", choices=["Taste & Wellbeing", "Fragrance & Beauty"])
    c.add_argument("--region", help="territoire : code INSEE (11) ou nom (« Île-de-France »)")
    c.add_argument("--tous", action="store_true", help="inclure les validés et rejetés")
    c.set_defaults(fn=cmd_candidats)

    en = sp.add_parser("enrichir", help="chercher les signaux (BODACC 12 mois + presse) de chaque candidat")
    en.add_argument("--limite", type=int, help="nombre maximum d'entreprises (pour tester)")
    en.add_argument("--force", action="store_true", help="refaire même les entreprises enrichies récemment")
    en.add_argument("--region", help="territoire : code INSEE (11) ou nom")
    en.add_argument("--sans-ia", action="store_true", help="classer les articles par mots-clés uniquement")
    en.add_argument("--nettoyer", action="store_true",
                    help="seulement revérifier les signaux de presse déjà enregistrés (rapide, sans Internet)")
    en.set_defaults(fn=cmd_enrichir)

    e = sp.add_parser("exporter", help="exporter les prospects réels (CSV au format de l'équipe + rapport)")
    e.add_argument("--region", help="territoire : code INSEE (11) ou nom")
    e.set_defaults(fn=cmd_exporter)

    for nom, statut in (("valider", "valide"), ("rejeter", "rejete")):
        v = sp.add_parser(nom, help=f"{nom} un candidat")
        v.add_argument("id")
        v.set_defaults(fn=cmd_statut(statut))

    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
