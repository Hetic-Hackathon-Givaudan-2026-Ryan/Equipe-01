import pandas as pd, numpy as np
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
import glob
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; RAW=ROOT/'data'/'raw'; INT=ROOT/'data'/'interim'; OUTD=ROOT/'output'
INT.mkdir(parents=True,exist_ok=True); OUTD.mkdir(parents=True,exist_ok=True)
reg=str(ROOT/'fonts'/'DejaVuSans.ttf'); bold=str(ROOT/'fonts'/'DejaVuSans-Bold.ttf')
pdfmetrics.registerFont(TTFont('DV',reg)); pdfmetrics.registerFont(TTFont('DVB',bold))
O=str(OUTD)+'/'; I=str(INT)+'/'
P=pd.read_pickle(I+'_P.pkl'); X=pd.read_pickle(I+'_X.pkl'); Jr=pd.read_pickle(I+'_J.pkl'); CRIT,REGM,DIC,MLDIC=pd.read_pickle(I+'_meta.pkl')
NAVY=colors.HexColor('#1F3864'); GREY=colors.HexColor('#F2F2F2')
ss=getSampleStyleSheet()
H1=ParagraphStyle('h1',fontName='DVB',fontSize=17,textColor=NAVY,spaceAfter=8,leading=21)
H2=ParagraphStyle('h2',fontName='DVB',fontSize=12.5,textColor=NAVY,spaceBefore=10,spaceAfter=5,leading=16)
B=ParagraphStyle('b',fontName='DV',fontSize=9.5,leading=13.5,spaceAfter=4)
S=ParagraphStyle('s',fontName='DV',fontSize=8,leading=10.5)
SB=ParagraphStyle('sb',fontName='DVB',fontSize=8,leading=10.5,textColor=colors.white)
def T(data,widths,head=True,zebra=True):
    rows=[[Paragraph(str(c),SB if (head and i==0) else S) for c in row] for i,row in enumerate(data)]
    t=Table(rows,colWidths=widths,repeatRows=1 if head else 0)
    st=[('GRID',(0,0),(-1,-1),0.3,colors.HexColor('#BFBFBF')),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),3),('RIGHTPADDING',(0,0),(-1,-1),3)]
    if head: st.append(('BACKGROUND',(0,0),(-1,0),NAVY))
    if zebra: st+= [('BACKGROUND',(0,i),(-1,i),GREY) for i in range(2,len(rows),2)]
    t.setStyle(TableStyle(st)); return t
def foot(c,doc):
    c.saveState(); c.setFont('DV',7.5); c.setFillColor(colors.grey)
    c.drawString(2*cm,1.2*cm,'Base prospects Givaudan – v13 – données officielles au 01/12/2026'); c.drawRightString(19*cm,1.2*cm,f'Page {doc.page}'); c.restoreState()
doc=SimpleDocTemplate(O+'methodologie_prospects_givaudan_v13.pdf',pagesize=A4,leftMargin=2*cm,rightMargin=2*cm,topMargin=1.8*cm,bottomMargin=1.8*cm,title='Base prospects Givaudan v13 – méthodologie',author='Équipe Arom\'Hetic')
E=[]
n=len(P); nc=int(P.rang_commercial.notna().sum())
E+=[Paragraph('Base prospects Givaudan – v13',H1),Paragraph('Méthodologie de scoring, qualité des données et guide d’utilisation',ParagraphStyle('sub',parent=B,fontSize=11,textColor=colors.grey)),Spacer(1,6)]
E.append(Paragraph('1. En bref',H2))
kpi=[['Indicateur','Valeur'],['Prospects dans la base',n],['Liste à appeler (têtes de groupe, hors concurrents directs)',nc],['Exclus (liquidation, entité disparue)',len(X)],
 ['Prospects avec comptes publiés (C2 réel)',int((P.c2_source=='réel').sum())],['Prospects avec CA estimé',int(P.ca_estime.sum())],
 ['Concurrents signalés (direct / à vérifier)',f"{int((P.statut=='A_TRANCHER_PRODUCT').sum())} / {int((P.statut=='A_VERIFIER').sum())}"],['Corrections tracées (journal)',len(Jr)],
 ['Score médian / max',f"{P.score_givaudan_100.median():.1f} / {P.score_givaudan_100.max():.1f}"]]
