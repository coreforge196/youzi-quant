"""MACD 与 520 入场对照。按收盘顺序生成信号，再交给原单仓账本。"""
import json
from datetime import date
from statistics import mean

import numpy as np

from anticipate import Tape
from desk_replay import buy_order, replay_desk, settle, summarize
from youzi_quant.config import DATA
from youzi_quant.services.flow_selection import quarter
from youzi_quant.services.short_portfolio import CASH, MissingExitError

NAMES = ("成交额对照", "普通金叉", "零上金叉", "零下金叉", "上穿零轴", "绿柱双缩",
         "红柱再放大", "二次金叉", "底背离金叉", "日线520", "520回踩", "520回踩加MACD", "周线520")


def plans(raw: dict) -> dict:
    """只用当日和此前数据，周末位置仅由交易日历确认。所有价格为分。"""
    prices, status, days = raw["close"], raw["status"], raw["days"]
    count = len(raw["codes"])
    weeks = [date.fromisoformat(day).isocalendar()[:2] for day in days]
    ends = []
    results = {name: {} for name in NAMES}
    length = np.zeros(count, dtype=int)
    fast = slow = dea = dif = hist = np.zeros(count)
    last_cross = last_ma = np.full(count, -100)
    difs, columns = [], []
    for i, day in enumerate(days.tolist()):
        p, pc, amount = prices[i], raw["prev"][i], raw["amount"][i]
        ok = (status[i] == 1) & (p > 0) & (pc > 0) & (amount > 0)
        if i:
            length = np.where(ok, 1 + length * (pc == prices[i-1]), 0)
        else:
            length = ok.astype(int)
        reset = length <= 1
        fast = np.where(reset, p, fast + (p-fast)*2/13)
        slow = np.where(reset, p, slow + (p-slow)*2/27)
        old = dif
        dif = fast - slow
        dea = np.where(reset, 0., dea + (dif-dea)*.2)
        cross = (hist <= 0) & (dif > dea)
        hist = 2*(dif-dea)
        difs.append(dif)
        columns.append(hist)
        complete_week = i+1 < len(days) and weeks[i] != weeks[i+1]
        if complete_week:
            ends.append(i)
        if i < 22:
            continue
        ma = prices[i-4:i+1].sum(axis=0)
        ma20 = prices[i-19:i+1].sum(axis=0)
        yesterday = ma - p + prices[i-5]
        prior20 = ma20 - p + prices[i-20]
        golden = (yesterday*4 <= prior20) & (ma*4 > ma20)
        bounce = ((i-last_ma <= 20) & (ma*4 > ma20) & (prior20 < ma20)
                  & (prices[i-1]*5 <= yesterday)
                  & (abs(prices[i-1]*20-prior20)*100 <= 2*prior20)
                  & (prices[i-1] <= prices[i-6]) & (ma > yesterday) & (p*5 > ma))
        repeat = cross & (i-last_cross <= 20) & (length > i-last_cross)
        last_cross = np.where(cross, i, last_cross)
        last_ma = np.where(golden, i, np.where(ma*4 <= ma20, -100, last_ma))
        if day < "2019":
            continue
        base = ((length >= 60) & (p >= 100) & (p <= 1000) & (amount >= 1e7)
                & (p*100 < pc*105) & (p*100 <= prices[i-5]*108))
        a, b, c = columns[-4:-1]
        shrinking = (hist < 0) & (hist > c) & (c > b) & (b <= a)
        grow = (hist > c) & (c > 0) & (c < b)
        divergence = (cross & (length >= 80)
                      & (prices[i-9:i+1].min(axis=0) < prices[i-19:i-9].min(axis=0))
                      & (np.minimum.reduce(difs[-10:]) > np.minimum.reduce(difs[-20:-10])))
        weekly = np.zeros(count, dtype=bool)
        if complete_week and len(ends) >= 21:
            w = prices[ends[-21:]]
            weekly = ((length >= i-ends[-21]+1)
                      & (w[-6:-1].sum(axis=0)*4 <= w[:-1].sum(axis=0))
                      & (w[-5:].sum(axis=0)*4 > w[1:].sum(axis=0)))
        rules = (base, cross, cross & (dea > 0), cross & (dif < 0),
                 (old <= 0) & (dif > 0), shrinking, grow, repeat, divergence,
                 golden, bounce, bounce & (hist > c), weekly)
        for name, mask in zip(NAMES, rules, strict=True):
            ids = np.flatnonzero(base & mask)
            if ids.size:
                # 代码已排序，argmax 保留同额股票中首个代码。
                j = ids[amount[ids].argmax()]
                results[name][day] = [dict(day=day, code=str(raw["codes"][j]), price=float(p[j])/100, risk=3)]
    return results


