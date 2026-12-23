import json,unittest,datetime as dt,tempfile,csv
from pathlib import Path
from youzi_quant.screening import screen
from youzi_quant.screening.quotes import CN,ROOT,cutoff
def sample():
    if not (ROOT/'example'/'snapshot.json').exists():
        raise unittest.SkipTest('未安装本地 R 样例')
    return json.loads((ROOT/'example'/'snapshot.json').read_text(encoding='utf8'))
class Tests(unittest.TestCase):
    def test_snapshot(self):
        a=sample();result=screen.evaluate(a)
        self.assertEqual(result['date'],'2026-12-15')
        with tempfile.TemporaryDirectory() as tmp:
            screen.output(result,Path(tmp),'TEST')
            for fn in ['candidates.csv','summary.json','excluded.csv']:
                self.assertEqual((Path(tmp)/fn).read_bytes(),(ROOT/'example'/fn).read_bytes())
        self.assertEqual(len(result['picks'])+len(result['excluded']),result['total'])
    def test_empty(self):
        a=sample()
        for bars in a['bars'].values():
            r=bars[a['days'][-1]];r[0]=r[1]
        self.assertEqual(screen.evaluate(a)['picks'],[])
    def test_cutoff(self):
        d=dt.datetime(2026,12,16,17,59,tzinfo=CN)
        self.assertEqual(str(cutoff(d)),'2026-12-15')
        self.assertEqual(str(cutoff(d+dt.timedelta(minutes=1))),'2026-12-16')
    def test_missing(self):
        a=sample();a['bars']={}
        with self.assertRaises(ValueError):screen.evaluate(a)
    def test_name(self):
        a=sample();c=screen.evaluate(a)['picks'][0]['code'];a['names'][c]='ST示例'
        self.assertNotIn(c,[x['code'] for x in screen.evaluate(a)['picks']])
    def test_no_lookahead(self):
        a=sample();before=screen.evaluate(a)
        for b in a['bars'].values():b['2026-12-16']=[1,2,3]
        self.assertEqual(before,screen.evaluate(a))
    def test_price_check(self):
        a=sample();c=screen.evaluate(a)['picks'][0]['code']
        for records in a['pools'].values():
            if c in records:records[c][2]+=1
        self.assertNotIn(c,[x['code'] for x in screen.evaluate(a)['picks']])
if __name__=='__main__':unittest.main(verbosity=2)
