from pathlib import Path
import time,json,subprocess,concurrent.futures,csv,gzip
Path('mins').mkdir(exist_ok=True)
syms=sorted(set(r['c'] for r in csv.DictReader(gzip.open('inputs/signals.csv.gz','rt',encoding='utf-8-sig')) if r['d'][:7] in ['2024-06','2025-06','2026-06'] and r['model']=='X'))
print(len(syms),flush=True)
def one(c):
    p=Path('mins/'+c+'.parquet')
    if p.exists():return 1
    venue='SH' if c[0]=='6' else 'SZ'
    url=f'https://huggingface.co/datasets/neigezhu/china-a-share-1min-ohlcv/resolve/main/data/stock_1m/{venue}/{c}.parquet'
    tmp=p.with_suffix('.tmp')
    rc=subprocess.run(['curl','-sLf','--max-time','60','-o',str(tmp),url]).returncode
    if rc==0 and tmp.open('rb').read(4)==b'PAR1':
        tmp.rename(p);return 1
    else:print('fail',c,rc,flush=True);return 0
with concurrent.futures.ThreadPoolExecutor(7) as pool:
 print(sum(pool.map(one,syms)))