def isolated(days: list[str], index: int, order: dict, tape: Tape) -> float | None:
    """独立事件允许交易重叠。用原成交函数核对每次第一名的净收益。"""
    start = index + 1
    if start >= len(days):
        return None
    code = order["code"]
    pos = buy_order(order, tape.get((days[start], code)), days[start], start, round(CASH*100), False)
    if not pos:
        return None
    for i in range(start, len(days)):
        bar = tape.get((days[i], code))
        if bar is None:
            raise MissingExitError(f"{days[i]} {code} 持仓行情缺失")
        trade = settle(pos, days[i], i, bar, False, None)
        if trade:
            return trade["net"]
    return None


def evaluate(days: list[str], plan: dict, tape: Tape) -> dict:
    """复用单仓撮合，独立核算加费和去除三次最大盈利信号后的路径。"""
    picks = {d:plan[d] for d in days if d in plan}
    run = replay_desk(days, picks, tape)
    result = summarize(run)
    trades = run["trades"]
    winners = sorted((t for t in trades if t["profit"] > 0), key=lambda t:-t["profit"])
    omit = {t["signal"] for t in winners[:3]}
    reduced = {d:v for d,v in picks.items() if d not in omit}
    result["trimmed"] = summarize(replay_desk(days, reduced, tape))["total"]
    result["stress"] = summarize(replay_desk(days, picks, tape, stress=True))["total"]
    result["signals"] = len(picks)
    result["mean"] = mean(t["net"] for t in trades) if trades else None
    result["nav"] = run["ledger"][-1]["nav"]
    result["start"], result["end"] = days[0], days[-1]
    events = []
    for i in range(len(days)-1):
        if days[i] not in picks:
            continue
        if quarter(days[i]) != quarter(days[i+1]):
            continue
        net = isolated(days, i, picks[days[i]][0], tape)
        if net is not None:
            events.append(net)
    result.update(events=len(events), event_mean=mean(events) if events else None)
    return result


def compare() -> dict:
    """仅读取冻结截面的原始日线，不加载训练标签。"""
    with np.load(DATA / "anticipate-19.npz", allow_pickle=False) as src:
        raw = {k:src[k] for k in ("days","codes","opening","prev","close","status","amount")}
    days = raw["days"].tolist()
    codes = raw["codes"].tolist()
    assert days == sorted(set(days)) and days[-1] == "2026-12-17"
    assert codes == sorted(set(codes)) and all(c.startswith(("00","60")) for c in codes)
    selections = plans(raw)
    tape = Tape(raw)
    windows = {"early":[d for d in days if "2019" <= d < "2024"], "recent":[d for d in days if d >= "2024"]}
    report = {}
    for name, plan in selections.items():
        scores = {key:evaluate(cal, plan, tape) for key, cal in windows.items()}
        report[name] = dict(**scores, passed=all(s["closed"] >= 30 and min(s["total"], s["stress"]) > 0
                                                for s in scores.values()))
    return report


if __name__ == "__main__":
    print(json.dumps(compare(), ensure_ascii=False, indent=2, allow_nan=False))
