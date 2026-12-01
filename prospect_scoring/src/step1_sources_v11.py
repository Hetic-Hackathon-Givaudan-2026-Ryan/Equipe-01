import openpyxl, math, csv, sys
from openpyxl.styles import Font, PatternFill, Alignment
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; RAW=ROOT/'data'/'raw'; INT=ROOT/'data'/'interim'; OUTD=ROOT/'output'
INT.mkdir(parents=True,exist_ok=True); OUTD.mkdir(parents=True,exist_ok=True)
src=str(RAW/'scores_prospects_v10.xlsx'); dst=str(INT/'scores_prospects_v11.xlsx'); dcsv=str(INT/'scores_prospects_v11.csv')
wb=openpyxl.load_workbook(src); ws=wb['Scores']
H=[c.value for c in ws[1]]; C={h:i+1 for i,h in enumerate(H)}
rows={ws.cell(r,C['Nom']).value:r for r in range(2,ws.max_row+1)}
NEW=PatternFill('solid',fgColor='FFF2CC'); ALERT=PatternFill('solid',fgColor='F8CBAD')
log=[]  # (Nom, colonne, ancien, nouveau, source/justif)
def setv(nom,col,val,why,fill=NEW):
    r=rows[nom]; c=ws.cell(r,C[col]); old=c.value; c.value=val; c.fill=fill; log.append((nom,col,old,val,why))
AE='https://annuaire-entreprises.data.gouv.fr/entreprise/'
# 1. SIREN manquants / faux
sirens={'AVJC (CHOCOLATERIE BELLANGER)':('804469831','https://api-avis-situation-sirene.insee.fr/identification/pdf/80446983100023'),
'NOUGAT CHABERT ET GUILLOT':('401620513','https://www.lejournaldesentreprises.com/entreprise/nougat-chabert-et-guillot'),
'CEMOI CHOCOLATIER':('564202166','https://www.lejournaldesentreprises.com/entreprise/cemoi-chocolatier'),
'COCA COLA PRODUCTION':('345184428','https://www.lejournaldesentreprises.com/entreprise/coca-cola-production'),
'COMPAGNIE DES FROMAGES ET RICHESMONTS (CF ET R)':('501645196','https://api-avis-situation-sirene.insee.fr/identification/pdf/50164519600020'),
'HAAGEN DAZS ARRAS SNC':('388514911','https://api-avis-situation-sirene.insee.fr/identification/pdf/38851491100014'),
'MARIE SURGELES':('525361465','https://www.xerfi.com/etudes-par-entreprise/marie-surgeles_525361465'),
'NESTLE HEALTH SCIENCE FRANCE (NHS FRANCE)':('319543948','https://pappers.fr/entreprise/319543948'),
'CAMPARI FRANCE (CAMPARI FRANCE) (CF)':('511042368','https://www.xerfi.com/etudes-par-entreprise/campari-france_511042368'),
'SOCIETE MARTINIQUAISE DES EAUX DE SOURCE (SOMES)':('305306169','https://www.pappers.fr/entreprise/305306169'),
'EUROPEENNE DE CONDIMENTS (EDC)':('017150038','https://www.doctrine.fr/e/ENT234E737E3F99C0869358'),
'DUMORTIER FRERES':('885782797','https://www.xerfi.com/etudes-par-entreprise/dumortier-freres_885782797')}
for n,(s,u) in sirens.items():
    r=rows[n]
    if ws.cell(r,C['SIREN']).value!=s:
        setv(n,'SIREN',s,'SIREN confirmé par: '+u)
        setv(n,'URL_Source_Taille_Fiche_Officielle',AE+s,'Fiche officielle dérivée du SIREN')
        setv(n,'Statut_Fiche_Officielle','SIREN_TROUVE_V11 (source tierce, à reconfirmer sur API SIRENE)',u)
setv('DUMORTIER FRERES','Statut_Site_Officiel','NON TROUVE (SIREN corrigé v11: 885782797, NAF 10.84Z, Tourcoing)','ancien SIREN 895078574 = autre entreprise')
# 2. Sites officiels
for n,u,st,why in [('MADELEINES BIJOU','http://www.bijou.com/','VERIFIE_SOURCE_GOUV','https://mnt.entreprises.gouv.fr/en/all/etablissement/201997-madeleines-bijou'),
                   ('STB (STALAVEN)','https://www.euralis.fr/en/marques/stalaven-en/','PAGE_GROUPE (Euralis), pas un site propre','page marque du groupe')]:
    setv(n,'URL_Site_Officiel',u,why); setv(n,'Statut_Site_Officiel',st,why)
