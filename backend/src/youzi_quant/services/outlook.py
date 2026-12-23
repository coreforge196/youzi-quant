"""单股历史相似窗口，只统计在观察日已完整结束的收盘变化。"""
from math import isfinite
from statistics import mean, median, quantiles

from youzi_quant.schemas.settings import PricePlan
from youzi_quant.screening.universe import board_reason
from youzi_quant.services.technicals import indicators, readings


def macd_phase(rows: list) -> str | None:
    """逐日用当时最近120根重算，标出过去20日最近一次交叉和当前柱的方向。"""
    history = [
        (r[8], r[9], r[1], r[2]) if len(r) >= 10 and r[3] == 1 else ()
        for r in rows[-140:]
    ]
    values = [readings(history[:i]).get("macd") for i in range(max(1, len(history)-20), len(history)+1)]
    if len(values) < 2 or values[-1] is None or values[-2] is None:
        return None
    current = values[-1]
    if current == 0:
        return "DIF 与 DEA 相等，等待确认"
    positive = current > 0
    count = 0
    cross = ""
    for offset in range(1, len(values)):
        prior, later = values[-offset-1], values[-offset]
        if prior is None:
            break
        if (positive and prior <= 0) or (not positive and prior >= 0):
            cross = str(rows[-offset][0]) + (" 金叉" if positive else " 死叉")
            if offset == 1:
                return cross + (" · 首根红柱" if positive else " · 首根绿柱")
            break
        if count == offset-1 and abs(later) < abs(prior):
            count += 1
    color = "红柱" if positive else "绿柱"
    if count:
        trend = f"{color}连续缩短 {count} 天"
    else:
        trend = color + ("放大" if abs(current) > abs(values[-2]) else "持平")
    return f"{cross} · {trend}" if cross else trend


def valid(rows: list) -> bool:
    for i, (_, close, previous, trading, st, volume, *_) in enumerate(rows):
        if trading != 1 or st != 0 or not all(
            value and isfinite(value) and value > 0 for value in (volume, close, previous)
        ):
            return False
        if i and round(rows[i-1][1]*100) != round(previous*100):
            return False
    return True


def comparable_window(rows: list) -> tuple[list[float], list[str]]:
    """仅对截止日前已登记的除权日串接参考昨收，历史样本和原始行情保持不变。"""
    prices = [0.0] * len(rows)
    scale = 1.0
    adjusted = []
    for i in range(len(rows)-1, -1, -1):
        row = rows[i]
        if not valid([row]):
            return [], []
        prices[i] = row[1] * scale
        if not i:
            continue
        prior = rows[i-1][1]
        if not prior or prior <= 0:
            return [], []
        if round(row[2]*100) != round(prior*100):
            if len(row) < 8 or not row[7] or row[7] <= 0:
                return [], []
            scale *= row[2] / prior
            adjusted.append(row[0])
    return prices, adjusted


def shape(prices: list[float]) -> tuple[bool, bool]:
    return prices[-1] >= prices[-6], prices[-1]*5 >= sum(prices[-5:])


def first_breakout(prices: list[float], index: int) -> int | None:
    """每一历史窗口单独冻结五日高低点，先破位即终止。"""
    window = [round(p*100) for p in prices[index-4:index+1]]
    high, low = max(window), min(window)
    for offset in range(1, 4):
        price = round(prices[index+offset]*100)
        if price < low:
            return None
        if price > high:
            return offset
    return None


def _signature(prices: list[float]) -> tuple[bool, bool, int]:
    """五日方向、均线位置和当日收盘方向完全一致。"""
    change = round(prices[-1]*100) - round(prices[-2]*100)
    return *shape(prices), (change > 0) - (change < 0)


def _distribution(rows: list, horizon: int) -> dict | None:
    """每个交易日都可作为起点。只检查到各自到期日，避免短期限受更远行情影响。"""
    prices, _ = comparable_window(rows[-6:])
    if len(prices) != 6:
        return None
    target = _signature(prices)
    multiple = prices[-1] / prices[0]
    moves, baseline = [], []
    spaced = 0
    next_index = 5
    for i in range(5, len(rows)-horizon):
        window = rows[i-5:i+horizon+1]
        if not valid(window):
            continue
        move = 100*(window[-1][1]/rows[i][1]-1)
        baseline.append(move)
        if _signature([r[1] for r in window[:6]]) != target:
            continue
        if abs(rows[i][1]/window[0][1] - multiple) > .05 + 1e-12:
            continue
        moves.append(move)
        if i >= next_index:
            spaced += 1
            next_index = i + 5
    if spaced < 20:
        return dict(days=horizon, samples=len(moves), spaced=spaced, control=len(baseline))
    low, center, high = quantiles(moves, n=4, method="inclusive")
    return dict(days=horizon, samples=len(moves), spaced=spaced, control=len(baseline),
                up=100*sum(v>0 for v in moves)/len(moves), median=center,
                low=low, high=high, baseline=median(baseline))


