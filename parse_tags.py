"""Build historical proxy from archived daily limit-board reports. Local copies named YYYYMMDD."""
import sys,html,re,csv
from pathlib import Path
from collections import Counter,defaultdict
from factors import e,signals,days,idx
import duckdb
cache=Path(sys.argv[1])
db=duckdb.connect(sys.argv[2],read_only=True,config={'enable_external_access':False,'threads':2,'memory_limit':'1600MB'})
def norm(s):return re.sub(r'\s+','',s).upper()
master={(str(t),c):(norm(name),round(price,2)) for t,c,name,price in db.sql("""select trade_date,symbol,name,close from bars join security_master using(security_id) where trade_date>='2025-12-25' and tradestatus=1 and pctChg>=9.35""").fetchall()}
raw={}; coverage=[]
for d in days:
    p=cache/d.replace('-','')
    if not p.is_file():continue
    txt=p.read_text(encoding='utf-8')
    assert d in txt[:600]
    parsed={}
    for piece in txt.split('class="ld-chip"')[1:]:
        name=re.search('class="ld-nm">([^<]+)<',piece)
        price=re.search('现价([0-9.]+)元',piece)
        reasons=re.search('<div class="rsn[^"]*">([^<]+)<',piece[:1250])
        if not name or not price:continue
        tags=(reasons.group(1) if reasons else piece.split('data-themes="')[1].split('"')[0])
        s={norm(s) for s in re.split(r'[,，、+＋|]',html.unescape(tags)) if len(norm(s))>1 and norm(s) not in ['未分类','其他','暂无','暂无数据','未知']}
        parsed[norm(name.group(1))]=(float(price.group(1)),s)
    if not parsed:continue
    raw[d]=parsed
    coverage.append(dict(day=d,rows=len(parsed),with_tags=sum(bool(t) for p,t in parsed.values()),source='https://www.qqswm.com/lianban/'+p.name+'.html'))
out=[]
for r in signals:
    d,c=r['d'],r['c']
    if d<'2026':continue
    i=idx[d];prev=days[i-5:i];now=days[i-2:i+1]
    tags=set();sources=[];evidence={};head='';votes=0;clean_votes=0;clean_tag="";other=''
    if all(t in raw for t in prev+[d]):
        for t in prev:
            if (t,c) not in master:continue
            name,p=master[t,c]
            if name in raw[t] and abs(raw[t][name][0]-p)<.005:
                tags.update(raw[t][name][1])
                if raw[t][name][1]:sources.append(t)
        if tags:
            for tag in sorted(tags):
                peers={n for t in now for n,(_,ss) in raw[t].items() if n!=name and tag in ss}
                if len(peers)>clean_votes and not re.search("业绩|预增|增长|利润|季报|半年报|年报|扭亏|股权|实控人|重组|收购|并购|摘帽|回购|增持|国企|国资|央企|控制权|分红|超跌|公告|减持|合同|订单|定增|破净|高股息|改革|预盈|业预|中标|复牌|ST",tag):
                    clean_tag=tag;clean_votes=len(peers)
                if len(peers)>votes or not head:
                    head=tag;votes=len(peers);other='|'.join(sorted(peers))
    out.append(dict(day=d,code=c,matched=int(bool(tags)),days='|'.join(sources),tags='|'.join(sorted(tags)),lead=head,others=votes,peers=other,clean_tag=clean_tag,clean_others=clean_votes))
for file,rows in [('theme.csv',out),('archive.csv',coverage)]:
    with open(e.ROOT/'inputs'/file,'w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,list(rows[0]));w.writeheader();w.writerows(rows)
print(len(coverage),len(out),sum(x['matched'] for x in out),sum(x['others']>=2 for x in out))
