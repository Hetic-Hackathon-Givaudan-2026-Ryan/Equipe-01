import pandas as pd, numpy as np, json, sqlite3, openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; RAW=ROOT/'data'/'raw'; INT=ROOT/'data'/'interim'; OUTD=ROOT/'output'
INT.mkdir(parents=True,exist_ok=True); OUTD.mkdir(parents=True,exist_ok=True)
O=str(OUTD)+'/'; I=str(INT)+'/'
P=pd.read_pickle(I+'_P.pkl')
for c in P.columns:
    if not pd.api.types.is_numeric_dtype(P[c]): P[c]=P[c].astype(object).where(P[c].notna(),None)
X=pd.read_pickle(I+'_X.pkl'); Jr=pd.read_pickle(I+'_J.pkl')
DATE=sorted((ROOT/'data'/'raw').glob('sirene_api_*.psv'))[-1].stem.split('_')[-1]; V='v13'
# ---------- dictionnaire
DIC=[('rang','int','Rang global par score_givaudan_100 (1 = meilleur)'),('rang_commercial','int','Rang parmi les têtes de groupe hors concurrents directs : la liste à appeler'),
('siren','str(9)','Identifiant unique INSEE (clé primaire)'),('nom','str','Nom d’affichage nettoyé'),('nom_officiel','str','Dénomination officielle (registre)'),
('groupe','str','Groupe (site officiel partagé ou rattachement connu) ; = nom si entité seule'),('taille_groupe','int','Nb d’entités du groupe dans la base'),('tete_de_groupe','0/1','1 = meilleure entité du groupe'),
('statut','str','PROSPECT / A_VERIFIER (concurrent partiel) / A_TRANCHER_PRODUCT (concurrent direct)'),('concurrent','str','Concurrent de Givaudan détecté'),('niveau_concurrence','str','direct / partiel / faible / aucun'),('note_fiche_concurrent','str','Note à afficher sur la fiche'),
('ville','str','Commune du siège (INSEE)'),('departement','str','Département du siège'),('naf','str','Code NAF rév.2 actuel (INSEE)'),('naf_libelle','str','Libellé NAF'),('naf_categorie','str','cœur de cible / secteur voisin / autre'),
('categorie_entreprise','str','PME / ETI / GE (INSEE)'),('tranche_effectif','str','Tranche d’effectif salarié (INSEE)'),('annee_creation','int','Année de création'),
('ca_meur','float','Chiffre d’affaires (M€)'),('ca_annee','int','Exercice du CA'),('ca_source','str','Origine du CA'),('ca_estime','0/1','1 = CA estimé'),('resultat_net_meur','float','Résultat net (M€)'),('marge_nette_pct','float','Résultat net / CA (%)'),('finances_annee','int','Exercice des données financières'),
('est_bio','0/1','Certifié Agence Bio (INSEE/Agence Bio)'),('nb_signaux_innovation','int','Signaux d’innovation typés'),('nb_evenements_12m','int','Événements datés sur 12 mois'),('nb_evenements_montant','int','Dont avec montant publié'),('montant_publie_meur','float','Montant d’investissement publié cumulé (M€)'),
('c1_potentiel_30','float','Critère 1 – Potentiel commercial (0-30)'),('c2_budget_20','float','Critère 2 – Budget / solvabilité (0-20)'),('c3_timing_20','float','Critère 3 – Timing (0-20)'),('c4_faisabilite_15','float','Critère 4 – Faisabilité technique & réglementaire (0-15, proxy)'),('c5_dynamique_15','float','Critère 5 – Dynamique / urgence (0-15)'),
('score_givaudan_100','float','Somme C1..C5 – score officiel de priorisation'),('c2_source','str','réel / partiel / neutre'),('c4_regle','str','Règle réglementaire sectorielle appliquée'),('fiabilite','str','élevée / moyenne / faible'),('couverture_criteres','str','Critères appuyés sur des données réelles'),('pourquoi','str','Phrase d’accroche pour la fiche'),
('score_v7_100','float','Ancien score (Fit+Taille+Innovation+Opportunité+Accessibilité) – référence'),('fit_35','int','Sous-score v7'),('taille_15','int','Sous-score v7'),('innovation_10','int','Sous-score v7'),('opportunite_30','float','Sous-score v7'),
('site_web','url','Site officiel vérifié'),('url_fiche_officielle','url','Fiche annuaire-entreprises'),('url_source_evenement','url','Article(s) source des événements'),('url_source_innovation','url','Source du signal d’innovation'),
('source_evenement_trouvee','0/1','0 = événement compté sans URL'),('date_evenement_verifiee','0/1/vide','0 = date à confirmer'),('procedure_collective_recente','str','Dernier jugement BODACC depuis 2021'),('controle_qualite','str','Alertes qualité ; OK sinon'),('date_extraction','date','Date des données officielles')]
assert [c for c,_,_ in DIC]==list(P.columns), set(P.columns)^set(c for c,_,_ in DIC)
CRIT=[('C1 Potentiel commercial',30,'18 × adéquation NAF (cœur 1 ; voisin 0,75 ; autre 0,4) + 12 × facteur taille ; facteur taille = (Taille_15 − 3)/12, Taille_15 = 0,28 + 4,98·log10(CA M€) borné 3-15','Réel (NAF INSEE + CA)'),
('C2 Budget / acceptabilité prix',20,'10 × facteur marge nette (≥8 % : 1 ; 4-8 % : 0,8 ; 1-4 % : 0,55 ; 0-1 % : 0,3 ; <0 : 0) + 10 × facteur taille. Sans comptes : marge neutre 0,5 (signalé)','Réel si comptes publiés depuis 2021, sinon neutre'),
('C3 Timing (avant le brief)',20,'20 × Opportunité/30 ; Opportunité = 30 × indice log du montant publié 12 mois (plafond 150 M€), sinon 12 × nb événements/3 (plafond 12), sinon 0','Réel (presse 12 mois) ; 0 = non trouvé'),
('C4 Faisabilité technique & réglementaire',15,'15 × (0,7 × facteur réglementaire du secteur + 0,3 × capacité industrielle) ; capacité = 1 si ≥50 salariés, 0,6 si 10-49, 0,3 sinon','PROXY : matrice sectorielle à valider par Givaudan'),
('C5 Dynamique / urgence',15,'15 × (0,6 × (Innovation_10 − 5)/4 + 0,4 × min(1, nb événements/3))','Réel (signaux + événements)')]
REGM=pd.DataFrame([('10.82Z / 10.72Z / 10.52Z / 11.07B',1.0,'Confiserie, biscuits, glaces, boissons rafraîchissantes : usage courant d’arômes'),('10.84Z / 10.85Z',0.9,'Condiments, plats préparés'),('10.51D / 10.89Z',0.8,'Produits laitiers frais, autres produits alimentaires'),('10.83Z',0.7,'Café/thé : aromatisés possibles, purs non'),('10.86Z',0.6,'Diététique possible ; aliments infantiles : arômes très restreints'),('10.51C / 10.32Z / 11.01Z',0.5,'Fromages AOP, jus 100 % (arômes restitués seulement), spiritueux IG : restreint'),('11.07A',0.3,'Eau minérale naturelle : aucun ajout autorisé (eaux aromatisées = boissons)')],columns=['naf','facteur','justification'])
# ---------- CSV
P.to_csv(O+'prospects_givaudan_v13.csv',index=False,encoding='utf-8')
# ---------- ML
ML=P[['siren','nom','groupe','tete_de_groupe','taille_groupe','statut','niveau_concurrence','naf','naf_categorie','categorie_entreprise','tranche_effectif','annee_creation','departement',
 'ca_meur','ca_estime','resultat_net_meur','marge_nette_pct','est_bio','nb_signaux_innovation','nb_evenements_12m','nb_evenements_montant','montant_publie_meur','source_evenement_trouvee','fiabilite',
 'c1_potentiel_30','c2_budget_20','c3_timing_20','c4_faisabilite_15','c5_dynamique_15','score_givaudan_100','rang']].copy()