def _review(rows: list, horizon: int) -> dict | None:
    """仅复核刚到期的历史估计，不使用到期后的数据、不跨缺口。"""
    period = rows[-horizon-1:]
    if len(period) != horizon+1 or not valid(period):
        return None
    historical = _distribution(rows[:-horizon][-1500:], horizon)
    if not historical:
        return None
    actual = 100*(period[-1][1]/period[0][1]-1)
    center = historical.get("median")
    return dict(days=horizon, start=period[0][0], close=period[0][1], end=period[-1][0],
                median=center, actual=actual, error=actual-center if center is not None else None)


def estimate(rows: list, day: str, *, code: str = "", plan: PricePlan | None = None) -> dict:
    history = rows
    rows = history[-1500:]
    short, adjusted = comparable_window(rows[-6:])
    if len(short) < 6 or rows[-1][0] != day:
        raise ValueError("截止日缺少连续可比日线，暂不估计")
    prices = [float(row[1] or 0) for row in rows]
    current = shape(short)
    reference, matches = [], []
    excluded = 0
    for index in range(len(rows)-6, 4, -5):
        if not valid(rows[index-5:index+6]):
            excluded += 1
            continue
        reference.append(index)
        if shape(prices[index-5:index+1]) == current:
            matches.append(index)
    support = min(short[:-1])
    weak = short[-1] < support or (not current[1] and short[-2]*5 < sum(short[:-1]))
    result = dict(day=day, first=rows[0][0], samples=len(matches), control=len(reference),
                  excluded=excluded, support=support, weak=weak, close=prices[-1],
                  rising=current[0], above=current[1], horizons=[])
    result.update(name=rows[-1][6] if len(rows[-1]) > 6 else None, previous=rows[-1][2], adjusted=adjusted)
    # 与训练取同一交易日历。停牌和缺价保留断点，早期短元组无高低价。
    bars = [
        (r[8], r[9], r[1], r[2]) if len(r) >= 10 and r[3] == 1 else ()
        for r in rows[-120:]
    ]
    result["indicators"] = indicators(bars)
    result["technical"] = readings(bars)
    result["macd_phase"] = macd_phase(rows)
    recent, adjusted = comparable_window(rows[-21:])
    if len(recent) == 21:
        result["adjusted"] = adjusted
        last = recent[-1]
        high = max(recent[:-1])
        low = min(recent[-20:])
        run = (last/recent[-6]-1)*100
        month = (last/recent[0]-1)*100
        reasons = []
        if last*100 > recent[-6]*105:
            reasons.append("五日涨幅超过 5%")
        if last*100 > recent[0]*112:
            reasons.append("二十日涨幅超过 12%")
        if last*100 > low*115:
            reasons.append("距二十日低点超过 15%")
        volumes = [r[5] for r in rows[-6:]]
        result["trend"] = dict(ma5=mean(recent[-5:]), ma20=mean(recent[-20:]),
                               pressure=high, r5=run, r20=month, extended=reasons,
                               volume=volumes[-1]*5/sum(volumes[:-1]))
    last_fen = round(prices[-1]*100)
    trigger = round(max(short[-5:])*100)+1
    pause = board_reason(code) if code else ""
    if not pause and plan and not plan.min_fen <= last_fen <= trigger <= plan.max_fen:
        pause = "收盘价或突破价超出个人价格范围"
    if not pause:
        if weak:
            pause = "已出现转弱信号"
        elif "trend" not in result:
            pause = "缺少连续可比的二十日涨幅数据"
        elif result["trend"]["extended"]:
            pause = "前期涨幅已超限"
    result["entry"] = dict(trigger=trigger/100, invalid=round(min(short[-5:]), 2),
                           gap=(trigger-last_fen)*100/last_fen, pause=pause, rates=[])
    result["reviews"] = []
    result["insufficient"] = []
    for horizon in (1, 3, 5):
        distribution = _distribution(rows, horizon)
        if distribution:
            key = "horizons" if "median" in distribution else "insufficient"
            result[key].append(distribution)
        review = _review(history, horizon)
        if review:
            result["reviews"].append(review)
    if len(matches) < 20:
        return result
    events = {i:first_breakout(prices,i) for i in reference}
    for horizon in (1, 2, 3):
        hits = sum(events[i] is not None and events[i] <= horizon for i in matches)
        control_hits = sum(v is not None and v <= horizon for v in events.values())
        result["entry"]["rates"].append(dict(days=horizon, hits=hits, percent=hits*100/len(matches),
                                             baseline=control_hits*100/len(reference)))
    return result