setv('COINTREAU (MAISON COINTREAU)','Statut_Site_Officiel','NON VERIFIE (probable) - inchangé v11','non revérifié')
# 3. URL presse Opportunité / Innovation
opp={'SILL':'https://www.lejournaldesentreprises.com/article/la-laiterie-de-saint-malo-renforce-son-ancrage-local-et-investit-dans-une-ligne-de-production-dediee-2134494 ; https://www.lejournaldesentreprises.com/article/sill-entreprises-reorganise-son-capital-pour-une-croissance-durable-2109621',
"LAITERIE DE SAINT-DENIS DE L'HOTEL (LSDH)":'https://www.cfnews.net/L-actualite/M-A-Corporate/Operations/100/Le-groupe-alimentaire-LSDH-croque-une-biscuiterie-615331 ; https://www.groupe-casino.fr/wp-content/uploads/2026/04/10-avril-2026-Information-presse-groupe-Casino-Monoprix-LSDH.pdf',
'VANDENCASTEELE':'https://www.lejournaldesentreprises.com/breve/van-den-casteele-lance-son-chantier-15-millions-deuros-bailleul-2146527',
"INNOV'IA":'https://nutraceuticalbusinessreview.com/capsulae-invests-5m-in-new-microencapsulation-facilities-to',
'GYMA SAS':'https://www.reussir.fr/fruits-legumes/gyma-investit-le-petit-dejeuner',
'LEGAL':'https://www.lejournaldesentreprises.com/article/le-torrefacteur-nordiste-meo-fichaux-relance-la-marque-legal-pour-simposer-sur-le-cafe-portionne-2142507',
"LES JARDINS DE L'ORBRIE":'https://www.reussir.fr/fruits-legumes/deux-sevres-les-jus-de-pommes-partent-en-chine',
"SOCIETE DES EAUX MINERALES D'ARCACHON":'https://www.lejournaldesentreprises.com/article/un-nouvel-actionnaire-majoritaire-pour-developper-abatilles-2139590 ; https://nextstage-am.com/wp-content/uploads/2026/03/20260319_Projet-CP-NextStage-x-SEMA_v7.pdf'}
for n,u in opp.items(): setv(n,'URL_Source_Opportunite',u,'trouvé par recherche presse v11')
inn={'SILL':opp['SILL'].split(' ; ')[0],
"LAITERIE DE SAINT-DENIS DE L'HOTEL (LSDH)":'https://www.lsdh.fr/en/author/christophe/',
'SOCIETE JAS HENNESSY & C°':'https://www.lvmh.com/fr/les-actualites-lvmh/hennessy-ouvre-un-nouveau-chapitre-avec-ses-premiers-cocktails-prets-a-servir'}
for n,u in inn.items(): setv(n,'URL_Source_Innovation',u,'trouvé par recherche presse v11')
# 4. Colonne alerte
alerts={'LEGAL':"CRITIQUE: SIREN 440370922 = entreprise liquidée (procédure collective). La marque Legal est relancée par Méo-Fichaux (avril 2026): l'événement appartient à MEO-FICHAUX. À exclure des prospects.",
'SILL':"À CORRIGER: le seul 40 M€ trouvé = prêt BEI de 2019 (hors fenêtre 12 mois). Événements 2026 trouvés: ligne skyr Malo 4 M€ + réorganisation du capital. Avec 4 M€: Opportunité 15,1 au lieu de 24,6.",
'VANDENCASTEELE':"À VÉRIFIER: la presse donne 15 M€ (chantier Bailleul), pas 20 M€. Avec 15 M€: Opportunité 20,6 au lieu de 21,7.",
'DUMORTIER FRERES':"SIREN corrigé (885782797). CA connu 30,5 M€ (2024, Xerfi) à intégrer à la place de l'estimation.",
'MEO-FICHAUX (LONGCOURS)':"Même groupe que MEO SOC (et repreneur de la marque Legal). Regrouper pour éviter de compter 2-3 fois le même prospect.",
'MEO SOC':"Même groupe que MEO-FICHAUX: doublon de groupe.",
'COCA COLA PRODUCTION':"Filiale de production de CCEP France (rang 1): doublon de groupe.",
"LES JARDINS DE L'ORBRIE":"Date de l'article non confirmée: vérifier qu'il est bien dans les 12 mois.",
'GYMA SAS':"Date de l'article non confirmée: vérifier qu'il est bien dans les 12 mois.",
'PIDY PRODUCTION':"Événement compté mais aucune source trouvée en v11.",
'PALC':"Événement compté mais aucune source trouvée en v11.",
'EUROPEENNE DE CONDIMENTS (EDC)':"Signal possible non compté: investissement 5,3 M€ sur 3 ans à Couchey (lagazettefrance.fr, date à vérifier)."}
ac=ws.max_column+1; ws.cell(1,ac,'Alerte_v11')
h=ws.cell(1,ac-1); hc=ws.cell(1,ac); hc.font=h.font.copy(); hc.fill=h.fill.copy(); hc.alignment=h.alignment.copy()
ws.column_dimensions[openpyxl.utils.get_column_letter(ac)].width=60
for n,t in alerts.items():
    c=ws.cell(rows[n],ac,t); c.fill=ALERT; c.alignment=Alignment(wrap_text=True,vertical='top')
