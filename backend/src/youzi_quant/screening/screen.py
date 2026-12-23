"""After-close pullback research screen. No credentials or broker integration."""
from youzi_quant.screening.quotes import save
from youzi_quant.schemas.settings import PricePlan
import datetime as dt
import json,csv,io,math,html
from collections import Counter
from fractions import Fraction

from youzi_quant.screening.universe import board_reason, normalized, risk_name

def sortkey(a):return -a['r5'],-a['amount'],a['code']
def verified_pool(pack: dict, plan: PricePlan | None = None) -> tuple[list, list, int, Counter]:
    """公开采集池共用核验过程，保留此前涨停与交易历史约束。"""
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
        outside = board_reason(c)
        if outside:
            reject(outside, False)
            valid += 1
            continue
        if risk_name(name) or risk_name(people.get(c, "")):
            reject('ST 或退市风险标记', False)
            valid += 1
            continue
        if not a or day not in a:reject('当日日线缺失');continue
        if c not in people or normalized(people[c]) != normalized(name):
            reject('简称变化或无法核对')
            continue
        limits = [t for t in prior if t in a and a[t][0] == pool[t][c][2]
                  and a[t][0] == (a[t][1]*11+5)//10]
        if not limits:
            reject('涨停价格无法交叉验证');continue
        valid+=1
        if (dt.date.fromisoformat(day)-dt.date.fromisoformat(min(a))).days<90:
            reject('缺少90天前交易记录',False);continue
        if any(d not in a or min(a[d][:3])<=0 for d in days[-10:]):
            reject('近10日交易不连续或无成交',False);continue
        price = a[day][0]
        reason = plan.rejection(price) if plan else ('收盘低于2元' if price < 200 else '')
        if reason:
            reject(reason, False)
            continue
        accepted.append((c, people[c], sector or '暂无', limits))
    if not codes or valid / len(codes) < .85:
        raise ValueError('可验证比例低于85%，暂停发布，检查数据源')
    return accepted, excluded, valid, breakdown


def metrics(days: list[str], bars: dict, code: str, name: str, sector: str,
            limits: list[str]) -> tuple[dict, Fraction, Fraction]:
    """价格按分、成交额按万元输入。涨幅比较保留分数，展示与旧归档一致。"""
    def gains(window: list[str]) -> Fraction:
        return 100 * (math.prod(Fraction(bars[d][0], bars[d][1]) for d in window) - 1)

    price, pc, amount = bars[days[-1]][:3]
    prev = gains(days[-6:-1])
    row = dict(code=code, name=name, sector=sector, price=price/100, r=100*(price/pc-1),
               prev=float(prev), r5=float(gains(days[-5:])),
               avg=sum(bars[d][2] for d in days[-5:])/50000, amount=amount/10000,
               dates=' / '.join(limits), count=len(limits))
    return row, Fraction(100*(price-pc), pc), prev


def pullback_reason(row: dict, change: Fraction, prev: Fraction) -> str:
    """快照和正式选股共用原 R 规则的数值门槛。"""
    if row['avg'] < 1:
        return '5日日均成交不足1亿元'
    if not -5 <= change <= -1:
        return '当日回撤不在1%至5%'
    if prev < 8:
        return '此前5日累计涨幅低于8%'
    return ''


def evaluate(pack: dict, plan: PricePlan | None = None) -> dict:
    """按原公开版 R 条件发布，保持排除顺序及四种报告格式。"""
    days = pack['days']
    day = days[-1]
    eligible, excluded, valid, breakdown = verified_pool(pack, plan)
    accepted = []
    for code, name, sector, limits in eligible:
        row, change, prev = metrics(days, pack['bars'][code], code, name, sector, limits)
        reason = pullback_reason(row, change, prev)
        if not reason:
            accepted.append(row)
            continue
        excluded.append([day, code, name, reason, '未入选'])
    excluded.sort(key=lambda row: row[1])
    accepted.sort(key=sortkey)
    for rank, row in enumerate(accepted, 1):
        row['rank'] = rank
    result = dict(date=day, valid=valid, total=len(accepted)+len(excluded),
                  picks=accepted, excluded=excluded, issues=dict(breakdown))
    if plan:
        result["price_band"] = [plan.min_fen / 100, plan.max_fen / 100]
    return result


def csvtext(rows):
    f=io.StringIO(newline='');w=csv.writer(f)
    for r in rows:w.writerow([("'"+v) if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v for v in r])
    return '\ufeff'+f.getvalue()
def render(res,stamp):
    band = res.get("price_band")
    price_rule = f"收盘价 {band[0]:g} 至 {band[1]:g} 元（含两端）" if band else "收盘不低于 2 元"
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
body{{background:#f8fafc;color:#0f172a;font:16px/1.75 system-ui,'Microsoft Yahei',sans-serif;margin:0;font-variant-numeric:tabular-nums}}
header{{background:#fff;color:#0f172a;border-bottom:1px solid #dfe7f3;padding:32px 0}}main,header div{{width:min(1180px,92%);margin:auto}}
h1{{font-size:clamp(26px,4vw,40px);margin:6px 0}}h2{{font-size:21px}}header span{{color:#225bec}}
section,details{{background:white;border-radius:12px;padding:20px 24px;margin:20px 0;border:1px solid #dfe7f3}}
section h2{{margin-top:0}}.scroll{{overflow:auto}}table{{border-collapse:collapse;white-space:nowrap;width:100%;font-size:14px}}
th,td{{padding:12px 9px;text-align:right;border-bottom:1px solid #e8ebf4}}th{{background:#eff6ff;font-size:13px}}
td:nth-child(2),th:nth-child(2){{text-align:left}}small{{display:block;color:#5b6882}}a,b,summary{{color:#225bec;font-weight:650}}
summary{{cursor:pointer}}.note{{font-size:14px;color:#515d79}}.warn{{background:#fff4df;padding:12px 16px;border-left:4px solid #d8983a}}
</style><header><div><span>沪深主板　/　收盘后观察　·　规则 R 公开数据版</span><h1>{day}　强势股回调</h1>
前五日涨停池去重后 {res['total']} 只　·　核验 {res['valid']} 只　·　条件命中 {len(items)} 只</div></header>
<main><p class="warn">数据截止 {day} 收盘。{('另有 '+str(miss)+' 只未核实，已剔除。') if miss else '本次池内代码已全部核验。'}请核对日期，盘中行情不参与排名。观察名单仅供研究。</p>
<section><h2>按五日涨幅排序的前列候选</h2>{table(items[:3]) if items else '<p>没有股票通过全部条件，本期空名单。</p>'}
<p class="note">此前 5 日不含信号日。截至当日 5 日包含信号日，若涨幅相同，按当日成交额、代码排序。点击股票名称可核对历史行情。</p></section>
{('<details><summary>展开其余 '+str(len(items)-3)+' 只命中股票</summary>'+table(items[3:])+'</details>') if len(items)>3 else ''}
<section><h2>为什么进入观察名单</h2><p>在此前五个交易日里至少有一次经日线核验的涨停，且此前五日累计上涨至少 8%。信号日回落 1% 至 5%，近五日日均成交额至少 1 亿元。只看 00、60 开头，{price_rule}，近十个交易日都有成交，并有至少 90 个自然日前的成交历史。</p>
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
