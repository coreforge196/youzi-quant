"""同日相对学习、市场强弱与同分处理的单仓检验。"""

import json
from pathlib import Path

import numpy as np
from anticipate import Tape
from daily_strength_rotation import compare
from desk_replay import replay_desk, summarize
from golden_study import WINDOWS, account, frozen, orders
from ma520_relative import RELATIVE, TARGETS
from ma520_study import RESULT, independent, ordered_indices, staggered
from ma520_train import DATA, FIELDS, FILE, META, digest, save

OUTPUT = "ma520-regime-v3.json"
CONTROLS = ("official", "joint", "direction")
VARIANTS = (
    "ties",
    "switch",
    "relative",
    "pair",
    "regime",
    "no_dead",
    "fallback",
    "joint_skip",
    "direction_skip",
    "switch_skip",
)


def strong_days(raw: dict) -> np.ndarray:
    """有效主板股过半上涨，并且成交额达到此前五天均量。"""
    close, prev, amount = (raw[k] for k in ("close", "prev", "amount"))
    valid = (raw["status"] == 1) & (amount > 0) & (prev > 0) & (close > 0)
    broad = 2 * ((close > prev) & valid).sum(axis=1) > valid.sum(axis=1)
    total = np.where(valid, amount, 0.0).sum(axis=1, dtype=np.float64)
    strong = np.zeros(len(total), dtype=bool)
    if len(total) > 5:
        windows = np.lib.stride_tricks.sliding_window_view(total, 6)
        strong[5:] = (
            broad[5:]
            & (total[5:] >= windows[:, :5].mean(axis=1))
            & (windows[:, :5].min(axis=1) > 0)
        )
    return strong


def ranks(scores: np.ndarray) -> np.ndarray:
    """同分时返回并列位置的平均值，最高分从一开始。"""
    if not np.isfinite(scores).all() or scores.ndim != 1 or not len(scores):
        raise ValueError("缺失有效预测")
    _, ids, counts = np.unique(-scores, return_inverse=True, return_counts=True)
    return (np.cumsum(counts) - (counts - 1) / 2)[ids]


def first(
    codes: np.ndarray,
    amount: np.ndarray,
    direction: np.ndarray,
    growth: np.ndarray,
    *,
    pair: bool,
) -> str:
    """名次合并完毕后才用成交额和代码破同分。"""
    rank = ranks(direction)
    if pair:
        rank += ranks(growth)
    return str(codes[np.lexsort((codes, -amount, rank))[0]])


def dead_cross(x: np.ndarray) -> np.ndarray:
    """柱与柱变化除以同一天收盘价。若舍入可能改变交叉方向则停止。"""
    hist = x[:, FIELDS.index("macd")]
    delta = x[:, FIELDS.index("delta")]
    if np.any((hist < 0) & (hist == delta)):
        raise ValueError("前一日柱接近零，需用原始精度复核")
    return (hist < 0) & (hist > delta)


def skip_cross(indices: np.ndarray, dead: np.ndarray) -> int | None:
    """在既定名次内跳过当天死叉，不重算候选名次。"""
    return next((int(j) for j in indices if not dead[j]), None)


def signals(root: Path, tape: Tape, official: dict, prior: dict) -> tuple[dict, dict]:
    """用冻结季度分数逐日重建旧首名，择股过程不读取任何未来结局。"""
    if prior["manifest"] != digest(root / META):
        raise ValueError("原双排训练清单不匹配")
    predictions = {}
    fingerprint = digest(root / FILE)
    for path, models in ((META, ("direction", "growth")), (RELATIVE, TARGETS)):
        meta = json.loads((root / path).read_bytes())
        if meta["data"] != fingerprint:
            raise ValueError("原始输入版本不一致")
        for name in models:
            score = root / f"ma520-{name}-v1.npy"
            spec = meta["models"][name]
            if (
                digest(score) != spec["prediction"]
                or digest(root / f"ma520-{name}-2026Q4.txt") != spec["model"]
            ):
                raise ValueError("季度预测或末季模型版本不一致")
            predictions[name] = np.load(score, allow_pickle=False)
    with np.load(root / FILE, allow_pickle=False) as b:
        for k in ("days", "codes"):
            np.testing.assert_array_equal(b[k], tape.raw[k])
        np.testing.assert_array_equal(b["fields"], FIELDS)
        t, c = b["t"], b["c"]
        dead = dead_cross(b["x"])
    plans = {name: {} for name in (*CONTROLS, *VARIANTS)}
    plans["official"] = official
    regime = {}
    strength = strong_days(tape.raw)
    for i, day in enumerate(tape.raw["days"].tolist()):
        if day < "2019":
            continue
        strong = bool(strength[i])
        regime[day] = strong
        lo, hi = np.searchsorted(t, [i, i + 1])
        if day in official:
            plans["fallback"][day] = official[day]
        if lo == hi:
            continue
        j = c[lo:hi]
        codes = tape.raw["codes"][j]
        amount = tape.raw["amount"][i, j]
        d, g, a, beta = (
            predictions[k][lo:hi] for k in ("direction", "growth", *TARGETS)
        )
        ordering = ordered_indices(codes, amount, {"direction": d, "growth": g})
        old = {k: str(codes[idx[0]]) for k, idx in ordering.items()}
        ordering["switch"] = ordering["joint" if strong else "direction"]
        for method in ("joint", "direction", "switch"):
            picked = skip_cross(ordering[method], dead[lo:hi])
            if picked is not None:
                plans[method + "_skip"][day] = str(codes[picked])
        for name in ("joint", "direction"):
            plans[name][day] = old[name]
        plans["ties"][day] = first(codes, amount, d, g, pair=True)
        plans["switch"][day] = old["joint" if strong else "direction"]
        plans["relative"][day] = first(codes, amount, a, beta, pair=False)
        plans["pair"][day] = first(codes, amount, a, beta, pair=True)
        chosen = plans["pair" if strong else "relative"][day]
        plans["regime"][day] = chosen
        plans["fallback"].setdefault(day, chosen)
        keep = ~dead[lo:hi]
        if keep.any():
            plans["no_dead"][day] = first(
                codes[keep], amount[keep], a[keep], beta[keep], pair=strong
            )
    for name in ("joint", "direction"):
        if plans[name] != prior["daily"][name]:
            raise ValueError("原始首名无法复现")
    return plans, regime


