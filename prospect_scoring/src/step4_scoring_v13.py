"""Pipeline v13 – prospects Givaudan, 5 critères officiels. Aucune saisie manuelle de score."""
import sys, re, math, json, sqlite3
import numpy as np, pandas as pd
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; RAW=ROOT/'data'/'raw'; INT=ROOT/'data'/'interim'; OUTD=ROOT/'output'
INT.mkdir(parents=True,exist_ok=True); OUTD.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parent)); from engine import fit, taille, innov, opp, CORE, NEIGH
from urllib.parse import urlparse
OUT=str(INT)+'/'
DATE=sorted(RAW.glob('sirene_api_*.psv'))[-1].stem.split('_')[-1]
v12=pd.read_excel(INT/'scores_prospects_v12.xlsx',sheet_name='Scores',dtype={'SIREN':str})
gl=pd.read_excel(INT/'scores_prospects_v12.xlsx',sheet_name='Glossaire'); NAFLAB=dict(zip(gl.iloc[:,0],gl.iloc[:,1]))
NAFLAB.update({'10.85Z':'Fabrication de plats préparés'})
api=pd.read_csv(sorted(RAW.glob('sirene_api_*.psv'))[-1],sep='|',header=None,dtype=str,keep_default_na=False,
  names=['siren','etat','naf','tranche','categorie','annee_creation','ville','departement','bio','mission','epv','nb_etab','nb_dir','finances'])
api=api.drop_duplicates('siren',keep='last').set_index('siren')
bod=json.load(open(sorted(RAW.glob('bodacc_*.json'))[-1],encoding='utf-8'))
journal=[]
def J(siren,nom,champ,av,ap,src): journal.append(dict(siren=siren,nom=nom,champ=champ,avant=str(av),apres=str(ap),source=src))
# ---------- 1. Correction SIREN (homonymes)
FIX={"502108236":"393025697","991368457":"327280368","442024691":"387744493","890767346":"094131885","484040951":"045750817","523740215":"380712356","108481573":"450157730","498538693":"393891825"}
d=v12.copy()
for i,r in d.iterrows():
    if r.SIREN in FIX:
        J(FIX[r.SIREN],r.Nom,'siren',r.SIREN,FIX[r.SIREN],f"API recherche-entreprises: {r.SIREN} = autre entreprise (NAF {api.loc[r.SIREN,'naf']}, {api.loc[r.SIREN,'ville']}); {FIX[r.SIREN]} = {r.Nom}, NAF {api.loc[FIX[r.SIREN],'naf']}, {api.loc[FIX[r.SIREN],'ville']}")
        d.at[i,'SIREN']=FIX[r.SIREN]
# ---------- 2. Exclusions
EXCL={'534948617':"Liquidation judiciaire prononcée le 01/12/2025 (BODACC, tribunal de commerce d'Évry)"}
for s,v in bod.items():
    if v[3]=='exclure' and s not in EXCL: EXCL[s]=f"BODACC {v[1]} : {v[2]}"
excl=d[d.SIREN.isin(EXCL)].copy(); excl['motif_exclusion']=excl.SIREN.map(EXCL)
legal=pd.read_excel(INT/'scores_prospects_v12.xlsx',sheet_name='Exclus',dtype={'SIREN':str})
for _,r in excl.iterrows(): J(r.SIREN,r.Nom,'ligne','prospect','exclu',r.motif_exclusion)
d=d[~d.SIREN.isin(EXCL)].reset_index(drop=True)
assert d.SIREN.is_unique
# ---------- 3. Données officielles
def lastfin(s):
    best=None
    for p in filter(None,s.split(';')):
        y,ca,rn=p.split(':'); ca=float(ca) if ca else None; rn=float(rn) if rn else None
        if best is None or int(y)>best[0]: best=(int(y),ca,rn)
    return best
