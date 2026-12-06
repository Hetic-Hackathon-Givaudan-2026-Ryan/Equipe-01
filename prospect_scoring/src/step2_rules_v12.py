import sys, math, re, csv, copy
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; RAW=ROOT/'data'/'raw'; INT=ROOT/'data'/'interim'; OUTD=ROOT/'output'
INT.mkdir(parents=True,exist_ok=True); OUTD.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(__import__('pathlib').Path(__file__).resolve().parent)); from engine import *
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from urllib.parse import urlparse
SRC=str(INT/'scores_prospects_v11.xlsx'); OUT=str(INT)+'/'
df=pd.read_excel(SRC,sheet_name='Scores',dtype={'SIREN':str})
f=parse(df); df=pd.concat([df,f],axis=1)
log=[]
def L(nom,ch,old,new,why): log.append([nom,ch,str(old),str(new),why])
# --- corrections de données
i=df.index[df.Nom=='SILL'][0]
L('SILL','Montant_total_MEur',df.at[i,'Montant_total_MEur'],4.0,'40 M€ = prêt BEI 2019 (hors 12 mois); 2026: ligne skyr Malo 4 M€ (LJDE 2134494) + réorganisation capital (LJDE 2109621)')
df.at[i,'Montant_total_MEur']=4.0; df.at[i,'Nb_evenements']=2; df.at[i,'Nb_evenements_montant']=1
i=df.index[df.Nom=='VANDENCASTEELE'][0]
L('VANDENCASTEELE','Montant_total_MEur',df.at[i,'Montant_total_MEur'],15.0,'LJDE brève 2146527: chantier Bailleul 15 M€')
df.at[i,'Montant_total_MEur']=15.0
i=df.index[df.Nom=='DUMORTIER FRERES'][0]
L('DUMORTIER FRERES','CA_MEur',df.at[i,'CA_MEur'],30.5,'CA 2024 publié 30 542 k€ (Xerfi, SIREN 885782797) au lieu du CA estimé')
df.at[i,'CA_MEur']=30.5; df.at[i,'CA_estime']=0; df.at[i,'Tranche_effectif']=np.nan
df.at[i,'Source_Taille']='CA publié 2024 (Xerfi, fiche SIREN 885782797)'
# --- exclusion
excl=df[df.Nom=='LEGAL'].copy(); excl['Motif_exclusion']="SIREN 440370922 liquidé (lejournaldesentreprises.com/entreprise/legal). Marque reprise par Méo-Fichaux, déjà dans la liste."
df=df[df.Nom!='LEGAL'].reset_index(drop=True); L('LEGAL','ligne','présente','exclue',excl.Motif_exclusion.iloc[0])
# --- recalcul complet par les règles
old=df[['Fit_35','Taille_15','Innovation_10','Opportunite_30','Score_Total_100','Rang','Rang_Givaudan','Score_Givaudan_100']].copy()
df['Fit_35']=df.NAF.map(fit); df['Taille_15']=df.CA_MEur.map(taille); df['Innovation_10']=df.Nb_signaux.map(innov)
oo=[opp(a,b,c) for a,b,c in zip(df.Nb_evenements,df.Nb_evenements_montant,df.Montant_total_MEur)]
df['Opportunite_30']=[o[0] for o in oo]; df['Accessibilite_10']=4
df['Score_Total_100']=(df.Fit_35+df.Taille_15+df.Innovation_10+df.Opportunite_30+df.Accessibilite_10).round(1)
df['Score_relatif_100']=np.minimum(100,(100*df.Score_Total_100/85).round(1))
df['Potentiel_50']=df.Fit_35+df.Taille_15; df['Timing_30']=df.Opportunite_30; df['Dynamique_20']=2*df.Innovation_10
df['Score_Givaudan_100']=(df.Potentiel_50+df.Timing_30+df.Dynamique_20).round(1)
# justifications regénérées (même format)
def jt(r):
    if r.CA_estime: return f"CA estimé {r.CA_MEur:g} M€ (médiane de la tranche d'effectif {r.Tranche_effectif} dans ces 299 lignes): {r.Taille_15}/15"
    return f"CA {r.CA_MEur:.1f} M€: {r.Taille_15}/15 (formule 0,28 + 4,98 × log10(CA), arrondi standard)"
