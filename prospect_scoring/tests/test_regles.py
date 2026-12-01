"""Tests unitaires des règles de score (exemples tirés de l'onglet Règles)."""
import sys, math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from engine import fit, taille, innov, opp

def test_fit():
    assert fit('10.82Z')==29 and fit('11.07A')==27 and fit('46.39B')==24
def test_taille_bornes_et_arrondi():
    assert taille(2876.4)==15 and taille(0.5)==3 and taille(float('nan'))==3
    assert taille(28.2)==8          # 0,28+4,98·log10(28,2)=7,50 -> 8 (arrondi standard)
def test_innovation():
    assert [innov(n) for n in (0,1,2,3,5)]==[5,7,8,9,9]
def test_opportunite_montant():
    assert opp(3,2,70)[0]==26.9      # exemple de la règle : 70 M€ -> 26,9 pts
    assert opp(2,2,153.7)[0]==30.0   # plafond 150 M€
def test_opportunite_comptage():
    assert [opp(n,0,0)[0] for n in (0,1,2,3,4)]==[0.0,4.0,8.0,12.0,12.0]