TR={'00':'0','01':'1-2','02':'3-5','03':'6-9','11':'10-19','12':'20-49','21':'50-99','22':'100-199','31':'200-249','32':'250-499','41':'500-999','42':'1000-1999','51':'2000-4999','52':'5000-9999','53':'10000+','NN':'non renseigné','':'non renseigné'}
rows=[]
for _,r in d.iterrows():
    a=api.loc[r.SIREN]; f=lastfin(a.finances)
    ca_pack=r.CA_MEur; est=bool(r.CA_estime)
    ca_api=f[1]/1e6 if f and f[1] else None; rn_api=f[2]/1e6 if f and f[2] is not None else None; y=f[0] if f else None
    if ca_api and ca_api>0 and (y>=2022 or est):
        ca,ca_src,ca_y=ca_api,'API data.gouv (comptes publiés)',y
        if abs(ca-ca_pack)/ca_pack>0.02: J(r.SIREN,r.Nom,'ca_meur',round(ca_pack,1),round(ca,1),f'comptes {y} (API recherche-entreprises)')
    elif est: ca,ca_src,ca_y=ca_pack,"Estimation (médiane de la tranche d'effectif)",None
    else: ca,ca_src,ca_y=ca_pack,'Pack de données (CA publié)',y if (ca_api and abs(ca_api-ca_pack)/ca_pack<0.02) else None
    rows.append(dict(siren=r.SIREN,etat_insee=a.etat,naf=a.naf,tranche_code=a.tranche,tranche_effectif=TR.get(a.tranche,a.tranche),categorie_entreprise=a.categorie or None,
        annee_creation=int(a.annee_creation) if a.annee_creation else None,ville=a.ville.title() if a.ville else None,departement=a.departement or None,
        est_bio=int(a.bio),societe_a_mission=int(a.mission),entreprise_patrimoine_vivant=int(a.epv),nb_etablissements=int(a.nb_etab) if a.nb_etab else None,
        ca_meur=round(ca,2),ca_annee=ca_y,ca_source=ca_src,ca_estime=int(ca_src.startswith('Estimation')),
        resultat_net_meur=round(rn_api,2) if rn_api is not None else None,finances_annee=y))
x=pd.DataFrame(rows); d=pd.concat([d.reset_index(drop=True),x.drop(columns='siren')],axis=1)
for i,r in d.iterrows():
    if r.naf!=r.NAF: J(r.SIREN,r.Nom,'naf',r.NAF,r.naf,'NAF actuel de l\'unité légale (API)')
# ---------- 4. Nettoyage des noms
def clean(n):
    n=re.sub(r'\(MODIF:.*?\)','',n); n=re.sub(r'\s*\(\)\s*','',n)
    parts=re.findall(r'\(([^()]*)\)',n); base=re.sub(r'\s*\([^()]*\)','',n).strip()
    base=base.strip(' -')
    good=[p for p in parts if p.strip() and p.upper()!=base.upper() and len(p)<=40 and not any(k in p for k in (' - ',',',';','CF OBSERV'))]
    out=base+(f' ({good[0]})' if good else '')
    return re.sub(r'\s+',' ',out).strip(' -')
d['nom_officiel']=d.Nom
d['nom']=d.Nom.map(clean)
# ---------- 5. Groupes
dom=d.URL_Site_Officiel.map(lambda u: urlparse(u).netloc.replace('www.','') if isinstance(u,str) and u.startswith('http') else None)
G={'Méo-Fichaux':r'^MEO','Sill':r'^SILL','Lallemand':r'^LALLEMAND','Marie':r'^MARIE( SURGELES)?$','Suntory (Orangina)':r'ORANGINA','Froneri':r'FRONERI','Havea':r'HAVEA','St Michel':r'^ST MICHEL',
   'Nestlé Waters':r'NESTLE WATERS','Bel':r'(^BEL \(|FROMAGERIES BEL)','Coca-Cola Europacific Partners':r'COCA'}
def grp(n,dm):
    for g,p in G.items():
        if re.search(p,n): return g
    return dm