def ji(r): return f"{r.Nb_signaux} signal(aux) collecté(s): {r.Innovation_10}/10 (règle 5/7/8/9)"
def jo(r,o):
    if r.Nb_evenements_montant>0: return f"{r.Nb_evenements} evenement(s) E dont {r.Nb_evenements_montant} avec montant publie; total {r.Montant_total_MEur:g} M€ -> indice log {o[1]} (plafond fixe 150 M€) -> {r.Opportunite_30} pts (0,30 x indice)"
    if r.Nb_evenements>0: return f"{r.Nb_evenements} evenement(s) E sans montant publie -> {r.Opportunite_30} pts (12 x nb/3, plafond 12)"
    return r.Justification_Opportunite
for k,r in df.iterrows():
    for col,new,jcol,fn in [('Taille_15',r.Taille_15,'Justification_Taille',jt),('Innovation_10',r.Innovation_10,'Justification_Innovation',ji)]:
        if abs(new-old.at[k,col])>0.05 or r.Nom=='DUMORTIER FRERES':
            L(r.Nom,col,old.at[k,col],new,'recalcul par la règle documentée'); df.at[k,jcol]=fn(r)
    if abs(r.Opportunite_30-old.at[k,'Opportunite_30'])>0.05:
        L(r.Nom,'Opportunite_30',old.at[k,'Opportunite_30'],r.Opportunite_30,'recalcul après correction du montant'); df.at[k,'Justification_Opportunite']=jo(r,oo[k])
# --- rangs
df['_r10']=old['Rang'].values
df=df.sort_values(['Score_Total_100','_r10'],ascending=[False,True]).reset_index(drop=True); df=df.drop(columns=['_r10'])
df['Rang']=np.arange(1,len(df)+1)
g=df.sort_values(['Score_Givaudan_100','Rang'],ascending=[False,True]).index
df.loc[g,'Rang_Givaudan']=np.arange(1,len(df)+1); df['Rang_Givaudan']=df.Rang_Givaudan.astype(int)
# --- groupes
dom=df.URL_Site_Officiel.map(lambda u: urlparse(u).netloc.replace('www.','') if isinstance(u,str) and u.startswith('http') else None)
cnt=dom.value_counts()
df['Groupe']=[d if isinstance(d,str) and cnt.get(d,0)>1 else n for d,n in zip(dom,df.Nom)]
df.loc[df.Nom.isin(['MEO-FICHAUX (LONGCOURS)','MEO SOC']),'Groupe']='Méo-Fichaux'
df['Taille_groupe']=df.groupby('Groupe').Nom.transform('count')
df['Tete_de_groupe']=(df.groupby('Groupe').Rang.transform('min')==df.Rang).astype(int)
# --- qualité
df['Source_evenement_trouvee']=((df.Nb_evenements==0)|(df.URL_Source_Opportunite!='NON TROUVE')).astype(int)
df['Date_evenement_verifiee']=1; df.loc[df.Nom.isin(['GYMA SAS',"LES JARDINS DE L'ORBRIE"]),'Date_evenement_verifiee']=0
df.loc[df.Nb_evenements==0,'Date_evenement_verifiee']=np.nan
df['Site_officiel_trouve']=(df.URL_Site_Officiel!='NON TROUVE').astype(int)
def status(r):
    s=[]
    if r.Source_evenement_trouvee==0: s.append('événement sans source retrouvée')
    if r.Date_evenement_verifiee==0: s.append("date d'événement à confirmer")
    if r.Taille_groupe>1: s.append(f'groupe partagé ({r.Taille_groupe} lignes)')
    if r.CA_estime: s.append('CA estimé')
    return '; '.join(s) if s else 'OK'
