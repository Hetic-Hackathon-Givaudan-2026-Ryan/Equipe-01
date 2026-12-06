"""Contrôles de cohérence des fichiers livrés (à lancer après run_all.py)."""
import json, sqlite3
from pathlib import Path
import numpy as np, pandas as pd, pytest
OUT=Path(__file__).resolve().parents[1]/'output'
C5=['c1_potentiel_30','c2_budget_20','c3_timing_20','c4_faisabilite_15','c5_dynamique_15']
@pytest.fixture(scope='module')
def f():
    c=pd.read_csv(OUT/'prospects_givaudan_v13.csv',dtype={'siren':str})
    x=pd.read_excel(OUT/'prospects_givaudan_v13.xlsx',sheet_name='Prospects',dtype={'siren':str})
    j=json.loads((OUT/'prospects_givaudan_v13.json').read_text(encoding='utf-8'))
    m=pd.read_csv(OUT/'dataset_ml_givaudan_v13.csv',dtype={'siren':str})
    con=sqlite3.connect(OUT/'prospects_givaudan_v13.db'); q=pd.read_sql('select * from prospects order by rang',con); con.close()
    return c,x,j,m,q
def test_meme_nombre_de_lignes(f):
    c,x,j,m,q=f; assert len(c)==len(x)==len(j)==len(m)==len(q)>0
def test_siren_unique_9_chiffres(f):
    c=f[0]; assert c.siren.is_unique and c.siren.str.fullmatch(r'\d{9}').all()
def test_pas_de_doublon(f):
    assert not f[0].duplicated(['nom','ville']).any()
def test_meme_ordre_partout(f):
    c,x,j,m,q=f; assert c.siren.tolist()==x.siren.tolist()==[i['siren'] for i in j]==m.siren.tolist()==q.siren.tolist()
def test_meme_score_partout(f):
    c,x,j,m,q=f
    for s in (x.score_givaudan_100,[i['score']['total'] for i in j],m.score_givaudan_100,q.score_givaudan_100): assert np.allclose(c.score_givaudan_100,s)
def test_somme_et_bornes_des_criteres(f):
    c=f[0]; assert np.allclose(c[C5].sum(axis=1),c.score_givaudan_100,atol=0.06)
    for col,mx in zip(C5,(30,20,20,15,15)): assert c[col].between(0,mx).all()
def test_json_axes(f):
    for i in f[2]: assert abs(sum(a['value'] for a in i['score']['axes'])-i['score']['total'])<0.06
def test_tri_et_rangs(f):
    c=f[0]; assert c.score_givaudan_100.is_monotonic_decreasing and (c.rang.values==np.arange(1,len(c)+1)).all()
    rc=c.rang_commercial.dropna(); assert (rc.values==np.arange(1,len(rc)+1)).all()
def test_une_tete_par_groupe(f):
    c=f[0]; assert (c.groupby('groupe').tete_de_groupe.sum()==1).all()
    lc=c[c.rang_commercial.notna()]; assert ((lc.tete_de_groupe==1)&(lc.statut!='A_TRANCHER_PRODUCT')).all()
def test_perimetre_agro_et_exclus(f):
    c=f[0]; assert c.naf.str.match(r'^1[01]\.').all()
    assert not c.siren.isin(['534948617','301522900','437485758','440370922']).any()
def test_labels_ml_vides(f):
    m=f[3]; assert m[['contacte','rdv_obtenu','projet_ouvert']].isna().all().all()
def test_pdf_existe():
    assert (OUT/'methodologie_prospects_givaudan_v13.pdf').stat().st_size>20000
