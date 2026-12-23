from pathlib import Path
import csv,json,statistics
root=Path(__file__).parent
def read(file):
    with open(root/'results'/(file+'.csv'),encoding='utf-8-sig') as f:return list(csv.DictReader(f))
data={n:read(n) for n in ['summary','annual','pairs','groups','gap_check','cool_sensitivity','tree_shap','year_check','exploratory']}
nav={}
for row in read('ledger')+read('cool_ledger'):
    if row.get('period','2024')!='2024' or row['day']<'2024':continue
    nav.setdefault(row['model'],[]).append(round(float(row['nav']),5))
data['nav']=nav
data['dates']=[r['day'] for r in read('cool_ledger') if r['day']>='2024']
assert all(len(x)==len(data['dates']) for x in nav.values())
template=(root/'template.html').read_text(encoding='utf-8')
(root/'pullback_lab.html').write_text(template.replace('/*DATA*/',json.dumps(data,ensure_ascii=False,separators=(',',':'))),encoding='utf-8')
