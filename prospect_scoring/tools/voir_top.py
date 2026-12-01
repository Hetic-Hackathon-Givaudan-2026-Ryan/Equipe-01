"""Affiche le top N de la liste commerciale et RE-CALCULE chaque critère à la main pour vérifier le score.
Usage : python tools/voir_top.py [N]   (défaut 5)"""
import sys, math
from pathlib import Path
import pandas as pd
try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass
N=int(sys.argv[1]) if len(sys.argv)>1 else 5
c=pd.read_csv(Path(__file__).resolve().parents[1]/'output'/'prospects_givaudan_v13.csv',dtype={'siren':str})
top=c[c.rang_commercial.notna()].sort_values('rang_commercial').head(N)
FIT={'cœur de cible':1.0,'secteur voisin':0.75,'autre':0.4}
REG={'10.82Z':1.0,'10.72Z':1.0,'10.52Z':1.0,'11.07B':1.0,'10.84Z':0.9,'10.85Z':0.9,'10.51D':0.8,'10.89Z':0.8,'10.83Z':0.7,'10.86Z':0.6,'10.51C':0.5,'10.32Z':0.5,'11.01Z':0.5,'11.07A':0.3}
def taille(ca): return min(15,max(3,math.floor(0.28+4.98*math.log10(ca)+0.5)))
def cap(t):
    if t in ('non renseigné','0','1-2','3-5','6-9'): return 0.3
    if t in ('10-19','20-49'): return 0.6
    return 1.0
def marge(m): return 1.0 if m>=8 else 0.8 if m>=4 else 0.55 if m>=1 else 0.3 if m>=0 else 0.0
def opp(r):
    if r.nb_evenements_montant>0: return 30*min(100,100*math.log(r.montant_publie_meur/0.1)/math.log(1500))/100
    return min(12,12*r.nb_evenements_12m/3)
def innov(n): return 5 if n==0 else 7 if n==1 else 8 if n==2 else 9
ok_all=True
for _,r in top.iterrows():
    sf=(taille(r.ca_meur)-3)/12
    c1=18*FIT[r.naf_categorie]+12*sf
    if r.c2_source.startswith('réel'): mf=marge(100*r.resultat_net_meur/r.ca_meur)
    elif r.c2_source.startswith('partiel'): mf=0.6 if r.resultat_net_meur>0 else 0.1
    else: mf=0.5
    if 'redressement judiciaire en cours' in r.c2_source: mf=0.0
    elif 'plan de' in r.c2_source: mf=min(mf,0.3)
    c2=10*mf+10*sf
    c3=20*round(opp(r),1)/30
    c4=15*(0.7*REG.get(r.naf,0.6)+0.3*cap(r.tranche_effectif))
    c5=15*(0.6*(innov(r.nb_signaux_innovation)-5)/4+0.4*min(1,r.nb_evenements_12m/3))
    calc=[round(x,1) for x in (c1,c2,c3,c4,c5)]; fich=[r.c1_potentiel_30,r.c2_budget_20,r.c3_timing_20,r.c4_faisabilite_15,r.c5_dynamique_15]
    ok=all(abs(a-b)<=0.11 for a,b in zip(calc,fich)) and abs(sum(fich)-r.score_givaudan_100)<=0.11; ok_all&=ok
    print(f"\n#{int(r.rang_commercial)}  {r.nom}  ({r.ville}, {r.categorie_entreprise})   SCORE {r.score_givaudan_100}/100   fiabilité {r.fiabilite}")
    print(f"   NAF {r.naf} {r.naf_libelle} [{r.naf_categorie}] | CA {r.ca_meur:,.1f} M€ | marge {r.marge_nette_pct if pd.notna(r.marge_nette_pct) else '—'} % | effectif {r.tranche_effectif}")
    for lab,mx,a,b in zip(['C1 Potentiel','C2 Budget','C3 Timing','C4 Faisabilité','C5 Dynamique'],(30,20,20,15,15),fich,calc):
        print(f"   {lab:<15} {a:>5}/{mx:<3} recalculé {b:>5}  {'OK' if abs(a-b)<=0.11 else 'ÉCART'}")
    print(f"   Pourquoi : {r.pourquoi}")
    if isinstance(r.note_fiche_concurrent,str): print('   ⚠',r.note_fiche_concurrent)
print('\nRésultat :', 'tous les scores du top sont recalculés à l\'identique ✔' if ok_all else 'au moins un écart ✖')