ML.insert(ML.columns.get_loc('ca_meur')+1,'log10_ca',np.log10(ML.ca_meur).round(4))
for c in ['contacte','date_contact','reponse','rdv_obtenu','projet_ouvert','montant_projet_eur','motif_perte','commentaire_commercial']: ML[c]=''
ML.to_csv(O+'dataset_ml_givaudan_v13.csv',index=False,encoding='utf-8')
MLDIC=[('siren, nom','identifiant','Ne pas utiliser comme variable'),('groupe','split','GroupKFold : jamais le même groupe en train et en test'),
('naf … source_evenement_trouvee, fiabilite','feature','Variables explicatives (données brutes)'),('c1 … c5, score_givaudan_100, rang','baseline','Score par règles : baseline à battre, NE PAS utiliser comme feature (fuite)'),
('contacte, date_contact, reponse, rdv_obtenu, projet_ouvert, montant_projet_eur, motif_perte','label','Résultat commercial réel à remplir : vraie cible (ex. rdv_obtenu 0/1)')]
# ---------- JSON (format /api/prospects du démo)
def nz(v): return None if (v is None or (isinstance(v,float) and np.isnan(v)) or v is pd.NA) else v
items=[]
for _,r in P.iterrows():
    sig=[]
    for u in (r.url_source_evenement or '').split(';'):
        u=u.strip()
        if u.startswith('http'): sig.append({"kind":"Investissement" if r.nb_evenements_montant>0 else "Événement","summary":r.pourquoi,"source":u.split('/')[2].replace('www.',''),"url":u,"date":None})
    for u in (r.url_source_innovation or '').split(';'):
        u=u.strip()
        if u.startswith('http') and u not in [s['url'] for s in sig]: sig.append({"kind":"Innovation","summary":"Signal d’innovation (lancement / nouveauté produit).","source":u.split('/')[2].replace('www.',''),"url":u,"date":None})
    take=[{"text":"⚠ "+r.note_fiche_concurrent,"source":"Contrôle concurrence"}] if r.note_fiche_concurrent else []
    items.append({"id":r.siren,"siren":r.siren,"name":r.nom,"legalName":r.nom_officiel,"segment":"Taste & Wellbeing","activity":r.naf_libelle,"naf":r.naf,
      "country":"France","city":nz(r.ville),"size":nz(r.categorie_entreprise),"revenue":f"{'~' if r.ca_estime else ''}{r.ca_meur:g} M€","revenueYear":nz(r.ca_annee),"reach":None,
      "website":(r.site_web.split('/')[2].replace('www.','') if r.site_web else None),"group":r.groupe,"groupHead":bool(r.tete_de_groupe),"status":r.statut,
      "why":r.pourquoi[0].lower()+r.pourquoi[1:],
      "score":{"total":float(r.score_givaudan_100),"trend":0,"rank":int(r.rang),"commercialRank":nz(int(r.rang_commercial)) if not pd.isna(r.rang_commercial) else None,"reliability":r.fiabilite,
        "sources":1+int(bool(r.site_web))+len(sig),
        "axes":[{"label":"Potentiel commercial","max":30,"value":float(r.c1_potentiel_30),"items":[{"label":"Adéquation NAF avec l’offre Givaudan","max":18,"value":round(18*{29:1,27:.75,24:.4}[r.fit_35],1)},{"label":"Taille (CA)","max":12,"value":round(r.c1_potentiel_30-18*{29:1,27:.75,24:.4}[r.fit_35],1)}],"notes":[f"{r.naf_libelle} ({r.naf_categorie})",f"CA {r.ca_meur:g} M€ ({r.ca_source}{', '+str(int(r.ca_annee)) if not pd.isna(r.ca_annee) else ''})"]},
          {"label":"Budget client","max":20,"value":float(r.c2_budget_20),"items":[],"notes":[f"Marge nette {r.marge_nette_pct:g} %" if not pd.isna(r.marge_nette_pct) else "Marge non calculable",f"Source : {r.c2_source}"]},
          {"label":"Timing","max":20,"value":float(r.c3_timing_20),"items":[],"notes":[r.pourquoi]},
          {"label":"Faisabilité","max":15,"value":float(r.c4_faisabilite_15),"items":[],"notes":[r.c4_regle,f"Effectif : {r.tranche_effectif}","Proxy sectoriel – à valider"]},
          {"label":"Dynamique","max":15,"value":float(r.c5_dynamique_15),"items":[],"notes":[f"{r.nb_signaux_innovation} signal(aux) d’innovation, {r.nb_evenements_12m} événement(s) sur 12 mois"]}]},
      "signals":sig,"takeaways":take,"questions":[],"contacts":[],"history":"Aucun échange connu avec Givaudan.",
      "competitor":({"name":r.concurrent,"level":r.niveau_concurrence,"status":r.statut,"note":r.note_fiche_concurrent} if r.concurrent else None),
      "quality":r.controle_qualite,"officialRecord":r.url_fiche_officielle,"dataDate":DATE,"fiche":None})
