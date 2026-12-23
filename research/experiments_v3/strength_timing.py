"""实验 64～66。分开验证信号日是否入场、买入日收盘是否提前退出。"""

import hashlib
import json
import math
import sys
from collections import Counter
from datetime import date
from itertools import groupby
from pathlib import Path

import numpy as np
from youzi_quant.services.short_portfolio import CASH, MissingExitError

from desk_replay import buy_order, quarter, replay_desk, settle
from desk_study import Sample, account, prepare
from eligible_rank import TEST_QUARTERS, train
from leader_features import load_snapshots
from leader_train import fit_regression
from regime_train import CONTEXT, day_weights, environment
from speed_train import DATA, END
from strength_goals import periods
from strength_rank import FIELDS, STRONG_FIELDS, strong_inputs
from strength_retrain import rerank

MEDIANS = ("industry", "r5", "r20", "amount", "multiple")
ENTRY = CONTEXT + ("breadth", "limits", "pool", "strong") + MEDIANS
EXIT = CONTEXT + (
    "gap",
    "body",
    "range",
    "location",
    "amount_ratio",
    "since_buy",
    "speed",
    "growth",
    "loss",
    "flow",
)


def mature(times: np.ndarray, known: np.ndarray, boundary: int) -> np.ndarray:
    """决策日相同的记录必须一起成熟，尚未退出者的可知日用日历长度表示。"""
    if times.shape != known.shape or np.any(np.diff(times) < 0) or np.any(known <= times):
        raise ValueError("决策日或可知日顺序异常")
    if not len(times):
        return np.array([], dtype=int)
    _, first, sizes = np.unique(times, return_index=True, return_counts=True)
    ready = np.maximum.reduceat(known, first) < boundary
    return np.flatnonzero(np.repeat(ready, sizes))


def rolling(
    days: np.ndarray,
    times: np.ndarray,
    matrix: np.ndarray,
    known: np.ndarray,
    target: np.ndarray,
    fields: tuple[str, ...],
    *, last_models: list[str] | None = None,
    first_quarter: str = TEST_QUARTERS[0],
) -> tuple[np.ndarray, dict]:
    """预热期不评分。按决策日截断，模型回读确认预测，记录每季最晚可知日。"""
    if matrix.shape != (len(times), len(fields)) or np.isinf(matrix).any():
        raise ValueError("择时输入不完整")
    scores = np.full(len(times), np.nan)
    folds = []
    digest = hashlib.sha256()
    quarters = TEST_QUARTERS[TEST_QUARTERS.index(first_quarter):]
    for start, stop in zip(quarters, (*quarters[1:], "2027-01-01"), strict=True):
        begin, end = np.searchsorted(days, [start, stop])
        left, right = np.searchsorted(times, [begin, end])
        rows = mature(times[:left], known[:left], begin)
        if not rows.size or left == right or not np.isfinite(target[rows]).all():
            raise ValueError("训练或预测缺少有效记录")
        scores[left:right], model = fit_regression(
            matrix[:left], rows, target[rows], day_weights(times[rows]), fields, matrix[left:right]
        )
        if last_models is not None and start == TEST_QUARTERS[-1]:
            last_models.append(model)
        digest.update(model.encode())
        last = str(days[known[rows].max()])
        if last >= start:
            raise ValueError("使用了预测季度尚未公开的结局")
        folds.append(
            {
                "start": start,
                "last": last,
                "count": len(rows),
                "dates": len(np.unique(times[rows])),
                "test": int(right - left),
            }
        )
    tested = days[times] >= first_quarter
    if not np.isfinite(scores[tested]).all() or not np.isnan(scores[~tested]).all():
        raise ValueError("预测覆盖错误")
    return scores, {
        "fields": fields,
        "folds": folds,
        "tested": int(tested.sum()),
        "model_sha256": digest.hexdigest(),
        "scores_sha256": hashlib.sha256(scores[tested].tobytes()).hexdigest(),
    }