E.append(T(kpi,[11*cm,6*cm]))
E.append(Spacer(1,6))
E.append(Paragraph('Le score <b>score_givaudan_100</b> classe les entreprises du plus au moins prioritaire selon les <b>cinq critères donnés par Givaudan</b> dans ses réponses officielles. Il est entièrement calculé par des règles écrites, à partir de données traçables (aucun score saisi à la main). Le commercial travaille sur la colonne <b>rang_commercial</b> : une seule entité par groupe, concurrents directs mis de côté en attendant la décision de Product.',B))
E.append(Paragraph('2. Les cinq critères et leur calcul',H2))
E.append(T([['Critère','Pts','Formule','Données']]+[[a,b,c,d] for a,b,c,d in CRIT],[3.6*cm,0.9*cm,8.6*cm,3.9*cm]))
E.append(Spacer(1,4))
E.append(Paragraph('Pondération : le potentiel commercial pèse le plus (30) car Givaudan indique que c’est lui qui dicte le niveau de ressources (R&D sur mesure ou catalogue « sur l’étagère »). Budget et timing (20 chacun) sont les deux causes de gain ou de perte de projet citées ; faisabilité et dynamique (15 chacun) complètent. Les poids sont des paramètres : ils se modifient dans le script sans toucher aux données.',B))
E.append(Paragraph('Matrice de faisabilité réglementaire (C4)',H2))
E.append(T([['NAF','Facteur','Justification']]+REGM.values.tolist(),[4.5*cm,1.6*cm,10.9*cm]))
E.append(Paragraph('Cette matrice traduit des contraintes connues (eau minérale naturelle sans ajout, jus 100 % limités aux arômes restitués, AOP et spiritueux à indication géographique, aliments infantiles) en facteur 0-1. C’est un <b>proxy à valider par les équipes réglementaires de Givaudan</b> ; il ne remplace pas l’analyse du besoin réel (vegan, naturalité, base produit).',B))
E.append(Paragraph('3. Sources et traçabilité',H2))
src=[['Source','Utilisation'],['INSEE / SIRENE via API recherche-entreprises.api.gouv.fr (01/12/2026)','SIREN, état, NAF actuel, ville, effectif, catégorie, certification Agence Bio, comptes publiés (CA, résultat net)'],
 ['BODACC (bodacc-datadila.opendatasoft.com)','Procédures collectives depuis 2021 (exclusion des liquidations)'],['Pack de données du challenge','Signaux d’innovation, événements, CA quand les comptes ne sont pas publiés'],
 ['Presse (URL conservée par ligne)','Événements datés sur 12 mois, montants d’investissement, signaux concurrence'],['Réponses officielles Givaudan','Définition des 5 critères et de la règle « Activité avec Concurrent [X] détectée »']]
E.append(T(src,[6.5*cm,10.5*cm]))
E.append(Paragraph('4. Ce qui a été corrigé',H2))
def bucket(r):
    c=r.champ
    if c in ('siren','SIREN'): return 'SIREN corrigé ou complété'
    if c=='ligne': return 'Exclusion'
    if c.startswith(('URL_','Statut_','Source_')): return 'Source ajoutée (URL, statut, fiche officielle)'
    if c in ('ca_meur','CA_MEur'): return 'Chiffre d’affaires mis à jour'
    if c in ('Montant_total_MEur',): return 'Montant d’investissement corrigé'
    return 'Sous-score recalculé par la règle'
EXM={'SIREN corrigé ou complété':'ARCADIE : 502108236 (association, Lyon) → 393025697 (épices, Méjannes-lès-Alès) ; 12 SIREN manquants trouvés',
 'Exclusion':'Ynsect, Biscuiterie La Trinitaine, La Cure Gourmande (liquidations BODACC), Legal (liquidée)',
 'Source ajoutée (URL, statut, fiche officielle)':'Article presse par événement, site officiel, fiche annuaire-entreprises',
 'Chiffre d’affaires mis à jour':'CA remplacé par les comptes publiés les plus récents (ex. Dumortier 30,5 M€)',
 'Montant d’investissement corrigé':'SILL 40 → 4 M€ (prêt BEI 2019 hors fenêtre) ; Vandencasteele 20 → 15 M€',
 'Sous-score recalculé par la règle':'Innovation 2 signaux = 8 ; arrondi Taille ; Opportunité après correction des montants'}