json.dump(items,open(O+'prospects_givaudan_v13.json','w',encoding='utf-8'),ensure_ascii=False,indent=1)
# ---------- SQLite
Path(O+'prospects_givaudan_v13.db').unlink(missing_ok=True)
con=sqlite3.connect(O+'prospects_givaudan_v13.db'); 
con.executescript(open(Path(__file__).resolve().parent/'schema.sql',encoding='utf-8').read())
P.to_sql('prospects',con,if_exists='append',index=False)
X.to_sql('exclus',con,if_exists='append',index=False); Jr.to_sql('journal',con,if_exists='append',index=False)
pd.DataFrame(CRIT,columns=['critere','points_max','formule','donnees']).to_sql('criteres',con,if_exists='append',index=False)
con.execute("CREATE VIEW v_liste_commerciale AS SELECT rang_commercial,nom,ville,naf_libelle,categorie_entreprise,ca_meur,score_givaudan_100,fiabilite,pourquoi,note_fiche_concurrent FROM prospects WHERE rang_commercial IS NOT NULL ORDER BY rang_commercial")
con.commit(); con.close()
# ---------- Excel
wb=openpyxl.Workbook(); HF=Font(name='Arial',bold=True,color='FFFFFF',size=10); HFill=PatternFill('solid',fgColor='1F3864'); BF=Font(name='Arial',size=10)
def sheet(name,df,widths=None,table=True,wrap=()):
    ws=wb.create_sheet(name); ws.append(list(df.columns))
    for row in df.itertuples(index=False): ws.append([None if (v is None or v is pd.NA or (isinstance(v,float) and np.isnan(v))) else v for v in row])
    for c in ws[1]: c.font=HF; c.fill=HFill; c.alignment=Alignment(wrap_text=True,vertical='center')
    for row in ws.iter_rows(min_row=2):
        for c in row: c.font=BF; c.alignment=Alignment(wrap_text=c.column_letter in wrap,vertical='top')
    for i,col in enumerate(df.columns,1): ws.column_dimensions[get_column_letter(i)].width=(widths or {}).get(col,min(40,max(9,len(col)+2)))
    ws.freeze_panes='A2' if not table else 'E2'
    if table and len(df):
        t=Table(displayName=name.replace(' ','_'),ref=ws.dimensions); t.tableStyleInfo=TableStyleInfo(name='TableStyleLight9',showRowStripes=True); ws.add_table(t)
    ws.row_dimensions[1].height=30; return ws
