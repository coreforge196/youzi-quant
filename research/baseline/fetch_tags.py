import csv,time,urllib.request,concurrent.futures
from pathlib import Path
Path('themes').mkdir(exist_ok=True)
def grab(d):
    p=Path('themes/'+d.replace('-',''))
    if p.exists():return
    try:
        r=urllib.request.urlopen('https://www.qqswm.com/lianban/'+p.name+'.html',timeout=30)
        t=r.read().decode()
        if r.status==200 and 'data-themes=' in t and d in t[:500]:p.write_text(t,encoding='utf-8')
        else:print('missing',d,r.status,len(t),flush=True)
    except Exception as e: print('err',d,e,flush=True)
    time.sleep(.7)
days=[x['d'] for x in csv.DictReader(open('inputs/calendar.csv')) if x['d']>='2026-01-05']
with concurrent.futures.ThreadPoolExecutor(4) as e:list(e.map(grab,days[::-1]))