def entry_training(sample: Sample, context: np.ndarray, daily: dict) -> tuple[set[str], dict]:
    """预测全池均值，避免同日去中心后择时信号消失。"""
    days = sample.tape.raw["days"]
    times, first, sizes = np.unique(sample.times, return_index=True, return_counts=True)
    known = np.maximum.reduceat(sample.known, first)
    targets = np.add.reduceat(sample.growth, first) / sizes
    indices = [FIELDS.index(name) for name in MEDIANS]
    medians = [
        np.median(sample.matrix[i : i + n, indices], axis=0) for i, n in zip(first, sizes, strict=True)
    ]
    matrix = np.column_stack(
        (
            context[times],
            sample.matrix[first, FIELDS.index("breadth")],
            sample.matrix[first, FIELDS.index("limits")],
            sizes,
            [daily[d] for d in days[times]],
            medians,
        )
    )
    scores, meta = rolling(days, times, matrix, known, targets, ENTRY)
    return set(days[times[scores > 0]].tolist()), meta


def opening(sample: Sample, row: int, days: list[str]) -> tuple[dict, dict] | None:
    """用独立四万元账户检查次日开盘能否成交，价格边界与原版一致。"""
    t, c = int(sample.times[row]), int(sample.stocks[row])
    if t + 1 >= len(days) or quarter(days[t]) != quarter(days[t + 1]):
        return None
    raw = sample.tape.raw
    code = str(raw["codes"][c])
    order = {"code": code, "day": days[t], "price": int(raw["close"][t, c]) / 100, "risk": 3}
    bar = sample.tape.get((days[t + 1], code))
    pos = buy_order(order, bar, days[t + 1], 1, round(CASH * 100), False)
    return (order, pos) if pos else None


def exit_features(raw: dict, t: int, c: int, context: np.ndarray, scores: np.ndarray) -> list[float]:
    """只读取信号日与买入当日收盘前的数据。"""
    i = t + 1
    op, pc, close, high, low = (float(raw[key][i, c]) for key in ("opening", "prev", "close", "high", "low"))
    if not (0 < low <= min(op, close) <= max(op, close) <= high and pc > 0 and raw["amount"][t, c] > 0):
        raise ValueError("首日价格或信号日成交额错误")
    position = (close - low) / (high - low) if high > low else 0.5
    return [
        *context[i],
        op / pc - 1,
        (close - op) / pc,
        (high - low) / pc,
        position,
        raw["amount"][i, c] / raw["amount"][t, c],
        close / op - 1,
        *scores,
    ]


def exit_training(sample: Sample, context: np.ndarray) -> tuple[set[tuple], dict]:
    """先确定可决策集合，再计算两条路径差。未平仓仍打分，但不作训练标签。"""
    tape = sample.tape
    raw = tape.raw
    days = raw["days"].tolist()
    keys, times, matrix, labels, known = [], [], [], [], []
    for row, t in enumerate(sample.times.tolist()):
        bought = opening(sample, row, days)
        if not bought:
            continue
        order, pos = bought
        code, decision = order["code"], days[t + 1]
        settle(pos, decision, 1, tape.get((decision, code)), False, None)
        if pos.get("trigger"):
            continue
        times.append(t + 1)
        keys.append((days[t], code, decision))
        matrix.append(exit_features(raw, t, sample.stocks[row], context, sample.scores[row]))
        resolved, delta = len(days), math.nan
        if sample.known[row] < len(days):
            try:
                early = replay_desk(
                    days[t : sample.known[row] + 1], {days[t]: [order]}, tape, exit_signal=lambda *_: True
                )
            except MissingExitError:
                early = None
            if early and not early["trades"]:
                # 原路径可能到期收盘卖出，而新路径同日开盘仍然受限。
                try:
                    early = replay_desk(days[t:], {days[t]: [order]}, tape, exit_signal=lambda *_: True)
                except MissingExitError:
                    early = None
            if early and early["trades"]:
                resolved = max(int(sample.known[row]), tape.days[early["trades"][0]["exit"]])
                delta = 100 * math.log(early["cash"] / CASH) - sample.growth[row]
        known.append(resolved)
        labels.append(delta)
    scores, meta = rolling(
        raw["days"], np.asarray(times), np.asarray(matrix), np.asarray(known), np.asarray(labels), EXIT
    )
    return {keys[r] for r in np.flatnonzero(scores > 0)}, meta