wb.remove(wb.active)
ws=wb.create_sheet('Lisez-moi'); ws.column_dimensions['A'].width=28; ws.column_dimensions['B'].width=110
info=[('Base prospects Givaudan',''),('Version',V),('Données officielles extraites le',DATE),('Prospects',len(P)),('Liste à appeler (rang_commercial)',int(P.rang_commercial.notna().sum())),('Exclus',len(X)),
('Score','score_givaudan_100 = C1 Potentiel (30) + C2 Budget (20) + C3 Timing (20) + C4 Faisabilité (15) + C5 Dynamique (15) — les 5 critères des réponses officielles Givaudan'),
('Sources','INSEE/SIRENE et comptes publiés (API recherche-entreprises.api.gouv.fr), BODACC (procédures collectives), pack de données du challenge, presse (URL par ligne)'),
('Onglets','Prospects (base complète) · Liste_commerciale (à appeler) · Criteres · Matrice_faisabilite · Concurrents · Exclus · Journal · Dictionnaire · Dictionnaire_ML'),
('Limites','C4 est un proxy sectoriel à valider ; C2 neutre (0,5) quand les comptes ne sont pas publiés ; dates d’événements non stockées ; aucun contact (Accessibilité hors score)'),
('Entraînement','La vraie cible = résultat commercial (rdv_obtenu, projet_ouvert…) à remplir dans dataset_ml ; le score par règles est la baseline')]
for a,b in info: ws.append([a,b])
ws['A1'].font=Font(name='Arial',bold=True,size=14,color='1F3864')
for row in ws.iter_rows(min_row=2):
    row[0].font=Font(name='Arial',bold=True,size=10); row[1].font=BF; row[1].alignment=Alignment(wrap_text=True,vertical='top')
