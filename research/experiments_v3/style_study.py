"""实验 37。对齐候选与打分，比较状态对首名、持有期和真实单仓路径的影响。"""
from collections import defaultdict
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from entry_exit import save, summarize_run
from exit_check import acceleration
from leader_study import RISK_FILE, RISK_HASH, decisions, explain_scores
from leader_train import OUTPUT
from loss_audit import verify_trade
from personal_audit import frozen, reconcile
from personal_exit import SHORT_HASH, pairs
from regime_audit import explain, monthly
from regime_study import PERIODS
from short_flow import PARENT_LEDGER
from speed_train import COLUMNS, DATA, END, FILE
from style_train import FILE37, HORIZONS, TYPED, TYPES, VARIANTS, sample
from winner_exit import simulate
from youzi_quant.services.short_portfolio import CASH

RANKS = ("flow", "plain", "long", "typed")
GROUPS = RANKS + ("same5", "same3")
PENALTY = .2


def preference(scores: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """以同一单位扣减短持门槛。恰好打平时保留原规则。"""
    if scores.ndim != 3 or scores.shape[1:] != (2, 2):
        raise ValueError("需要两组模型的长短期预测")
    short, regular = scores[:, :, 0], scores[:, :, 1]
    quick = short > regular + PENALTY
    return np.where(quick, short - PENALTY, regular), np.where(quick, 3, 5)


def schedules(root: Path, prior: dict, raw: dict, rows: np.ndarray, ids: np.ndarray,
              matrix: np.ndarray, style: np.ndarray, scores: np.ndarray) -> tuple[dict, dict, dict, dict]:
    """仅访问当时的评分，不传入结局。统一持有期对照直接复用主组首名。"""
    if hashlib.sha256((root / RISK_FILE).read_bytes()).hexdigest() != RISK_HASH:
        raise ValueError("风险模型摘要不符")
    with np.load(root / FILE, allow_pickle=False) as speed, np.load(root / RISK_FILE, allow_pickle=False) as risk:
        original, loss = speed["scores"][rows], risk["scores"][rows]
    with np.load(root / OUTPUT, allow_pickle=False) as old:
        flow = old["scores"][:, old["names"].tolist().index("flow")]
    rank, holds = preference(scores)
    forecasts = np.column_stack((flow, rank[:, 0], scores[:, 1, 1], rank[:, 1]))
    plans, lookup, sizes = decisions(raw, ids, matrix[:, COLUMNS.index("amount")], original, loss,
                                    forecasts, prior["plans"], RANKS)
    if plans["flow"] != prior["plans"]["flow"]:
        raise ValueError("原量价首名未复现")
    orders = {k: plans[k] for k in RANKS}
    choices = {k: {} for k in GROUPS}
    for name in RANKS:
        for day, (order,) in orders[name].items():
            i = lookup[day, order["code"]]
            column = {"plain": 0, "typed": 1}.get(name)
            choices[name][day] = 5 if column is None else int(holds[i, column])
            order.update(style=TYPES[style[i]], predictions=scores[i].tolist())
    for name, hold in (("same5", 5), ("same3", 3)):
        orders[name] = orders["typed"]
        choices[name] = dict.fromkeys(sizes, hold)
    return orders, choices, sizes, lookup


def transition(stocks: np.ndarray, style: np.ndarray, holds: np.ndarray) -> dict:
    """按代码统计有多少只出现不同状态和不同期限。"""
    grouped = defaultdict(list)
    for code, category, hold in zip(stocks.tolist(), style.tolist(), holds.tolist(), strict=True):
        grouped[code].append((category, hold))
    repeats = [seq for seq in grouped.values() if len(seq) > 1]
    changed = [seq for seq in repeats if len({s for s, _ in seq}) > 1]
    return dict(stocks=len(grouped), repeated=len(repeats), switch=len(changed),
                both=sum(len({h for _, h in seq}) > 1 for seq in changed))


def independent(days: list[str], tape: Tape, picks: dict, choices: dict, sizes: dict) -> dict:
    """按共同成熟日配对。不可买记零，退出不明时所有对照同时剔除。"""
    eligible = [d for d in days if sizes.get(d, 0) >= 2]
    paths = {k: pairs(days, {d: picks[k][d] for d in eligible}, tape) for k in RANKS}
    ready = [d for d in eligible if all(d in paths[k] for k in RANKS)]
    if not ready:
        raise ValueError("没有共同可比日")
    values = {}
    for k in GROUPS:
        result = paths[k if k in RANKS else "typed"]
        values[k] = np.array([result[d][choices[k][d]] for d in ready])
    delta = values["typed"] - values["plain"]
    distribution = {}
    for name in TYPES:
        mask = np.array([picks["typed"][d][0]["style"] == name for d in ready])
        means = {k: float(v[mask].mean()) if mask.any() else None for k, v in values.items()}
        distribution[name] = dict(n=int(mask.sum()), means=means)
    return dict(eligible=len(eligible), n=len(ready), means={k: float(v.mean()) for k, v in values.items()},
                changed=sum(picks["typed"][d][0]["code"] != picks["plain"][d][0]["code"] for d in ready),
                wins=int((delta > 0).sum()), losses=int((delta < 0).sum()), groups=distribution)


def account(days: list[str], tape: Tape, orders: dict, holds: dict, reference: list | None) -> tuple[dict, list]:
    """复现原量价账户，并独立核对每一条单仓路径。"""
    picks = {d: orders[d] for d in days if d in orders}
    horizon = {d: holds[d] for d in picks}
    runs = []
    for high in (False, True):
        run, entries = simulate(days, picks, tape, high, "base", horizons=horizon)
        if reference is not None and reference[int(high)] != run:
            raise ValueError("原量价账户未复现")
        reconcile(days, picks, horizon, tape, high, run)
        if not high:
            bought = [e["signal"] for e in entries]
        runs.append(run)
    normal, stress = runs
    row = summarize_run(normal)
    counts = explain(days, picks, normal, tape)
    if len(bought) != counts["bought"]:
        raise ValueError("入场数与成交不符")
    cash = CASH
    for trade in normal["trades"]:
        cash = verify_trade(tape, picks, trade, cash)
    if abs(cash + normal["floating"] - row["balance"]) > .01:
        raise ValueError("实际成交核算未对平")
    best = sorted((t for t in normal["trades"] if t["profit"] > 0), key=lambda t: -t["profit"])
    removed = [t["signal"] for t in best[:3]]
    rest = {d: p for d, p in picks.items() if d not in removed}
    trimmed, _ = simulate(days, rest, tape, False, "base", horizons={d: horizon[d] for d in rest})
    month = monthly(normal["ledger"])
    month.pop("returns")
    row.update(stress=summarize_run(stress)["total"], accelerated=acceleration(tape, normal["trades"])["won"],
               month=month, quick=sum(horizon[d] == 3 for d in bought), orders=counts,
               removed=removed, trimmed=summarize_run(trimmed)["total"])
    return row, runs


def failures(rows: dict, means: dict, recent: bool) -> list[str]:
    """只有分类择期是主组，所有条件逐项披露。"""
    main, ref = rows["typed"], rows["flow"]
    others = [v for k, v in rows.items() if k != "typed"]
    tests = {
        "笔数": main["closed"] >= 40,
        "标准净收益": main["total"] > max(0., *(r["total"] for r in others)),
        "高费净收益": main["stress"] > max(0., *(r["stress"] for r in others)),
        "最大回撤": main["drawdown"] >= -30,
        "胜率": main["win"] >= ref["win"],
        "加速盈利占比": main["accelerated"] * ref["closed"] >= ref["accelerated"] * main["closed"],
        "剔除三笔": main["trimmed"] > 0,
        "独立收益对无分类": means["typed"] > means["plain"],
        "独立收益对同股原规则": means["typed"] > means["same5"],
    }
    if recent:
        tests["2026 年"] = main["years"]["2026"] > 0
    return [k for k, ok in tests.items() if not ok]


def study(root: Path) -> dict:
    """重读冻结模型与账本，检查各期得分、贡献分解及交易路径。"""
    prior = frozen(root, PARENT_LEDGER)
    raw, rows, ids, matrix, style, _ = sample(root)
    path = root / FILE37
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with np.load(path, allow_pickle=False) as src:
        if str(src["parent"]) != PARENT_LEDGER or str(src["short"]) != SHORT_HASH:
            raise ValueError("双目标模型来源不匹配")
        for key, expected in (("rows", rows), ("style", style), ("types", TYPES),
                              ("columns", TYPED), ("holds", HORIZONS)):
            np.testing.assert_array_equal(src[key], expected)
        scores, folds, models = src["scores"], json.loads(str(src["folds"])), src["models"]
    orders, choices, sizes, lookup = schedules(root, prior, raw, rows, ids, matrix, style, scores)
    times, stocks = raw["t"][ids], raw["c"][ids]
    dates = raw["days"][times]
    contributions = {}
    for h, hold in enumerate(HORIZONS):
        contributions[hold] = explain_scores(matrix, dates, scores[:, :, h], models[h], folds, orders, lookup,
                                             variants=VARIANTS, primary="typed")
    refs = {(r["start"][:4], r["stress"]): runs[0]
            for r, runs in zip(prior["results"], prior["records"], strict=True) if r["key"] == "flow"}
    tape = Tape(raw)
    results, records = [], []
    _, holds = preference(scores)
    for start, stop in PERIODS:
        days = [str(day) for day in raw["days"] if start <= day < stop]
        report, detail = {}, {}
        for name in GROUPS:
            reference = [refs[start, high] for high in (False, True)] if name == "flow" else None
            report[name], detail[name] = account(days, tape, orders[name], choices[name], reference)
        matched = independent(days, tape, orders, choices, sizes)
        selection = (dates >= start) & (dates < stop)
        changes = transition(stocks[selection], style[selection], holds[selection, 1])
        stats = dict(count=int(selection.sum()), classes=np.bincount(style[selection], minlength=len(TYPES)).tolist(),
                     signals=sum(d in sizes for d in days), **changes)
        results.append(dict(start=start, rows=report, stats=stats, paired=matched,
                            failed=failures(report, matched["means"], start == "2024")))
        records.append(detail)
    return dict(revision="style-37", source=PARENT_LEDGER, end=END, model=digest, results=results,
                qualified=all(not r["failed"] for r in results), plans=dict(orders=orders, choices=choices),
                flags=contributions, records=records)


if __name__ == "__main__":
    save(study(DATA), DATA)
