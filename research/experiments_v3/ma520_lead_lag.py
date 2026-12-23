"""行业前十的首次入榜与延后三日对照，按原限价拆解未成交。"""

import json
from collections import Counter
from itertools import pairwise
from pathlib import Path

import numpy as np
from anticipate import Tape
from desk_replay import buy_order, quarter
from golden_study import CASH, frozen, orders
from ma520_regime import dead_cross, ranks
from ma520_views import FILE, PANEL, SOURCES
from ma520_views_study import (
    BASE,
    DATA,
    PREDICTIONS,
    REPORT,
    RESULT,
    assess,
    digest,
    save,
    selections,
    verdict,
)

OUTPUT = "ma520-lead-lag-v1.json"


def classify(
    i: int, ranked: dict[int, list[int]], eligible: set[int], raw: dict
) -> dict[str, int]:
    """按完整原排名找第一只合格股，不用未来成交情况重排。"""
    choices = {}
    recent = set(ranked.get(i - 1, []))
    for j in ranked.get(i, []):
        if j not in recent:
            choices["fresh"] = j
            break
    for j in ranked.get(i - 3, []):
        if j not in eligible:
            continue
        choices.setdefault("lag", j)
        amount = raw["amount"][i - 9 : i + 1, j]
        price = raw["close"]
        stable = (
            95 * int(price[i - 3, j])
            <= 100 * int(price[i, j])
            <= 102 * int(price[i - 3, j])
        )
        if stable and amount[-3:].mean() < amount[:7].mean():
            choices["rest"] = j
            break
    return choices


def plans(root: Path, tape: Tape, retreat: dict, leader: dict, base: dict) -> dict:
    """按交易日索引平移，跨季仅保留当时已冻结的分数。"""
    raw = tape.raw
    with np.load(root / PANEL, allow_pickle=False) as panel:
        if digest(root / FILE) != panel["source"].item():
            raise ValueError("原均线全池已变化")
        t, c, member = (
            panel["t"],
            panel["c"],
            panel["flags"][:, SOURCES.index("leader")],
        )
    with np.load(root / FILE, allow_pickle=False) as full:
        ok = ~dead_cross(full["x"])
        ts, cs = full["t"][ok], full["c"][ok]
    with np.load(root / PREDICTIONS, allow_pickle=False) as b:
        growth, win = b["growth"], b["win"]
    ranked = {}
    groups = {"leader": leader, "fresh": {}, "lag": {}, "rest": {}}
    for offset, day in enumerate(retreat):
        i = tape.days[day]
        left, right = np.searchsorted(t, [i, i + 1])
        idx = left + np.flatnonzero(member[left:right])
        if idx.size:
            cols = c[idx]
            rank = ranks(win[idx]) + ranks(growth[idx])
            order = np.lexsort((raw["codes"][cols], -raw["amount"][i, cols], rank))
            ranked[i] = cols[order].tolist()
            if raw["codes"][ranked[i][0]] != leader.get(day):
                raise ValueError("行业原排名不一致")
        lo, hi = np.searchsorted(ts, [i, i + 1])
        # 第一个预测日没有前日的模型名单，不能推定全部新入榜。
        if offset == 0:
            continue
        for k, j in classify(i, ranked, set(cs[lo:hi].tolist()), raw).items():
            groups[k][day] = str(raw["codes"][j])
    for k in ("lag", "rest"):
        groups[k + "_fill"] = {
            **{d: base[d] for d in retreat if d in base},
            **groups[k],
        }
    return groups


def blocked(tape: Tape, calendar: list[str], signals: dict) -> dict:
    """复用账户买入函数。未成交按跨季、行情限制、开盘价和限价逐项归因。"""
    causes = Counter()
    picks = orders(tape, signals)
    for day, entry in pairwise(calendar):
        if day not in picks:
            continue
        if quarter(day) != quarter(entry):
            causes["quarter"] += 1
            continue
        order = picks[day][0]
        bar = tape[entry, order["code"]]
        if buy_order(order, bar, entry, 1, round(CASH * 100), False):
            continue
        if not bar or not bar[3] or bar[4] or min(bar[0], bar[2], bar[5]) <= 0:
            causes["unavailable"] += 1
            continue
        price, prev = round(bar[0] * 100), round(bar[2] * 100)
        if prev != round(order["price"] * 100):
            causes["reference"] += 1
        elif price <= (prev * 9 + 5) // 10 or price >= (prev * 11 + 5) // 10:
            causes["limit"] += 1
        elif not 100 <= price <= 1000:
            causes["band"] += 1
        elif price > prev * 101 // 100 - 1:
            causes["gap"] += 1
        else:
            raise ValueError("未成交无法归因")
    return dict(causes)


def study(root: Path) -> dict:
    """追加时机与限价核验，保持首轮文件原样。"""
    _, tape = frozen(root)
    selected, retreat, original = selections(root, tape)
    base = json.loads((root / RESULT).read_bytes())["plans"][BASE]
    groups = plans(root, tape, retreat, selected["leader"], base)
    result = assess(root, tape, groups, retreat, original)
    first = json.loads((root / REPORT).read_bytes())
    details = {}
    for name, signals in {**selected, **groups}.items():
        counts = blocked(tape, list(retreat), signals)
        parent = first if name in selected else result
        if sum(counts.values()) != parent["windows"]["full"][name]["single"]["blocked"]:
            raise ValueError("未成交归因未对平")
        details[name] = counts
    for k, g in result["windows"].items():
        if g["leader"] != first["windows"][k]["leader"]:
            raise ValueError("行业对照未复现")
    for name in groups:
        if name != "leader":
            result["checks"][name]["leader"] = verdict(
                result["windows"],
                result["years"],
                name,
                "leader",
                allow_equal_median=True,
            )
    result["blocked"] = details
    return result


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / OUTPUT,
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode(),
    )
    print(result["passed"], result["promote"])