W={'nom':34,'nom_officiel':40,'groupe':24,'naf_libelle':34,'note_fiche_concurrent':50,'pourquoi':50,'controle_qualite':40,'c4_regle':34,'site_web':30,'url_fiche_officielle':30,'url_source_evenement':40,'url_source_innovation':40,'ville':20}
sheet('Prospects',P,W)
LC=P[P.rang_commercial.notna()][['rang_commercial','nom','groupe','ville','naf_libelle','categorie_entreprise','ca_meur','score_givaudan_100','c1_potentiel_30','c2_budget_20','c3_timing_20','c4_faisabilite_15','c5_dynamique_15','fiabilite','statut','pourquoi','note_fiche_concurrent','site_web']]
sheet('Liste_commerciale',LC,W)
sheet('Criteres',pd.DataFrame(CRIT,columns=['critere','points_max','formule','donnees']),{'critere':32,'formule':100,'donnees':40},table=False,wrap=('C','D'))
sheet('Matrice_faisabilite',REGM,{'naf':34,'justification':80},table=False)
sheet('Concurrents',P[P.statut!='PROSPECT'][['rang','siren','nom','concurrent','niveau_concurrence','statut','note_fiche_concurrent']],W)
sheet('Exclus',X,{'nom':34,'motif_exclusion':90})
sheet('Journal',Jr,{'nom':34,'source':100,'avant':16,'apres':16})
sheet('Dictionnaire',pd.DataFrame(DIC,columns=['colonne','type','description']),{'colonne':28,'description':90},table=False)
sheet('Dictionnaire_ML',pd.DataFrame(MLDIC,columns=['colonnes','role','usage']),{'colonnes':60,'usage':80},table=False)
ws=wb['Prospects']
for col in ['ca_meur','resultat_net_meur','montant_publie_meur']:
    j=list(P.columns).index(col)+1
    for r in range(2,ws.max_row+1): ws.cell(r,j).number_format='#,##0.0'
wb.save(O+'prospects_givaudan_v13.xlsx')
pd.to_pickle((CRIT,REGM,DIC,MLDIC),I+'_meta.pkl')
print('exports ok',len(items))
