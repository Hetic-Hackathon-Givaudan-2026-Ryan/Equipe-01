"""Régénère toute la base prospects Givaudan à partir de data/raw/.
Usage :  python run_all.py            (hors ligne, à partir des instantanés data/raw)
         python run_all.py --refresh  (re-télécharge INSEE + BODACC avant, ~3 min)"""
import subprocess, sys, time
from pathlib import Path
try: sys.stdout.reconfigure(encoding='utf-8')
except Exception: pass
ROOT=Path(__file__).resolve().parent
STEPS=['step1_sources_v11.py','step2_rules_v12.py','step4_scoring_v13.py','step5_export.py','step6_pdf.py']
if '--refresh' in sys.argv: STEPS=['fetch_sirene.py','fetch_bodacc.py']+STEPS
env=dict(__import__('os').environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
for s in STEPS:
    t=time.time(); print(f'▶ {s} ...', flush=True)
    r=subprocess.run([sys.executable, str(ROOT/'src'/s)], cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8')
    if r.returncode!=0:
        print(r.stdout[-2000:]); print(r.stderr[-4000:]); sys.exit(f'✖ échec à l\'étape {s}')
    print(f'  ✔ {time.time()-t:.1f} s')
print('\nTerminé. Fichiers dans', ROOT/'output')
for f in sorted((ROOT/'output').iterdir()): print('  -', f.name, f'{f.stat().st_size//1024} Ko')