def coverage_end(tape, days: list[str], entry: int, code: str) -> int:
    """对任何允许提前退出的路径，给出保守的最晚持仓日，包含卖出当天。"""
    for i in range(entry + 8, len(days)):
        bar = tape.get((days[i], code))
        if bar is None:
            return len(days) - 1
        op, close, prev, trading, risk, amount = bar
        if not trading or min(op, close, prev, amount) <= 0:
            continue
        step = 5 if risk else 10
        ref = round(prev * 100)
        bottom = (ref * (100 - step) + 50) // 100
        top = (ref * (100 + step) + 50) // 100
        if all(bottom < round(p * 100) < top for p in (op, close)):
            return i
    return len(days) - 1


def empty_windows(days: list[str], active: np.ndarray) -> dict:
    """只对固定截止日统计，剔除未完周和未完月，跨年周按 ISO 周合并。"""
    if days[-1] != END or len(days) != len(active):
        raise ValueError("冻结时界不符")
    result = {}
    for unit in ("week", "month"):

        def period(i: int, unit: str = unit) -> str | tuple[int, int]:
            return date.fromisoformat(days[i]).isocalendar()[:2] if unit == "week" else days[i][:7]

        groups = [list(g) for _, g in groupby(range(len(days)), key=period)][:-1]
        empty = [days[g[0]] for g in groups if not active[g].any()]
        result[unit] = {"count": len(groups), "forced_zero": len(empty), "first": empty[:3]}
    return result


def coverage(sample: Sample, rows: np.ndarray, cal: list[str]) -> np.ndarray:
    """并集允许所有合规候选同时持有，故不可能少算单仓可用交易日。"""
    days = sample.tape.raw["days"].tolist()
    active = np.zeros(len(days), dtype=bool)
    left = sample.tape.days[cal[0]]
    for r in rows:
        if sample.times[r] < left:
            continue
        bought = opening(sample, r, days)
        if bought:
            i = int(sample.times[r]) + 1
            stop = coverage_end(sample.tape, days, i, bought[0]["code"])
            active[i : stop + 1] = True
    return active[left : left + len(cal)]


def attribution(run: dict, tape) -> dict:
    """事后拆分平仓结果，单独对平已实现损益。"""
    out = {}
    for name in ("reason", "entry"):
        counts, amounts = Counter(), Counter()
        for tr in run["trades"]:
            op, close = tape.get((tr["entry"], tr["code"]))[:2]
            group = tr["reason"] if name == "reason" else ("收涨" if close > op else "收平或收跌")
            counts[group] += 1
            amounts[group] += round(100 * tr["profit"])
        if sum(amounts.values()) != round(run["realized"] * 100):
            raise ValueError("拆分未对平")
        out[name] = {k: {"count": n, "net": amounts[k] / 100} for k, n in counts.items()}
    return out


def failures(stats: dict, full: bool) -> list[str]:
    """不因无法达到某个目标而删除条件或空仓期间。"""
    s = stats["summary"]
    checks = {"胜率不足60%": (s["win"] or 0) >= 60}
    if full:
        checks.update(
            {
                "未能每周达40%": stats["week_hits"] == stats["week_count"] > 0,
                "未能每月达30%": s["hits"] == s["months"] > 0,
            }
        )
    return [k for k, v in checks.items() if not v]


def compare_paths(stats: dict, controls: list[dict]) -> list[str]:
    trial = stats["summary"]
    failed = failures(stats, False)
    for key, title in (("total", "标准"), ("stress", "压力"), ("trimmed", "去三笔")):
        if trial[key] <= max(0.0, *(c["summary"][key] for c in controls)):
            failed.append(title + "收益未超过零和两对照")
    if trial["drawdown"] < max(-30.0, *(c["summary"]["drawdown"] for c in controls)):
        failed.append("回撤超限或扩大")
    if (trial["win"] or 0) < max(c["summary"]["win"] for c in controls):
        failed.append("胜率下降")
    if trial["closed"] < 40:
        failed.append("平仓不足40笔")
    return failed