d['_dom']=[grp(n,dm) for n,dm in zip(d.Nom,dom)]
cnt=d._dom.value_counts()
d['groupe']=[g if isinstance(g,str) and cnt.get(g,0)>1 else n for g,n in zip(d._dom,d.nom)]
d['taille_groupe']=d.groupby('groupe').siren.transform('count') if 'siren' in d else d.groupby('groupe').SIREN.transform('count')
# ---------- 6. Concurrents
COMP={'622980027':('McCormick (+ Unilever Foods)','direct','A_TRANCHER_PRODUCT',"Activité avec Concurrent McCormick détectée : concurrent de Givaudan sur les arômes ; fusion avec Unilever Foods annoncée le 31/03/2026 (clôture prévue mi-2027)."),
 '308235175':('Symrise','direct','A_TRANCHER_PRODUCT',"Activité avec Concurrent Symrise détectée : Diana Food appartient à Symrise (à confirmer par source officielle)."),
 '582141990':('Prova','partiel','A_VERIFIER',"Activité avec Concurrent potentiel détectée : Prova produit arômes et extraits (vanille, cacao, café)."),
 '405720194':('Lallemand','partiel','A_VERIFIER',"Activité avec Concurrent potentiel détectée : extraits de levure (arômes salés)."),
 '818343600':('Lallemand','faible','A_VERIFIER',"Groupe Lallemand (cultures) : recouvrement faible, à confirmer."),
 '417889573':("Innov'ia / Adisseo",'faible','A_VERIFIER',"Encapsulation à façon : partenaire ou concurrent sur l'encapsulation d'arômes, à confirmer."),
 '349069047':('Lesaffre (Biospringer)','partiel','A_VERIFIER',"Activité avec Concurrent potentiel détectée : extraits de levure Lesaffre/Biospringer (arômes salés)."),
 '890708365':('Oterra','partiel','A_VERIFIER',"Activité avec Concurrent potentiel détectée : colorants naturels (concurrence l'offre couleurs Givaudan/Naturex)."),
 '344770870':('Nexira','partiel','A_VERIFIER',"Ingrédients naturels (gommes, extraits) : recouvrement partiel, à confirmer."),
 '381523901':('Indena','partiel','A_VERIFIER',"Extraits botaniques : recouvrement partiel avec l'offre extraits/actifs, à confirmer.")}
d['concurrent']=d.SIREN.map(lambda s: COMP.get(s,(None,))[0]); d['niveau_concurrence']=d.SIREN.map(lambda s: COMP.get(s,(None,'aucun'))[1])
d['statut']=d.SIREN.map(lambda s: COMP.get(s,(None,None,'PROSPECT'))[2]); d['note_fiche_concurrent']=d.SIREN.map(lambda s: COMP.get(s,(None,)*4)[3])
d['procedure_collective_recente']=d.SIREN.map(lambda s: f"{bod[s][1]} : {bod[s][2]}" if s in bod else None)
# ---------- 7. Les 5 critères Givaudan
FITF={29:1.0,27:0.75,24:0.4}
REG={'10.82Z':1.0,'10.72Z':1.0,'10.52Z':1.0,'11.07B':1.0,'10.84Z':0.9,'10.85Z':0.9,'10.51D':0.8,'10.89Z':0.8,'10.83Z':0.7,'10.86Z':0.6,'10.51C':0.5,'10.32Z':0.5,'11.01Z':0.5,'11.07A':0.3}
REGTXT={1.0:'application aromatique courante',0.9:'application courante',0.8:'application fréquente (selon produits)',0.7:'cafés/thés aromatisés possibles, purs non',0.6:"diététique possible, infantile très restreint",0.5:'restreint (AOP/IG, jus 100 %, spiritueux IG)',0.3:'eau minérale naturelle : aucun ajout autorisé'}
def capf(t): return 1.0 if t in ('21','22','31','32','41','42','51','52','53') else 0.6 if t in ('11','12') else 0.3
def margef(m): return 1.0 if m>=0.08 else 0.8 if m>=0.04 else 0.55 if m>=0.01 else 0.3 if m>=0 else 0.0
recs=[]
for _,r in d.iterrows():
    F=fit(r.naf); T=taille(r.ca_meur); I=innov(r.Nb_signaux); O,_i=opp(r.Nb_evenements,r.Nb_evenements_montant,r.Montant_total_MEur)
    sizef=(T-3)/12
    c1=round(18*FITF[F]+12*sizef,1)
    fin_ok = r.resultat_net_meur is not None and r.finances_annee is not None and r.finances_annee>=2021 and not pd.isna(r.resultat_net_meur)
    if fin_ok and r.ca_source.startswith('API') and r.ca_meur>0:
        m=r.resultat_net_meur/r.ca_meur; mf=margef(m); c2src='réel'
    elif fin_ok: m=None; mf=0.6 if r.resultat_net_meur>0 else 0.1; c2src='partiel (résultat net sans CA publié)'
    else: m=None; mf=0.5; c2src='neutre (finances non publiées)'
    pc=bod.get(r.SIREN)
    if pc and pc[3]=='alerte': mf=0.0; c2src+=' ; redressement judiciaire en cours'
    elif pc and pc[3]=='plan': mf=min(mf,0.3); c2src+=' ; plan de sauvegarde/redressement'
    c2=round(10*mf+10*sizef,1)
    c3=round(20*O/30,1)
    reg=REG.get(r.naf,0.6); cap=capf(r.tranche_code); c4=round(15*(0.7*reg+0.3*cap),1)
    c5=round(15*(0.6*(I-5)/4+0.4*min(1,r.Nb_evenements/3)),1)
    tot=round(c1+c2+c3+c4+c5,1)
    recs.append(dict(fit_35=F,taille_15=T,innovation_10=I,opportunite_30=O,
        c1_potentiel_30=c1,c2_budget_20=c2,c3_timing_20=c3,c4_faisabilite_15=c4,c5_dynamique_15=c5,score_givaudan_100=tot,
        marge_nette_pct=round(100*m,1) if m is not None else None,c2_source=c2src,c4_regle=REGTXT[reg],
        score_v7_100=round(F+T+I+O+4,1)))