def evaluate(tape: Tape, days: list[str], picks: dict, regime: dict) -> dict:
    """使用完整持仓日历，强弱归因仅按信号日分组。"""
    plan = orders(tape, {d: picks[d] for d in days if d in picks})
    row = account(tape, days, plan, set(), False)
    row["flat"] = row["actions"]["sell"] + row["actions"]["flat"]
    row["single"] = independent(tape, days, plan, None)
    row["signals"] = len(plan)
    for flag, k in ((True, "strong"), (False, "normal")):
        subset = {d: p for d, p in plan.items() if regime[d] == flag}
        row[k] = independent(tape, days, subset, None)
    if any(
        row["strong"][k] + row["normal"][k] != row["single"][k]
        for k in ("closed", "blocked", "missing", "pending")
    ):
        raise ValueError("分组统计不一致")
    return row


def attribution(trades: list[dict]) -> dict:
    """按每笔实投净收益率拆解，平手不计入盈利和亏损任一组。"""
    net = sorted((t["net"] for t in trades), reverse=True)
    wins = [r for r in net if r > 0]
    losses = [r for r in net if r < 0]
    gain = float(np.mean(wins)) if wins else None
    loss = float(np.mean(losses)) if losses else None
    return {
        "positive": len(wins),
        "negative": len(losses),
        "gain": gain,
        "loss": loss,
        "ratio": gain / -loss if gain and loss else None,
        "best": net[:3],
    }


def check(row: dict, base: dict) -> list[str]:
    """空仓不增，独立胜率不降，其他条件沿用正式标准。"""
    failed = compare(row, base)
    if row["flat"] == base["flat"]:
        failed.remove("空仓未减少")
    if (
        row["single"]["missing"]
        or row["single"]["win"] is None
        or row["single"]["win"] < base["single"]["win"]
    ):
        failed.append("独立胜率或覆盖不足")
    if row["summary"]["closed"] < 30:
        failed.append("平仓不足")
    return failed


def start_audit(tape: Tape, plans: dict, days: list[str]) -> dict:
    """从头二十个日期分别空仓进入，不携带前夜首名和已有持仓。"""
    results = {}
    for offset in range(20):
        calendar = days[offset:]
        group = {}
        for name in ("official", "joint", "direction", "direction_skip"):
            selected = plans[name]
            plan = orders(
                tape, {day: selected[day] for day in calendar if day in selected}
            )
            group[name] = summarize(replay_desk(calendar, plan, tape))
        results[calendar[0]] = group
    return results


def study(root: Path) -> dict:
    """对照三段与滚动窗口，保留全部通过和未通过记录。"""
    ref, tape = frozen(root)
    prior = json.loads((root / RESULT).read_bytes())
    plans, regime = signals(root, tape, ref["daily"]["official"], prior)
    windows = {}
    for key, start, end in WINDOWS:
        days = [d for d in regime if start <= d < end]
        group = {}
        for name, plan in plans.items():
            row = evaluate(tape, days, plan, regime)
            if key == "recent":
                run = replay_desk(
                    days, orders(tape, {d: plan[d] for d in days if d in plan}), tape
                )
                if len(run["trades"]) != row["summary"]["closed"]:
                    raise ValueError("平仓数量无法对账")
                row["attribution"] = attribution(run["trades"])
            if name in CONTROLS:
                expected = prior["windows"][key][name]
                for field in ("single", "summary", "flat", "signals"):
                    if row[field] != expected[field]:
                        raise ValueError("原账户或独立首名复核失败")
            else:
                row["failed"] = check(row, group["joint"])
                row["official_failed"] = compare(row, group["official"])
            group[name] = row
        windows[key] = group
    starts = start_audit(tape, plans, [day for day in regime if day >= "2024"])
    for name, stats in next(iter(starts.values())).items():
        expected = windows["recent"][name]["summary"]
        if any(expected[k] != v for k, v in stats.items()):
            raise ValueError("近期首日启动对照不符")
    annual = staggered(tape, plans, names=tuple(plans))
    if len(annual) != 28:
        raise ValueError("年度窗口数异常")
    wins = {}
    for name in plans:
        wins[name] = {
            base: sum(
                g[name]["win"] > g[base]["win"] and g[name]["total"] > g[base]["total"]
                for g in annual.values()
            )
            for base in ("joint", "official")
        }
    passed = [
        n
        for n in VARIANTS
        if wins[n]["joint"] > 14 and all(not g[n]["failed"] for g in windows.values())
    ]
    promote = [
        n
        for n in passed
        if wins[n]["official"] > 14
        and all(not g[n]["official_failed"] for g in windows.values())
    ]
    return {
        "windows": windows,
        "annual": annual,
        "starts": starts,
        "wins": wins,
        "passed": passed,
        "promote": promote,
        "plans": plans,
        "strong": regime,
        "training": digest(root / RELATIVE),
        "reference": digest(root / RESULT),
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / OUTPUT,
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    print(result["passed"], result["promote"])
