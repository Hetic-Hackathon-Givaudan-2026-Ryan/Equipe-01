"""Rafraîchit data/raw/sirene_api_<date>.psv depuis l'API officielle recherche-entreprises.api.gouv.fr (7 req/s max)."""
import sys, time, json, datetime, urllib.request, urllib.parse
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]; RAW=ROOT/'data'/'raw'
old=sorted(RAW.glob('sirene_api_*.psv'))[-1]
sirens=pd.read_csv(old,sep='|',header=None,dtype=str,keep_default_na=False)[0].tolist()
def get(s):
    for t in range(4):
        try:
            with urllib.request.urlopen('https://recherche-entreprises.api.gouv.fr/search?q='+s,timeout=20) as r: j=json.load(r)
            x=next(e for e in j['results'] if e['siren']==s); c=x.get('complements') or {}; sg=x.get('siege') or {}
            fin=';'.join(f"{y}:{v.get('ca') or ''}:{'' if v.get('resultat_net') is None else v['resultat_net']}" for y,v in (x.get('finances') or {}).items())
            return '|'.join(map(str,[s,x.get('etat_administratif',''),x.get('activite_principale',''),x.get('tranche_effectif_salarie') or '',x.get('categorie_entreprise') or '',(x.get('date_creation') or '')[:4],
                sg.get('libelle_commune') or '',sg.get('departement') or '',int(bool(c.get('est_bio'))),int(bool(c.get('est_societe_mission'))),int(bool(c.get('est_patrimoine_vivant'))),x.get('nombre_etablissements_ouverts') or '',len(x.get('dirigeants') or []),fin]))
        except Exception as e: time.sleep(1.5*(t+1))
    raise RuntimeError('SIREN introuvable : '+s)
lines=[]
for i,s in enumerate(sirens,1):
    lines.append(get(s)); time.sleep(0.2)
    if i%50==0: print(i,'/',len(sirens),flush=True)
new=RAW/f'sirene_api_{datetime.date.today()}.psv'; new.write_text('\n'.join(lines)+'\n',encoding='utf-8')
if new!=old: old.rename(RAW/('_archive_'+old.name))
print('écrit',new)