d=pd.concat([d,pd.DataFrame(recs)],axis=1)
def fiab(r):
    pts=(r.ca_estime==0)+(r.c2_source.startswith('réel'))+(r.Source_evenement_trouvee==1)+(r.Site_officiel_trouve==1)
    return 'élevée' if pts==4 else 'moyenne' if pts>=2 else 'faible'
d['fiabilite']=d.apply(fiab,axis=1)
d['couverture_criteres']=d.apply(lambda r: f"{3+r.c2_source.startswith('réel')}/5 réels + C4 proxy",axis=1)
# ---------- 8. Rangs
d=d.sort_values(['score_givaudan_100','score_v7_100','Rang'],ascending=[False,False,True]).reset_index(drop=True)
d['rang']=np.arange(1,len(d)+1)
d['tete_de_groupe']=(d.groupby('groupe').rang.transform('min')==d.rang).astype(int)
DOMN={'sodiaal.coop':'Sodiaal','lactalis.fr':'Lactalis','sources-alma.com':'Alma (Cristaline)','savencia.com':'Savencia','biscuits-bouvard.com':'Bouvard','lsdh.fr':'LSDH','cfrcheese.com':'CF&R','groupe-bel.com':'Bel'}
lab={g:DOMN[g] if g in DOMN else (g if (' ' in g or not '.' in g) and not re.search(r'\.(fr|com|coop|net)$',g) else d[(d.groupe==g)&(d.tete_de_groupe==1)].nom.iloc[0].split(' (')[0].title()) for g in d.groupe.unique()}
d['groupe']=d.groupe.map(lab)
mask=(d.tete_de_groupe==1)&(d.statut!='A_TRANCHER_PRODUCT')
d['rang_commercial']=pd.NA; d.loc[mask,'rang_commercial']=np.arange(1,mask.sum()+1)
def qc(r):
    s=[]
    if r.ca_estime: s.append('CA estimé')
    if r.c2_source!='réel': s.append('budget: '+r.c2_source)
    if r.Source_evenement_trouvee==0: s.append('événement sans source')
    if r.Date_evenement_verifiee==0 and r.Nb_evenements>0: s.append('date événement à confirmer')
    if r.taille_groupe>1: s.append(f'groupe {r.groupe} ({r.taille_groupe} entités)')
    if r.statut!='PROSPECT': s.append(r.statut)
    if isinstance(r.procedure_collective_recente,str): s.append('procédure collective: '+r.procedure_collective_recente)
    return '; '.join(s) or 'OK'
d['controle_qualite']=d.apply(qc,axis=1)
def why(r):
    if r.Nb_evenements_montant>0: return f"{r.Montant_total_MEur:g} M€ d'investissement publié sur 12 mois ({r.Nb_evenements} événement(s))."
    if r.Nb_evenements>0: return f"{r.Nb_evenements} événement(s) daté(s) sur 12 mois, sans montant publié."
    return f"{NAFLAB.get(r.naf,r.naf)} — aucun événement récent trouvé."
