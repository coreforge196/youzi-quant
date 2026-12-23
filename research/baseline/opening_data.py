"""Reconstruct historical gap distribution using only prior records for each event."""
import sys,duckdb,csv
from factors import e,signals,days,idx
db=duckdb.connect(sys.argv[1],read_only=True,config={'threads':2,'memory_limit':'1200MB','enable_external_access':False})
db.execute('create temp table sel(c varchar,d date)')
db.executemany('insert into sel values (?,?)',[(r['c'],days[idx[r['d']]+1]) for r in signals if '2024'<=r['d']<=days[-3]])
q="""with prices as (select symbol c,trade_date d,100*(open/preclose-1) gap
from bars join security_master using(security_id)
where tradestatus=1 and preclose>0 and open>0 and amount>0 and trade_date >= '2023-10-01'
and symbol in (select c from sel)),
raw as (select c,d,gap,count(*) over w n,quantile_cont(gap,0.8) over w q80,median(gap) over w med from prices
window w as (partition by c order by d rows between 20 preceding and 1 preceding))
select c,d,gap,n,q80,med from raw join sel using(c,d) order by d,c"""
a=db.sql(q).fetchall()
with open(e.ROOT/'inputs'/'gaps.csv','w',encoding='utf-8-sig',newline='') as f:
    w=csv.writer(f);w.writerow(['code','entry','gap','n','q80','med']);w.writerows(a)
print('gaps',len(a))
