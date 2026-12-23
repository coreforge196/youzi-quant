"""冻结库之后的主板收盘 R 样本。用过去十日预热，逐日复用收盘筛选规则。"""
from datetime import date
from pathlib import Path
from typing import Iterator

from youzi_quant.repositories.archive import main_board
from youzi_quant.repositories.increment import Increment
from youzi_quant.screening import screen
from youzi_quant.services.pullback_model import features


def eligible(days: list[str], series: dict, code: str, listed: str) -> dict | None:
    """按当日可见的上市日和日线判定，不按今天的上市状态剔除历史股票。"""
    if not listed or (date.fromisoformat(days[-1])-date.fromisoformat(listed)).days<90:
        return None
    if any(not series.get(d) for d in days[-10:]):
        return None
    close, previous, _ = series[days[-1]]
    if close<200 or not 95*previous<=100*close<=99*previous:
        return None
    hits = [d for d in days[-6:-1] if series[d][0]==(series[d][1]*11+5)//10]
    if not hits:
        return None
    row, change, prev = screen.metrics(days,series,code,"","",hits)
    if not screen.pullback_reason(row,change,prev):
        return row
    return None


def daily_samples(root: Path, cutoff: str, days: list[str]) -> Iterator[tuple[str, list[dict], dict]]:
    """逐日生成原策略前三名切片，先排序再按 10 元上限过滤。"""
    path = root / "ashare_pit.duckdb"
    store = Increment(path)
    window, _, warmup = main_board(path,date.fromisoformat(cutoff))
    history = {}
    for code, day, close, pc, amount, volume, trading, st in warmup:
        if trading==1 and st==0 and all(v and v>0 for v in (close,pc,amount,volume)):
            history.setdefault(code,{})[day.isoformat()] = [round(close*100),round(pc*100),amount/10000]
    for day in days:
        window.append(day)
        quotes = {}
        pool = []
        for code, listed, opening, close, pc, amount, volume, trading, st in store.training_bars(day):
            quotes[day,code] = (opening or 0,close or 0,pc or 0,int(trading==1),int(st!=0),amount or 0)
            if trading!=1 or st!=0 or not all(v and v>0 for v in (close,pc,amount,volume)):
                continue
            series = history.setdefault(code,{})
            series[day] = [round(close*100),round(pc*100),amount/10000]
            row = eligible(window,series,code,listed)
            if row:
                pool.append(row)
        if not quotes:
            raise ValueError("已登记交易日没有主板行情")
        old = window.pop(0)
        for series in history.values():
            series.pop(old,None)
        picks = []
        for r in sorted(pool,key=screen.sortkey)[:3]:
            if r["price"] <= 10:
                x = features(r["price"],r["r"],r["r5"],r["amount"],r["avg"])
                picks.append(dict(day=day, code=r["code"], price=x[0], x=x))
        yield day, picks, quotes