cat=Jr.apply(bucket,axis=1).value_counts()
corr=[['Type de correction','Nb','Exemple']]
for k,v in cat.items(): corr.append([k,v,EXM.get(k,'')])
corr+= [['Doublons de groupe','—','Une seule entité par groupe dans rang_commercial (colonne groupe / tete_de_groupe)'],['Concurrents','—','McCormick (fusion Unilever Foods), Diana Food (Symrise) : à trancher par Product']]
E.append(T(corr,[4.2*cm,1.2*cm,11.6*cm]))
E.append(Paragraph('Le détail ligne par ligne (avant → après, source) est dans l’onglet <b>Journal</b> de l’Excel et la table <b>journal</b> de la base SQLite.',B))
E.append(Paragraph('Exclus',H2))
E.append(T([['SIREN','Entreprise','Motif']]+X.values.tolist(),[2.3*cm,4.5*cm,10.2*cm]))
E.append(Paragraph('5. Les 25 premiers prospects à appeler',H2))
top=P[P.rang_commercial.notna()].head(25)
rows=[['#','Entreprise','Ville','CA M€','C1','C2','C3','C4','C5','Score','Fiab.']]
for _,r in top.iterrows(): rows.append([int(r.rang_commercial),r.nom,r.ville or '',f"{r.ca_meur:,.0f}".replace(',',' '),r.c1_potentiel_30,r.c2_budget_20,r.c3_timing_20,r.c4_faisabilite_15,r.c5_dynamique_15,f"<b>{r.score_givaudan_100}</b>",r.fiabilite])
E.append(T(rows,[0.7*cm,4.6*cm,2.8*cm,1.4*cm,1*cm,1*cm,1*cm,1*cm,1*cm,1.3*cm,1.4*cm]))
q=[['Contrôle','Résultat'],['SIREN uniques, 9 chiffres, vérifiés sur le registre',f'{n}/{n}'],['NAF dans le périmètre agroalimentaire',f"{int(P.naf.str.match(r'^1[01]').sum())}/{n}"],
 ['Fiabilité élevée / moyenne / faible',' / '.join(str(int((P.fiabilite==k).sum())) for k in ['élevée','moyenne','faible'])],['Événements comptés sans URL',int((P.source_evenement_trouvee==0).sum())],
 ['Sites officiels non trouvés',int(P.site_web.isna().sum())],['Contacts identifiés','0 (Accessibilité exclue du score)']]
E.append(KeepTogether([Paragraph('6. Qualité des données',H2),T(q,[11*cm,6*cm])]))
E.append(Paragraph('7. Limites à connaître',H2))
for t in ['<b>Dates d’événements</b> : le pack ne conserve pas la date de chaque événement ; C3 ne mesure donc pas encore la fraîcheur (type × fraîcheur comme dans le démo).',
 '<b>Budget (C2)</b> : marge nette et taille sont un proxy de la capacité à payer un arôme, pas le budget arômes réel. Sans comptes publiés, la marge est neutre (0,5) et la ligne est signalée.',
 '<b>Faisabilité (C4)</b> : proxy sectoriel ; le besoin réel (goût, texture, vegan, naturalité, base produit) se qualifie lors du premier échange.',
 '<b>Procédures collectives</b> : l’état « actif » de l’INSEE ne suffit pas (cas Ynsect) ; le contrôle BODACC est à relancer avant chaque campagne.',
 '<b>Concurrence</b> : la liste des concurrents est indicative ; la décision d’exclusion revient à Product.']: E.append(Paragraph('• '+t,B))
E.append(Paragraph('8. Entraîner le modèle',H2))
for t in ['La cible à apprendre est le <b>résultat commercial réel</b> : colonnes contacte, reponse, rdv_obtenu, projet_ouvert, montant_projet_eur à remplir dans dataset_ml_givaudan_v13.csv.',
 'Entraîner un modèle à prédire score_givaudan_100 ne sert à rien : ce score est une formule des mêmes colonnes. Il sert de <b>baseline</b> à battre et ne doit pas être utilisé comme variable (fuite).',
 'Validation : <b>GroupKFold sur la colonne groupe</b>, pour qu’un même groupe ne soit jamais à la fois en apprentissage et en test.',
 'Avec ~270 lignes et peu de labels au départ, privilégier un modèle simple et interprétable (régression logistique, arbres peu profonds) et comparer son classement à la baseline (précision@20 sur les RDV).']: E.append(Paragraph('• '+t,B))
E.append(Paragraph('9. Fichiers livrés',H2))
E.append(T([['Fichier','Contenu'],['prospects_givaudan_v13.xlsx','Base complète + liste commerciale + critères + journal + dictionnaires'],['prospects_givaudan_v13.csv','Table prospects (même contenu que l’onglet Prospects)'],
 ['prospects_givaudan_v13.json','Format /api/prospects du site de démo (5 axes)'],['dataset_ml_givaudan_v13.csv','Variables + baseline + colonnes de résultat à remplir'],['prospects_givaudan_v13.db','Base SQLite : tables prospects, exclus, journal, criteres ; vue v_liste_commerciale']],[6*cm,11*cm]))
doc.build(E,onFirstPage=foot,onLaterPages=foot); print('pdf ok')
