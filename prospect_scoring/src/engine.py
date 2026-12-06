import re, math, pandas as pd, numpy as np
CORE='11.07B 10.32Z 10.51C 10.51D 10.52Z 10.82Z 10.72Z 10.84Z'.split()
NEIGH='10.85Z 10.86Z 10.83Z 11.07A 11.01Z 10.89Z'.split()
def rnd(x): return math.floor(x+0.5)
def fit(naf): return 29 if naf in CORE else 27 if naf in NEIGH else 24
def taille(ca): return 3 if ca is None or ca!=ca else int(min(15,max(3,rnd(0.28+4.98*math.log10(ca)))))
def innov(n): return 5 if n==0 else 7 if n==1 else 8 if n==2 else 9
def opp(n_ev,n_amt,tot):
    if n_amt>0 and tot>0:
        idx=min(100,100*math.log(tot/0.1)/math.log(1500)); return round(0.3*idx,1),round(idx)
    if n_ev>0: return round(min(12,12*n_ev/3),1),None
    return 0.0,None
def parse(df):
    f=pd.DataFrame(index=df.index)
    f['NAF']=df.Justification_Fit.str.extract(r'NAF (\S+)')[0]
    f['CA_MEur']=df.Justification_Taille.str.extract(r'CA (?:estimé )?([\d.]+) M€')[0].astype(float)
    f['CA_estime']=df.Justification_Taille.str.contains('estimé').astype(int)
    f['Tranche_effectif']=df.Justification_Taille.str.extract(r"tranche d'effectif (\d+)")[0]
    f['Nb_signaux']=df.Justification_Innovation.str.extract(r'^(\d+) signal')[0].astype(int)
    j=df.Justification_Opportunite
    f['Nb_evenements']=j.str.extract(r'^(\d+) evenement')[0].fillna(0).astype(int)
    f['Nb_evenements_montant']=j.str.extract(r'dont (\d+) avec montant')[0].fillna(0).astype(int)
    f['Montant_total_MEur']=j.str.extract(r'total ([\d.]+) M€')[0].astype(float).fillna(0.0)
    return f