df['Controle_qualite']=df.apply(status,axis=1)
# corrections v11 résolues → Alerte remplacée
df=df.drop(columns=['Alerte_v11'])
# rang changes log
rk={n:r for n,r in zip(df.Nom,df.Rang)}
# --- sorties
v10=pd.read_excel(RAW/'scores_prospects_v10.xlsx',dtype={'SIREN':str})[['Nom','Rang','Score_Total_100','Rang_Givaudan']]
cmp_=v10.merge(df[['Nom','Rang','Score_Total_100','Rang_Givaudan']],on='Nom',how='left',suffixes=('_v10','_v12'))
cmp_['Delta_rang']=cmp_.Rang_v10-cmp_.Rang_v12
orig_cols=[c for c in pd.read_excel(SRC,sheet_name='Scores',nrows=0).columns if c!='Alerte_v11']
feat=['NAF','CA_MEur','CA_estime','Tranche_effectif','Nb_signaux','Nb_evenements','Nb_evenements_montant','Montant_total_MEur','Groupe','Taille_groupe','Tete_de_groupe','Source_evenement_trouvee','Date_evenement_verifiee','Site_officiel_trouve','Controle_qualite']
scores=df[orig_cols+feat]
# ML dataset
ml=pd.DataFrame({'siren':df.SIREN,'nom':df.Nom,'groupe':df.Groupe,'tete_de_groupe':df.Tete_de_groupe,'taille_groupe':df.Taille_groupe,
 'naf':df.NAF,'naf_categorie':df.NAF.map(lambda x:'coeur' if x in CORE else 'voisin' if x in NEIGH else 'autre'),
 'ca_meur':df.CA_MEur,'log10_ca':np.log10(df.CA_MEur).round(4),'ca_estime':df.CA_estime,'tranche_effectif':pd.to_numeric(df.Tranche_effectif),
 'nb_signaux':df.Nb_signaux,'nb_evenements':df.Nb_evenements,'nb_evenements_montant':df.Nb_evenements_montant,'montant_total_meur':df.Montant_total_MEur,
 'contact_connu':0,'site_officiel_trouve':df.Site_officiel_trouve,'source_evenement_trouvee':df.Source_evenement_trouvee,'date_evenement_verifiee':df.Date_evenement_verifiee,
 'fit_35':df.Fit_35,'taille_15':df.Taille_15,'innovation_10':df.Innovation_10,'opportunite_30':df.Opportunite_30,'accessibilite_10':df.Accessibilite_10,
 'score_regles_100':df.Score_Total_100,'score_givaudan_100':df.Score_Givaudan_100,'rang_regles':df.Rang,'rang_givaudan':df.Rang_Givaudan,
 'contacte':'','date_contact':'','reponse':'','rdv_obtenu':'','projet_ouvert':'','commentaire_commercial':''})
