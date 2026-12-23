"""只用当日因子学习次日入场再隔夜卖出的扣费盈亏方向。"""

import hashlib
import json
from pathlib import Path

import numpy as np
from daily_strength_rotation import evaluate
from daily_strength_train import CORE, DATA, frozen, inputs, rolling, save
from desk_replay import buy_order, settle
from youzi_quant.services.daily_strength import rank
from youzi_quant.services.flow_selection import quarter
from youzi_quant.services.short_portfolio import CASH


def label(
    tape, days: list[str], quarters: list[str], i: int, code: str, price: float
) -> tuple[int, float]:
    """以实际出场日确定标签成熟日，未成交只在次日确定。"""
    j = i + 1
    if j >= len(days):
        return len(days), np.nan
    if quarters[i] != quarters[j]:
        return j, 0.0
    order = {"day": days[i], "code": code, "price": price}
    pos = buy_order(
        order, tape.get((days[j], code)), days[j], j, round(CASH * 100), False
    )
    if not pos:
        return j, 0.0
    for k in range(j, len(days)):
        bar = tape.get((days[k], code))
        if not bar:
            return len(days), np.nan
        trade = settle(pos, days[k], k, bar, False, None)
        if trade:
            return k, float(np.sign(trade["profit"]))
        if k == j and not pos.get("trigger"):
            pos.update(trigger=days[j], reason="补充短持")
    return len(days), np.nan


def study(root: Path) -> dict:
    """保持正式入选，新增观察仅在无正式信号日参与研究账户。"""
    ref, tape = frozen(root)
    original = ref["daily"]["official"]
    raw = tape.raw
    days = raw["days"].tolist()
    quarters = list(map(quarter, days))
    ids, x = inputs(raw)
    t = raw["t"][ids]
    codes = raw["codes"][raw["c"][ids]]
    target = np.empty(len(t))
    known = np.empty(len(t), dtype=int)
    for i, time in enumerate(t):
        known[i], target[i] = label(
            tape, days, quarters, int(time), str(codes[i]), float(x[i, 0])
        )
    print("未结", int(np.isnan(target).sum()))
    models = []
    scores, meta = rolling(raw["days"], t, x, known, target, CORE, last_models=models)
    if len(meta["folds"]) != 32:
        raise ValueError("滚动季度不完整")
    variants = {k: dict(original) for k in ("night", "night_positive")}
    for i, day in enumerate(days):
        if day < "2019" or day in original:
            continue
        left, right = np.searchsorted(t, [i, i + 1])
        if left == right:
            continue
        part = slice(left, right)
        order, _ = rank(codes[part], x[part], scores[part], prefer_active=False)
        first = left + order[0]
        variants["night"][day] = str(codes[first])
        if scores[first] > 0:
            variants["night_positive"][day] = str(codes[first])
    result = evaluate(root, tape, original, variants, ("short", "both"))
    model = models[0].encode()
    save(root / "daily-overnight-2026Q4.txt", model)
    return dict(
        result,
        training=meta,
        model=hashlib.sha256(model).hexdigest(),
        unresolved=int(np.isnan(target).sum()),
        signals=variants,
    )


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / "daily-strength-overnight-v1.json",
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode(),
    )
    print(result["passed"])