def prepare_controls(root: Path) -> tuple[Sample, np.ndarray, np.ndarray, dict, dict, dict]:
    """三组实验共用强势特征、原模型训练时界和对照首名。"""
    daily = json.loads(Path(__file__).with_name("strength_59.json").read_bytes())["daily"]
    reference = json.loads(Path(__file__).with_name("strength_rank_60.json").read_bytes())
    sample = prepare(root)
    raw = sample.tape.raw
    days = raw["days"]
    snaps, mapping = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    rows, x = strong_inputs(sample, snaps, mapping, daily)
    scores, meta = train(
        days, sample.times[rows], x, sample.known[rows], sample.growth[rows], fields=STRONG_FIELDS
    )
    if meta != reference["training"] or days[-1] != END:
        raise ValueError("强中择优未复现")
    return sample, rows, x, rerank(sample, rows, scores), daily, reference


def study(root: Path) -> dict:
    """复核原对照，分析持仓约束及入场和退出对扣费收益的影响。"""
    previous = json.loads(Path(__file__).with_name("strength_goals_63.json").read_bytes())
    sample, rows, _, ranked, daily, reference = prepare_controls(root)
    raw = sample.tape.raw
    days = raw["days"]
    context = environment(raw)
    entry, train_in = entry_training(sample, context, daily)
    exit_keys, train_out = exit_training(sample, context)
    allowed = {day: orders for day, orders in ranked.items() if day in entry}

    def early(signal: str, code: str, day: str) -> bool:
        return (signal, code, day) in exit_keys

    plans = {
        "base": (sample.plan, None),
        "learned": (ranked, None),
        "timing": (allowed, None),
        "first": (ranked, early),
        "both": (allowed, early),
    }
    windows, constraints = {}, {}
    for key, start, stop in (("full", "2019", "9999"), ("early", "2019", "2024"), ("recent", "2024", "9999")):
        cal = days[(days >= start) & (days < stop)].tolist()
        masks = {}
        if stop == "9999":
            constraints[key] = {}
            for group, selected in (("base", np.arange(len(sample.times))), ("learned", rows)):
                masks[group] = coverage(sample, selected, cal)
                constraints[key][group] = empty_windows(cal, masks[group])
        stats = {}
        for method, (plan, callback) in plans.items():
            run = replay_desk(cal, plan, sample.tape, exit_signal=callback)
            result = account(cal, sample.tape, plan, callback)
            if method in ("base", "learned"):
                expected = (
                    reference["segments"][start][method]
                    if key == "early"
                    else previous["windows"][start][method]["summary"]
                )
                if result != expected:
                    raise ValueError("原单仓对照有变化")
            if masks:
                mask = masks["base" if method == "base" else "learned"]
                if any(
                    not ok and day["before"] != day["nav"]
                    for ok, day in zip(mask, run["ledger"], strict=True)
                ):
                    raise ValueError("持仓覆盖低估")
            calendar = periods(run["ledger"])
            for unit in ("weeks", "months", "years"):
                calendar.pop(unit)
            record = dict(summary=result, **calendar, attribution=attribution(run, sample.tape))
            if key == "full":
                record["failed"] = failures(record, True)
            elif method not in ("base", "learned"):
                record["failed"] = compare_paths(record, [stats["base"], stats["learned"]])
            stats[method] = record
        windows[key] = stats
    passed = {k: all(not w[k]["failed"] for w in windows.values()) for k in ("timing", "first", "both")}
    return {
        "revision": "strength-timing-66",
        "end": END,
        "training": {"entry": train_in, "exit": train_out},
        "constraints": constraints,
        "windows": windows,
        "passed": passed,
    }


if __name__ == "__main__":
    report = study(DATA)
    blob = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    with Path(sys.argv[1]).open("xb") as output:
        output.write(blob.encode("utf-8"))
    print(report["passed"])