ws.auto_filter.ref=f"A1:{openpyxl.utils.get_column_letter(ac)}{ws.max_row}"
# 5. Feuille corrections proposées (scores non modifiés)
def opp_pts(m): return round(30*min(100,100*math.log(m/0.1)/math.log(1500))/100,1)
def g(n,col): return ws.cell(rows[n],C[col]).value
cs=wb.create_sheet('Corrections_v11')
cs.append(['Priorité','Entreprise / élément','Problème','Preuve','Correction proposée','Impact estimé'])
s=g('SILL','Score_Total_100'); o=g('SILL','Opportunite_30')
v=g('VANDENCASTEELE','Score_Total_100'); ov=g('VANDENCASTEELE','Opportunite_30')
cs.append(['1','LEGAL (rang 117)','Entreprise liquidée','lejournaldesentreprises.com/entreprise/legal : "Entreprise liquidée"','Retirer la ligne; rattacher l\'événement Legal à MEO-FICHAUX','Classement: -1 ligne'])
cs.append(['1','SILL (rang 10)','Montant 40 M€ hors fenêtre 12 mois (prêt BEI 2019)','eib.org 2019-085 ; LJDE 2134494 (skyr 4 M€)','Remplacer 40 M€ par 4 M€',f'Opportunité {o} → {opp_pts(4)} ; Total {s} → {round(s-o+opp_pts(4),1)}'])
cs.append(['2','VANDENCASTEELE (rang 22)','Montant 20 M€ vs 15 M€ publié','LJDE brève 2146527','Remplacer par 15 M€',f'Opportunité {ov} → {opp_pts(15)} ; Total {v} → {round(v-ov+opp_pts(15),1)}'])
cs.append(['2','DUMORTIER FRERES','SIREN faux (895078574 = plomberie)','xerfi 885782797','SIREN corrigé dans ce fichier; recalculer Taille avec CA 30,5 M€','Taille estimée → calcul réel'])
cs.append(['2','Doublons de groupe','CCEP France + Coca Cola Production ; Méo-Fichaux + Méo Soc (+ Legal)','fiches SIREN / presse','Ajouter une colonne Groupe et dédoublonner au niveau groupe','Liste plus propre pour Givaudan'])
cs.append(['3','Règles: Innovation','Feuille Règles dit 2 signaux = 8, mais 3 lignes (dont Bel, rang 2) ont 7 ("plafonnée à 7 en v2")','Justification_Innovation','Aligner la documentation OU recalculer (+1 pt pour 3 lignes)','Bel 81,9 → 82,9 si règle 8'])
cs.append(['3','Règles: Taille','7 lignes ne collent pas à la formule affichée (ex. CA 28,2 M€: 0,28+4,98·log10 = 7,50 → 8, fichier = 7)','calcul','Publier les coefficients exacts du script ou corriger l\'arrondi','±1 pt sur 7 lignes'])
cs.append(['3','Accessibilité','299/299 lignes = 4 (aucun contact): critère sans pouvoir discriminant','colonne Accessibilite_10','Soit collecter des contacts, soit le signaler comme constant','—'])
cs.append(['3','Sites officiels','25 lignes encore NON TROUVE','—','Compléter si besoin (souvent filiales sans site propre)','—'])
cs.append(['Note','Scores','Aucun score n\'a été modifié dans Scores (règle: ne jamais saisir un score à la main)','','Appliquer les corrections via le script puis régénérer',''])
for col,w in zip('ABCDEF',[9,32,55,50,50,40]): cs.column_dimensions[col].width=w
for row in cs.iter_rows():
    for c in row: c.alignment=Alignment(wrap_text=True,vertical='top'); c.font=Font(name='Calibri',bold=c.row==1, color='FFFFFF' if c.row==1 else '000000')
for c in cs[1]: c.fill=PatternFill('solid',fgColor='1F3864')
# 6. Journal des modifications
js=wb.create_sheet('Journal_v11'); js.append(['Entreprise','Colonne','Ancienne valeur','Nouvelle valeur','Source / justification'])
for l in log: js.append([str(x) if x is not None else '' for x in l])
for col,w in zip('ABCDE',[40,32,40,60,70]): js.column_dimensions[col].width=w
for c in js[1]: c.font=Font(name='Calibri',bold=True,color='FFFFFF'); c.fill=PatternFill('solid',fgColor='1F3864')
r=wb['Règles']; r.append(['URL v11',None,"Cellules jaunes = ajoutées/corrigées en v11 (voir Journal_v11). Colonne Alerte_v11 = points à corriger. Scores inchangés.",'vérification v11'])
wb.save(dst)
with open(dcsv,'w',newline='',encoding='utf-8') as f:
    w=csv.writer(f)
    for row in ws.iter_rows(values_only=True): w.writerow(['' if v is None else v for v in row])
print(len(log),'modifs')
