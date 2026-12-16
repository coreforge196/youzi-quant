"""Replay the current code in an isolated directory. Compare with the archived research run."""
from pathlib import Path
from tempfile import TemporaryDirectory
import csv, shutil, subprocess, sys

ROOT = Path(__file__).resolve().parent
TABLES = ('summary.csv', 'annual.csv', 'groups.csv', 'exploratory.csv', 'gap_check.csv',
          'cool_sensitivity.csv', 'pairs.csv', 'trades.csv', 'cool_trades.csv')

def rows(file):
    with file.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.reader(f))

def main():
    if sys.version_info < (3, 11):
        raise SystemExit('Use Python 3.11 or 3.12 to reproduce the reference run.')
    with TemporaryDirectory(prefix='youzi-') as temp:
        target=Path(temp)/'replay'
        target.mkdir()
        for name in ('library','inputs'):
            shutil.copytree(ROOT/name,target/name)
        for src in list(ROOT.glob('*.py'))+[ROOT/'template.html']:
            shutil.copy2(src,target/src.name)
        (target/'results').mkdir()
        for name in ('contributions.csv','tree_shap.csv'):
            shutil.copy2(ROOT/'results'/name,target/'results'/name)
        subprocess.run([sys.executable,'-X','utf8','run.py'],cwd=target,check=True)
        for name in TABLES:
            if rows(ROOT/'results'/name)!=rows(target/'results'/name):
                raise SystemExit('Different from the archived baseline: '+name)
        if not (target/'pullback_lab.html').is_file():
            raise SystemExit('Missing HTML report')
        print('PASS: 9 reference tables matched. Original files unchanged.')
if __name__=='__main__': main()