ml.to_csv(OUT+'dataset_ml_prospects_v12.csv',index=False,encoding='utf-8')
scores.to_csv(OUT+'scores_prospects_v12.csv',index=False,encoding='utf-8')
dic=[('siren','id','Identifiant unique (ne pas utiliser comme variable)'),('nom','id','Raison sociale'),('groupe','id','Groupe (site officiel partagé ou rattachement connu). Utiliser pour un split train/test PAR GROUPE'),
('tete_de_groupe','feature','1 = meilleure ligne du groupe (pour ne contacter qu\'une entité)'),('taille_groupe','feature','Nb de lignes du même groupe'),
('naf','feature','Code NAF INSEE rév.2'),('naf_categorie','feature','coeur / voisin / autre (cible Givaudan)'),('ca_meur','feature',"Chiffre d'affaires M€"),('log10_ca','feature','log10 du CA'),
('ca_estime','feature','1 = CA estimé (médiane de tranche), 0 = publié'),('tranche_effectif','feature','Tranche INSEE si CA estimé'),('nb_signaux','feature',"Signaux d'innovation"),
('nb_evenements','feature','Événements datés 12 mois'),('nb_evenements_montant','feature','Dont avec montant publié'),('montant_total_meur','feature','Montant publié cumulé M€'),
('contact_connu','feature','Constant (0) : à collecter, sinon inutile'),('site_officiel_trouve','qualite','1 = site vérifié'),('source_evenement_trouvee','qualite','0 = événement compté sans URL retrouvée'),
('date_evenement_verifiee','qualite','0 = date à confirmer, vide = pas d\'événement'),
('fit_35 … accessibilite_10','score_regles','Sous-scores calculés par les règles : FUITE si utilisés comme variables pour prédire score_regles_100'),
('score_regles_100 / score_givaudan_100 / rangs','label_provisoire','Score déterministe = fonction des features. Baseline, pas une vérité terrain'),
('contacte … commentaire_commercial','label_a_remplir','Résultat réel des actions commerciales : c\'est la vraie cible à apprendre (ex. rdv_obtenu = 1/0)')]
# workbook
wb=openpyxl.load_workbook(SRC)
for n in ['Corrections_v11']: del wb[n]
ws=wb['Scores']; hdr_font=copy.copy(ws['A1'].font); hdr_fill=copy.copy(ws['A1'].fill); body_font=copy.copy(ws['B2'].font)
wb.remove(ws); ws=wb.create_sheet('Scores',0)
def write(ws,frame,widths=None,hf=hdr_font,hfill=hdr_fill):
    ws.append(list(frame.columns))
    for row in frame.itertuples(index=False): ws.append([None if (isinstance(v,float) and v!=v) else v for v in row])
    for c in ws[1]: c.font=copy.copy(hf); c.fill=copy.copy(hfill); c.alignment=Alignment(wrap_text=True,vertical='top')
    ws.freeze_panes='C2'; ws.auto_filter.ref=ws.dimensions
    for i,col in enumerate(frame.columns,1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width=(widths or {}).get(col,min(45,max(10,len(col)+2)))
write(ws,scores,{'Nom':42,'Controle_qualite':40})
changed={l[0] for l in log}
FILL=PatternFill('solid',fgColor='FFF2CC')
for r in range(2,ws.max_row+1):
    if ws.cell(r,2).value in changed:
        for c in range(1,4): ws.cell(r,c).fill=FILL
for n,frame in [('Dataset_ML',ml),('Exclus',excl[orig_cols+['Motif_exclusion']]),('Comparaison_v10_v12',cmp_),('Journal_v12',pd.DataFrame(log,columns=['Entreprise','Champ','Ancien','Nouveau','Justification'])),('Dictionnaire_ML',pd.DataFrame(dic,columns=['Colonne','Rôle','Description']))]:
    if n in wb.sheetnames: del wb[n]
    write(wb.create_sheet(n),frame,{'Justification':80,'Description':90,'Motif_exclusion':70})
R=wb['Règles']
for row in R.iter_rows(min_row=2):
    if row[0].value=='Innovation': row[2].value='5 sans signal, 7 avec 1 signal, 8 avec 2, 9 avec 3 ou plus (appliquée strictement en v12; le plafond 7 hérité de v2 est supprimé)'
    if row[0].value=='Taille': row[2].value+=' Arrondi standard (x,5 → supérieur) appliqué en v12.'
    if row[0].value=='Rang_Givaudan': row[2].value='Rang trié par Score_Givaudan_100 décroissant, égalité départagée par le rang v12.'
R.append(['v12',None,"Tous les scores recalculés par moteur (scripts/engine.py) à partir des colonnes sources; aucune saisie manuelle. Rang: Score_Total desc, égalités départagées par le rang v10 (ordre stable). Voir Journal_v12.",'v12'])
R.append(['Groupe',None,"Groupe = domaine du site officiel s'il est partagé par ≥2 lignes, sinon la ligne elle-même (+ Méo-Fichaux/Méo Soc rattachés à la main). Tete_de_groupe = meilleur rang du groupe.",'v12'])
G=wb['Glossaire']
for row in G.iter_rows(min_row=2):
    if row[0].value=='Rang': row[1].value='Classement parmi 298 entreprises (v12)'; row[2].value='Rank among 298 companies (v12)'
    if row[0].value=='Score_relatif_100': row[1].value='100 × score ÷ 85 (référence fixe), plafonné à 100'; row[2].value='100 × score ÷ 85 (fixed reference), capped at 100'
wb.save(OUT+'scores_prospects_v12.xlsx')
print(len(log),'changes'); x=cmp_[cmp_.Delta_rang.abs()>0]; print(len(x)); print(x.reindex(x.Delta_rang.abs().sort_values(ascending=False).index).head(15).to_string())
