"""Rafraîchit data/raw/bodacc_<date>.json : procédures collectives depuis 2021 (BODACC, opendatasoft).
Classement : liquidation -> 'exclure' ; redressement/sauvegarde sans plan -> 'alerte' ; plan arrêté -> 'plan'."""
import time, json, datetime, urllib.request, urllib.parse
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]; RAW=ROOT/'data'/'raw'
sirens=pd.read_csv(sorted(RAW.glob('sirene_api_*.psv'))[-1],sep='|',header=None,dtype=str,keep_default_na=False)[0].tolist()
B='https://bodacc-datadila.opendatasoft.com/api/explore/v2.1/catalog/datasets/annonces-commerciales/records'
out={}
for i,s in enumerate(sirens,1):
    q=urllib.parse.urlencode({'where':f'registre like "{s}" and familleavis="collective" and dateparution>=date\'2021-01-01\'','order_by':'dateparution desc','limit':10,'select':'dateparution,jugement'})
    for t in range(3):
        try:
            with urllib.request.urlopen(B+'?'+q,timeout=20) as r: j=json.load(r); break
        except Exception: time.sleep(2)
    if j.get('total_count'):
        nat=[(x['dateparution'],(json.loads(x.get('jugement') or '{}').get('nature') or '')) for x in j['results']]
        txt=' | '.join(f'{d} {n}' for d,n in nat).lower()
        act='exclure' if 'liquidation judiciaire' in txt else 'plan' if 'plan de' in txt else 'alerte'
        out[s]=[j['total_count'],nat[0][0],nat[0][1] or 'voir BODACC',act]
    time.sleep(0.15)
    if i%50==0: print(i,'/',len(sirens),flush=True)
new=RAW/f'bodacc_{datetime.date.today()}.json'; json.dump(out,open(new,'w',encoding='utf-8'),ensure_ascii=False,indent=1)
print(len(out),'entreprises avec procédure ->',new,'(vérifier le classement à la main avant diffusion)')
