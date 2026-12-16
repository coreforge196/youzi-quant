"""After-close pullback research screen. No credentials or broker integration."""
from quotes import ROOT,CN,cutoff,trading,check_dates,collect,confirm,save
import datetime as dt
import json,csv,io,math,sys,os,unicodedata,webbrowser,html,logging
from pathlib import Path
from collections import Counter
from fractions import Fraction

def norm(s):return unicodedata.normalize('NFKC',s).replace(' ','').upper()
def sortkey(a):return -a['r5'],-a['amount'],a['code']
def evaluate(pack):
    days=pack['days'];day=days[-1];pool=pack['pools'];bars=pack['bars']
    if len(days)!=11 or sorted(set(days))!=days or sorted(pool)!=days[-6:-1]:
        raise ValueError('需要 11 个有序交易日及上 5 日涨停池')
    people=pack['names'];codes=sorted(set().union(*pool.values()))
    accepted=[];excluded=[];valid=0;breakdown=Counter()
    for c in codes:
        a=bars.get(c,{})
        prior=[d for d in days[-6:-1] if c in pool[d]]
        name,sector,_=pool[prior[-1]][c]
        def reject(reason,missing=True):
            if missing:breakdown[reason]+=1
            excluded.append([day,c,name,reason,'待核验' if missing else '未入选'])
        if not a or day not in a:reject('当日日线缺失');continue
        if c not in people or norm(people[c])!=norm(name):reject('简称变化或无法核对');continue
        if 'ST' in norm(people[c]) or '退' in name:reject('风险标记',False);valid+=1;continue
        if not any(t in a and a[t][0]==pool[t][c][2] and a[t][0]==(a[t][1]*11+5)//10 for t in prior):
            reject('涨停价格无法交叉验证');continue
        valid+=1
        if (dt.date.fromisoformat(day)-dt.date.fromisoformat(min(a))).days<90:
            reject('缺少90天前交易记录',False);continue
        if any(d not in a or min(a[d])<=0 for d in days[-10:]):
            reject('近10日交易不连续或无成交',False);continue
        p,pc,amt=a[day]
        if p<200:reject('收盘低于2元',False);continue
        avg=sum(a[d][2] for d in days[-5:])/50000
        if avg<1:reject('5日日均成交不足1亿元',False);continue
        if not 95*pc<=100*p<=99*pc:reject('当日回撤不在1%至5%',False);continue
        gains=lambda ds:math.prod(Fraction(a[t][0],a[t][1]) for t in ds)-1
        prev=gains(days[-6:-1])
        if prev<Fraction(8,100):reject('此前5日累计涨幅低于8%',False);continue
        z=[t for t in prior if t in a and a[t][0]==pool[t][c][2] and a[t][0]==(a[t][1]*11+5)//10]
        accepted.append(dict(code=c,name=people[c],sector=sector or '暂无',price=p/100,r=100*(p/pc-1),
            prev=float(100*prev),r5=float(100*gains(days[-5:])),avg=avg,amount=amt/10000,
            dates=' / '.join(z),count=len(z)))
    accepted.sort(key=sortkey)
    for rank,r in enumerate(accepted,1):r['rank']=rank
    if not codes or valid/len(codes)<.85:raise ValueError('可验证比例低于85%，暂停发布，检查数据源')
    return dict(date=day,valid=valid,total=len(codes),picks=accepted,excluded=excluded,issues=dict(breakdown))
def csvtext(rows):
    f=io.StringIO(newline='');w=csv.writer(f)
    for r in rows:w.writerow([("'"+v) if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v for v in r])
    return '\ufeff'+f.getvalue()
def render(res,stamp):
    esc=html.escape
    day=res['date'];items=res['picks'];miss=res['total']-res['valid']
    def row(r):
        c=r['code'];flags=[]
        if r['count']>1:flags.append('多次涨停')
        if r['r']<=-4:flags.append('回落较深')
        if r['amount']>=1.5*r['avg']:flags.append('放量回落')
        return f"""<tr><td>{r['rank']:02d}</td><td><a href="https://q.stock.sohu.com/cn/{c}/lshq.shtml">{esc(r['name'])}</a><small>{c} · {esc(r['sector'])}</small></td>
        <td>{r['price']:.2f}</td><td>{r['r']:.2f}%</td><td>+{r['prev']:.2f}%</td><td>{r['r5']:+.2f}%</td>
        <td>{r['avg']:.2f} 亿</td><td>{r['count']} 次<small>{esc(r['dates'])}</small></td><td>{'、'.join(flags) or '—'}</td></tr>"""
    def table(select):
        return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+s+'</th>' for s in ['排序','简称及行业','收盘价','当日','此前5日','截至当日5日','日均成交','核验涨停日','观察项'])+'</tr></thead><tbody>'+''.join(row(x) for x in select)+'</tbody></table></div>'
    rejected=Counter(x[3] for x in res['excluded'])
    info='　'.join(f'{esc(reason)} {n} 只' for reason,n in rejected.most_common())
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{day} 强势股回调观察</title><style>
body{{background:#f2f5f4;color:#163537;font:16px/1.75 system-ui,'Microsoft Yahei',sans-serif;margin:0;font-variant-numeric:tabular-nums}}
header{{background:#0b3941;color:#fff;padding:32px 0}}main,header div{{width:min(1180px,92%);margin:auto}}
h1{{font-size:clamp(26px,4vw,40px);margin:6px 0}}h2{{font-size:21px}}header span{{color:#9ce3d1}}
section,details{{background:white;border-radius:12px;padding:20px 24px;margin:20px 0;border:1px solid #dbe6e3}}
section h2{{margin-top:0}}.scroll{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;width:100%;font-size:14px}}
th,td{{padding:12px 9px;text-align:right;border-bottom:1px solid #e2e8e7}}th{{background:#edf5f1;font-size:13px}}
td:nth-child(2),th:nth-child(2){{text-align:left}}small{{display:block;color:#546a6c}}a,b,summary{{color:#006b62;font-weight:650}}
summary{{cursor:pointer}}.note{{font-size:14px;color:#496168}}.warn{{background:#fff4df;padding:12px 16px;border-left:4px solid #d8983a}}
</style><header><div><span>沪深主板　/　收盘后观察　·　规则 R 公开数据版</span><h1>{day}　强势股回调</h1>
前五日涨停池去重后 {res['total']} 只　·　核验 {res['valid']} 只　·　条件命中 {len(items)} 只</div></header>
<main><p class="warn">数据截止 {day} 收盘。{('另有 '+str(miss)+' 只未核实，已剔除。') if miss else '本次池内代码已全部核验。'}请核对日期，盘中行情不参与排名。观察名单仅供研究。</p>
<section><h2>按五日涨幅排序的前列候选</h2>{table(items[:3]) if items else '<p>没有股票通过全部条件，本期空名单。</p>'}
<p class="note">此前 5 日不含信号日。截至当日 5 日包含信号日，若涨幅相同，按当日成交额、代码排序。点击股票名称可核对历史行情。</p></section>
{('<details><summary>展开其余 '+str(len(items)-3)+' 只命中股票</summary>'+table(items[3:])+'</details>') if len(items)>3 else ''}
<section><h2>为什么进入观察名单</h2><p>在此前五个交易日里至少有一次经日线核验的涨停，且此前五日累计上涨至少 8%。信号日回落 1% 至 5%，近五日日均成交额至少 1 亿元。只看 00、60 开头，收盘不低于 2 元，近十个交易日都有成交，并有至少 90 个自然日前的成交历史。</p>
<p>本页使用近期涨停股票的公开日线。行业简称来自涨停池，可能截断。行业只作展示，未套用全市场行业分位、情绪择时、机器学习预测或竞价条件。多次涨停指五日内至少两次，回落较深指跌幅至少 4%，放量回落指当日成交额达到五日均值 1.5 倍。</p>
<p class="note">剔除情况（每只只记第一项）　{info}</p></section>
<footer class="note">生成于北京时间 {esc(stamp)}　·　<a href="https://quote.eastmoney.com/ztb/detail">东方财富涨停池</a>　<a href="https://q.stock.sohu.com/">搜狐证券日线</a>　<a href="https://stockapp.finance.qq.com/">腾讯行情核名与交易日核对</a>。行情源可能缺失或修订，名称仅按运行时核对。没有下单功能。</footer></main></html>"""
def output(result,directory,stamp):
    day=result['date'];items=result['picks']
    save(directory/'report.html',render(result,stamp))
    save(directory/'candidates.csv',csvtext([['信号日','排名','代码','名称','行业','收盘价','当日涨幅%','此前5日涨幅%','截至当日5日涨幅%','5日均额亿元','当日成交亿元','涨停日期']]+
        [[day,r['rank'],r['code'],r['name'],r['sector']]+[round(r[k],4) for k in ('price','r','prev','r5','avg','amount')]+[r['dates']] for r in items]))
    save(directory/'excluded.csv',csvtext([['信号日','代码','涨停时名称','首个排除原因','核验']]+result['excluded']))
    save(directory/'summary.json',json.dumps({k:v for k,v in result.items() if k!='excluded'},ensure_ascii=False,indent=2))
def main():
    now=dt.datetime.now(CN);stamp=now.strftime('%Y-%m-%d %H:%M');end=cutoff(now)
    if '--scheduled' in sys.argv:
        if now.hour not in [18,19,20,21,22] and now.hour!=8:return
        if now.weekday()>=5 and not (now.weekday()==5 and now.hour==8):return
        marker=ROOT/'cache'/'success.txt'
        if marker.exists() and marker.read_text('utf-8')==end.isoformat():return
    days=trading(end);check_dates(days,end);day=days[-1]
    if (end-dt.date.fromisoformat(day)).days>0 and end.weekday()<5:
        raise ValueError('截止日无新行情，可能休市或数据未更新。保留原日期文件，不发布新结果。')
    pack=collect(days)
    names=confirm(sorted(pack['bars']),day);pack['names']=names
    result=evaluate(pack);directory=ROOT/'output'/day
    output(result,directory,stamp)
    save(ROOT/'cache'/day/'names.json',json.dumps(names,ensure_ascii=False))
    print(day,'verified',result['valid'],'/',result['total'],'passed',len(result['picks']))
    logging.info('day=%s checked=%s/%s passed=%s issues=%s',day,result['valid'],result['total'],len(result['picks']),result['issues'])
    if result['valid']/result['total']>=.98:save(ROOT/'cache'/'success.txt',end.isoformat())
    if '--scheduled' not in sys.argv and '--no-open' not in sys.argv:webbrowser.open((directory/'report.html').as_uri())
if __name__=='__main__':
    logging.basicConfig(filename=ROOT/'screen.log',encoding='utf-8',level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    try:main()
    except Exception as err:
        logging.exception('scan failed')
        print('Screen failed. See screen.log.',str(err));sys.exit(1)
