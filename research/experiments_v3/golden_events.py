"""对命中股票日逐一按单笔 4 万元独立撮合，不假设能同时全仓。"""

import json
from pathlib import Path

import numpy as np
from golden_study import (
    CASH,
    DATA,
    WINDOWS,
    account,
    buy_order,
    frozen,
    orders,
    quarter,
    save,
    select,
    settle,
)


def event(tape, days, i: int, code: str, price: float) -> float | str:
    """复用单仓成本与持有逻辑，在期末区分未结与不能成交。"""
    day = days[i]
    if i + 1 >= len(days):
        return "pending"
    entry = days[i + 1]
    if quarter(day) != quarter(entry):
        return "blocked"
    order = {"day": day, "price": price, "code": code}
    pos = buy_order(order, tape[entry, code], entry, i + 1, round(CASH * 100), False)
    if not pos:
        return "blocked"
    for j in range(i + 1, len(days)):
        d = days[j]
        bar = tape[d, code]
        if bar is None:
            return "missing"
        trade = settle(pos, d, j, bar, False, None)
        if trade:
            return trade["net"]
    return "pending"


def study(root: Path) -> dict:
    """同一交易日、同一代码只算一次，复用到各个独立分组。"""
    ref, tape = frozen(root)
    original = ref["daily"]["official"]
    raw = tape.raw
    hits = {}
    variants, _ = select(root, raw, all_hits=hits)
    expected = json.loads((root / "golden-study-v2.json").read_bytes())
    if variants != expected["daily"]:
        raise ValueError("首名未复现")
    windows = {}
    for key, start, end in WINDOWS:
        days = [d for d in raw["days"].tolist() if start <= d < end]
        group = {name: [] for name in variants}
        guard = {}
        for i, day in enumerate(days):
            pool = hits.get(day, {})
            t = tape.days[day]
            result = {}
            for index in pool.get("ma", []):
                code = str(raw["codes"][index])
                result[index] = event(tape, days, i, code, raw["close"][t, index] / 100)
                if code == original.get(day) and index in pool.get("size", []):
                    guard[day] = code
            for name, indices in pool.items():
                group[name].extend(result[j] for j in indices)
        stats = {}
        for name, values in group.items():
            if len(values) != expected["windows"][key][name]["events"]:
                raise ValueError("信号数不符")
            returns = np.array([v for v in values if not isinstance(v, str)])
            missing = values.count("missing")
            stress = (
                (returns.sum() - 100 * missing) / (len(returns) + missing)
                if returns.size or missing
                else None
            )
            stats[name] = {
                "missing": missing,
                "stress": stress,
                "count": len(values),
                "closed": len(returns),
                "blocked": values.count("blocked"),
                "pending": values.count("pending"),
                "mean": float(returns.mean()) if returns.size else None,
                "median": float(np.median(returns)) if returns.size else None,
                "win": float((returns > 0).mean() * 100) if returns.size else None,
            }
        gate = account(tape, days, orders(tape, guard), set(), False) if guard else {}
        windows[key] = {"events": stats, "gate": gate, "signals": len(guard)}
        print(key, len(guard), stats["window"], flush=True)
    return windows


if __name__ == "__main__":
    save(
        DATA / "golden-events-v2.json",
        json.dumps(study(DATA), ensure_ascii=False, allow_nan=False).encode(),
    )
