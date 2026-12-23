"""实验 14。按连续交易日找到放量突破后的首次均线回踩，独立训练和记账。"""
from collections import defaultdict, deque
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import numpy as np

from account_return import summarize
from rebound import RULES, forecast
from rotation_model import labels
from youzi_quant.config import BASELINE, DATA
from youzi_quant.repositories import rotation_history as source
from youzi_quant.repositories.increment import Increment
from youzi_quant.repositories.training_archive import archive
from youzi_quant.services import rotation
from youzi_quant.services.daily_target import measure, strong_weeks
from youzi_quant.services.short_portfolio import replay

GROUPS = dict(raw="成交额原序", model="净收益回归", joint="收益与方向联合",
              matched="回归同名额原序", model_probe="回归试仓", joint_probe="联合试仓")


def first_touch(code: str, multiple: float, bars: list) -> dict | None:
    """前 60 日预热，索引 60 为启动日。首次触碰后无论成败都停止判断。"""
    last = fast = slow = 0.
    for i, bar in enumerate(bars):
        if not bar:
            break
        day, close, ref, low, high, volume, amount, sector = bar
        if (not low or not high or not 0 < low <= close <= high
                or (i and round(last*100) != round(ref*100))):
            break
        fast = fast + 2*(close-fast)/11 if i else close
        slow = slow + 2*(close-slow)/21 if i else close
        last = close
        if i <= 60 or low > fast:
            continue
        if fast <= slow or close < slow or not 2 <= close <= 10 or round(close*100)*100 >= round(ref*100)*103:
            return None
        launch = bars[60]
        return dict(day=day, code=code, price=close, amount=amount, sector=sector,
                    start=launch[0], features=[
                        close, 100*(launch[1]/launch[2]-1), multiple, i-60, 100*(close/launch[1]-1),
                        100*(close/fast-1), 100*(fast/slow-1), volume/launch[5], amount/1e8,
                        (close-low)/(high-low) if high>low else np.nan, 100*(close/ref-1)])
    return None


def pools_at_close(db: duckdb.DuckDBPyConnection) -> dict:
    """数据库仅预筛启动日。数组以日历序号保留缺失交易日。"""
    db.execute("""
        CREATE OR REPLACE TEMP TABLE launches AS
        WITH start_rows AS (
            SELECT c,k,cents,prev,amt,vol, max(cents) OVER prior20 AS peak,
                   avg(vol) OVER prior5 AS average
            FROM universe WHERE ok
            WINDOW prior20 AS (PARTITION BY c ORDER BY k ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING),
                   prior5 AS (PARTITION BY c ORDER BY k ROWS BETWEEN 5 PRECEDING AND 1 PRECEDING)
        )
        SELECT c,k AS launch,vol/average AS multiple
            FROM start_rows WHERE cents>peak AND cents*100>=prev*103 AND amt>=1e8
                  AND vol>=1.5*average AND k>60
    """)
    lookup = {}
    # 分段聚合完整窗口，避免一次性构建全市场十余年的嵌套数组。
    last = db.execute("SELECT max(launch) FROM launches").fetchone()[0] or 0
    for first in range(1, last+1, 160):
        cursor = db.execute("""
        WITH needed AS (
            SELECT *, unnest(range(launch-60,launch+6)) AS k
            FROM launches WHERE launch BETWEEN ? AND ?
        )
        SELECT n.c, n.launch, n.multiple, list(CASE WHEN u.ok THEN
               struct_pack(day:=cast(u.d AS VARCHAR),price:=p,ref:=pc,low:=l,high:=h,
                           volume:=vol,amount:=amt,sector:=sector) END ORDER BY n.k)
        FROM needed n LEFT JOIN universe u USING(c,k)
        GROUP BY n.c,n.launch,n.multiple ORDER BY n.launch,n.c
        """,[first,first+159])
        while rows := cursor.fetchmany(256):
            for code, _, multiple, bars in rows:
                row = first_touch(code, multiple, [tuple(bar.values()) if bar else None for bar in bars])
                if row:
                    lookup[row["day"],code] = row
    pools = defaultdict(list)
    for row in lookup.values():
        pools[row["day"]].append(row)
    for group in pools.values():
        group.sort(key=lambda r:(-r["amount"],r["code"]))
    return pools


def features(row: dict, topics: list[dict]) -> list[float]:
    """缺少行业代理则保留缺失，不按现在的行业倒推。"""
    market = topics[0] if topics else {}
    topic = next((t for t in topics if t["name"] in rotation.mapped_topics(row["sector"])), {})
    return [*row["features"], market.get("breadth",np.nan), market.get("market",np.nan),
            topic.get("excess",np.nan), topic.get("share",np.nan)]


