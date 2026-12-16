import subprocess,sys
from pathlib import Path
for script in ('experiments','robustness','check','knowledge','make_report'):
    subprocess.run([sys.executable,script+'.py'],cwd=Path(__file__).resolve().parent,check=True)