d['pourquoi']=d.apply(why,axis=1)
d['naf_libelle']=d.naf.map(lambda n: NAFLAB.get(n,n)); d['naf_categorie']=d.naf.map(lambda n:'cœur de cible' if n in CORE else 'secteur voisin' if n in NEIGH else 'autre')
def site(u): return u if isinstance(u,str) and u.startswith('http') else None
P=pd.DataFrame({
 'rang':d.rang,'rang_commercial':d.rang_commercial,'siren':d.SIREN,'nom':d.nom,'nom_officiel':d.nom_officiel,'groupe':d.groupe,'taille_groupe':d.taille_groupe,'tete_de_groupe':d.tete_de_groupe,
 'statut':d.statut,'concurrent':d.concurrent,'niveau_concurrence':d.niveau_concurrence,'note_fiche_concurrent':d.note_fiche_concurrent,
 'ville':d.ville,'departement':d.departement,'naf':d.naf,'naf_libelle':d.naf_libelle,'naf_categorie':d.naf_categorie,'categorie_entreprise':d.categorie_entreprise,'tranche_effectif':d.tranche_effectif,'annee_creation':d.annee_creation,
 'ca_meur':d.ca_meur,'ca_annee':d.ca_annee,'ca_source':d.ca_source,'ca_estime':d.ca_estime,'resultat_net_meur':d.resultat_net_meur,'marge_nette_pct':d.marge_nette_pct,'finances_annee':d.finances_annee,
 'est_bio':d.est_bio,'nb_signaux_innovation':d.Nb_signaux,'nb_evenements_12m':d.Nb_evenements,'nb_evenements_montant':d.Nb_evenements_montant,'montant_publie_meur':d.Montant_total_MEur,
 'c1_potentiel_30':d.c1_potentiel_30,'c2_budget_20':d.c2_budget_20,'c3_timing_20':d.c3_timing_20,'c4_faisabilite_15':d.c4_faisabilite_15,'c5_dynamique_15':d.c5_dynamique_15,'score_givaudan_100':d.score_givaudan_100,
 'c2_source':d.c2_source,'c4_regle':d.c4_regle,'fiabilite':d.fiabilite,'couverture_criteres':d.couverture_criteres,'pourquoi':d.pourquoi,
 'score_v7_100':d.score_v7_100,'fit_35':d.fit_35,'taille_15':d.taille_15,'innovation_10':d.innovation_10,'opportunite_30':d.opportunite_30,
 'site_web':d.URL_Site_Officiel.map(site),'url_fiche_officielle':'https://annuaire-entreprises.data.gouv.fr/entreprise/'+d.SIREN,
 'url_source_evenement':d.URL_Source_Opportunite.map(lambda u: u if isinstance(u,str) and 'http' in u else None),'url_source_innovation':d.URL_Source_Innovation.map(lambda u: u if isinstance(u,str) and 'http' in u else None),
 'source_evenement_trouvee':d.Source_evenement_trouvee,'date_evenement_verifiee':d.Date_evenement_verifiee,'procedure_collective_recente':d.procedure_collective_recente,'controle_qualite':d.controle_qualite,'date_extraction':DATE})
X=excl.assign(siren=excl.SIREN,nom=excl.Nom.map(clean))[['siren','nom','motif_exclusion']]
X=pd.concat([X,pd.DataFrame([{'siren':'440370922','nom':'LEGAL','motif_exclusion':'Entreprise liquidée ; marque Legal reprise par Méo-Fichaux (déjà dans la liste)'}])],ignore_index=True)
old=pd.read_excel(INT/'scores_prospects_v12.xlsx',sheet_name='Journal_v12',dtype=str).fillna('')
o11=pd.read_excel(INT/'scores_prospects_v12.xlsx',sheet_name='Journal_v11',dtype=str).fillna('')
n2s=dict(zip(v12.Nom,v12.SIREN)); n2s.update({'LEGAL':'440370922'})
fx=lambda s: FIX.get(s,s)
JJ=pd.concat([pd.DataFrame({'version':'v11','siren':o11.Entreprise.map(n2s).map(fx),'nom':o11.Entreprise,'champ':o11.Colonne,'avant':o11['Ancienne valeur'],'apres':o11['Nouvelle valeur'],'source':o11['Source / justification']}),
 pd.DataFrame({'version':'v12','siren':old.Entreprise.map(n2s).map(fx),'nom':old.Entreprise,'champ':old.Champ,'avant':old.Ancien,'apres':old.Nouveau,'source':old.Justification}),
 pd.DataFrame(journal).assign(version='v13')],ignore_index=True)[['version','siren','nom','champ','avant','apres','source']]
JJ=JJ.drop_duplicates()
journal=JJ.to_dict('records')
P.to_pickle(INT/'_P.pkl'); X.to_pickle(INT/'_X.pkl'); pd.DataFrame(journal).to_pickle(INT/'_J.pkl')
print(P.shape, P.siren.is_unique, P.statut.value_counts().to_dict()); print(P.head(15)[['rang','rang_commercial','nom','groupe','score_givaudan_100','c1_potentiel_30','c2_budget_20','c3_timing_20','c4_faisabilite_15','c5_dynamique_15','fiabilite']].to_string())
print(P.c2_source.value_counts().to_dict(), P.fiabilite.value_counts().to_dict(), len(journal))