def probe(days: list[str], orders: dict, realized: list[tuple]) -> dict:
    """以原组的独立信号做纸面反馈，不用当日及以后退出的收益。"""
    lookup = {key: (exit_day,net) for exit_day,key,net in realized}
    exits = defaultdict(list)
    recent = deque(maxlen=10)
    selected = {}
    for day in days:
        picks = orders.get(day, [])
        active = len(recent)==10 and sum(recent)>0
        selected[day] = picks[:3 if active else 1]
        for row in picks:
            record = lookup.get((day,row["code"]))
            if record:
                exit_day, net = record
                if exit_day <= day:
                    raise ValueError("退出日必须晚于信号日")
                exits[exit_day].append(net)
        recent.extend(exits.pop(day, []))
    return selected


def study(root: Path, days: list[str], cutoff: str) -> dict:
    """重新训练两个模型，以相同历史池冻结六个对照组。"""
    with source.source(root, days, cutoff) as db:
        dates = source.historical_days(db) + days
        topics = rotation.rotation(source.sectors(db))
        market = strong_weeks([d for d in dates if d >= "2024"], source.index_changes(db,root,dates), topics)
        pools = pools_at_close(db)
        keys = {(d,r["code"]) for d, rows in pools.items() for r in rows}
        print("首次回踩样本",len(keys),flush=True)
        tape = source.quotes_for(db,keys)
    orders = {k:{} for k in GROUPS}
    orders["raw"] = {d:rows[:3] for d,rows in pools.items()}
    folds = forecast(dates,pools,tape,topics,orders,vector=features)
    if any(f["last_label"] and f["last_label"] >= f["start"] for f in folds):
        raise ValueError("训练标签越过季度边界")
    predictions = [[d,r["code"],r["start"],r["score"],r["direction"]]
                   for d in dates for r in pools[d] if "score" in r]
    realized = labels(dates,pools,tape,topics,rules=RULES,vector=lambda r,_:(r["day"],r["code"]))
    results, journals = [], []
    for first, end in (("2017","2024"),("2024","9999")):
        period = [d for d in dates if first<=d<end]
        for base in ("model","joint"):
            orders[base+"_probe"].update(probe(period,orders[base],realized))
        for stress in (False,True):
            for key, name in GROUPS.items():
                run = replay(orders[key],stress,period,tape,5,account=RULES)
                trades = run["trades"]
                stats = summarize(run["ledger"], trades)
                if abs(stats["profit"]-sum(t["profit"] for t in trades)-run["floating"])>.01:
                    raise ValueError("账本无法平衡")
                daily = measure(run["ledger"],market) if first=="2024" else None
                annual = 100*((stats["balance"]/stats["opening"])**(242/len(period))-1)
                results.append(dict(key=key,strategy=name,stress=stress,annual=annual,**stats,
                                    fees=run["fees"],remaining=run["remaining"],floating=run["floating"],
                                    signals=sum(len(orders[key].get(d,[])) for d in period),daily=daily))
                journals.append(trades)
    frozen = {key:{d:[r["code"] for r in rows] for d,rows in group.items() if rows and d>="2017"}
              for key,group in orders.items()}
    return dict(revision="ema-14",end=dates[-1],total=len(keys),folds=folds,results=results,
                orders=frozen,journals=journals,predictions=predictions,market=market)


def run(root: Path) -> None:
    """校验后独立落盘，不覆盖原模型和个人模拟盘。"""
    with (BASELINE/"inputs/calendar.csv").open(encoding="utf-8-sig") as file:
        dates = [r["d"] for r in csv.DictReader(file)]
    last = dates[-1]
    dates.extend(Increment(root/"ashare_pit.duckdb").verified_days(last))
    report = study(root,dates,last)
    payload = json.dumps(report,ensure_ascii=False,allow_nan=False).encode("utf8")
    path = root/"ema-14.json"
    with TemporaryDirectory(dir=root) as tmp:
        target = Path(tmp)/path.name
        target.write_bytes(payload)
        if path.exists():
            previous = path.read_bytes()
            old = json.loads(previous)
            if old["end"]>report["end"] or old["predictions"]!=[p for p in report["predictions"] if p[0]<=old["end"]]:
                raise ValueError("信号日预测发生变化，不覆盖前次记录")
            archive(root,previous,old["end"])
        archive(root,payload,report["end"])
        target.replace(path)
    print(report["folds"][-1])
    for row in report["results"]:
        print(row["start"],row["strategy"],int(row["stress"]),row["closed"],
              *(round(row[k],2) if row[k] is not None else None for k in ("total","win","drawdown","annual")))


if __name__ == "__main__":
    run(DATA)
