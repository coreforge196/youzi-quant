"""在同一批信号日期验证替换首名的独立交易与单仓表现。"""

import json
from pathlib import Path

import numpy as np
from anticipate import Tape
from desk_replay import replay_desk
from golden_study import frozen, orders
from holding_rotation import account, replay_scenarios
from ma520_challenger import FULL, GROUPS, META, PANEL
from ma520_daily_hold_study import REPORT as PRIOR
from ma520_daily_hold_study import load_scores, reviewer
from ma520_hold_study import annual
from ma520_profit_lock_study import BASE, CONTROLS, verdict
from ma520_regime import ranks, strong_days
from ma520_review_study import PERIODS, RESULT, START
from ma520_train import DATA, digest, save

REPORT = "ma520-challenger-study-v2.json"
PRIMARY = ("first", *GROUPS, "win", "gain", "confirm")
MODES = (*PRIMARY, "unanimous", "strong", "other")


def confirmation(x: np.ndarray) -> np.ndarray:
    """只用当日特征确认。缺少同行历史时不视作通过。"""
    return (
        (x[:, FULL.index("delta")] > 0)
        & (x[:, FULL.index("kd_gap")] > 0)
        & (x[:, FULL.index("amount_ratio")] > 1)
        & (x[:, FULL.index("lead5")] >= 0.6)
    )


def select(
    win: np.ndarray, gain: np.ndarray, mode: str, allowed: np.ndarray
) -> int | None:
    """仅在合格者内部排名。两项相加同分时保留前十原顺序。"""
    if (
        win.shape != gain.shape
        or allowed.shape != win.shape
        or not np.isfinite([win, gain]).all()
    ):
        raise ValueError("同日评分缺失或错位")
    if mode in ("win", "gain"):
        scores = win if mode == "win" else gain
        return int(scores.argmax()) if np.any(scores > 0) else None
    if mode not in (*GROUPS, "confirm"):
        raise ValueError("未知替换规则")
    mask = (win > 0) & (gain > 0)
    if mode == "confirm":
        mask &= allowed
    idx = np.flatnonzero(mask)
    if not len(idx):
        return None
    return int(idx[np.argmin(ranks(win[idx]) + ranks(gain[idx]))])


def restrict(
    original: str, alternative: str, positive: bool, strong: bool
) -> dict[str, str]:
    """所有限制都针对同一只已选股票，失败时直接保留原股。"""
    return {
        "unanimous": alternative if positive else original,
        "strong": alternative if strong else original,
        "other": original if strong else alternative,
    }


def plans(root: Path, tape: Tape, original: dict) -> dict:
    """生成首名时不加载退出日、未来收益及成交状态。"""
    meta = json.loads((root / META).read_bytes())
    for path, checksum in {**meta["sources"], PANEL: meta["panel"]}.items():
        if digest(root / path) != checksum:
            raise ValueError("冻结样本已变化")
    for name, model in meta["models"].items():
        if digest(root / f"ma520-challenger-{name}-2026Q4.txt") != model["model"]:
            raise ValueError("模型校验不符")
    with np.load(root / PANEL, allow_pickle=False) as p:
        for key in ("days", "codes"):
            np.testing.assert_array_equal(p[key], tape.raw[key])
        t, c, ix, x = (p[k] for k in ("t", "c", "ix", "x"))
        scores = {key: p[key] for key in meta["models"]}
    market = strong_days(tape.raw)
    paired = t[ix]
    days = {d: s for d, s in original["official"].items() if d >= START}
    result = {k: {} for k in MODES}
    for day, stock in days.items():
        i = tape.days[day]
        lo, hi = np.searchsorted(paired, [i, i + 1])
        if lo == hi:
            raise ValueError("原首名当日缺候选")
        candidates = ix[lo:hi]
        codes = tape.raw["codes"][c[candidates]]
        allowed = confirmation(x[candidates])
        result["first"][day] = original["direction_skip"][day]
        for name in PRIMARY[1:]:
            group = name if name in GROUPS else "full"
            j = select(
                scores[group + "_win"][lo:hi],
                scores[group + "_gain"][lo:hi],
                name,
                allowed,
            )
            result[name][day] = stock if j is None else str(codes[j])
            if name == "confirm":
                positive = j is not None and all(
                    scores[k][lo + j] > 0
                    for k in ("price_win", "price_gain", "tech_win", "tech_gain")
                )
                for mode, selected in restrict(
                    stock, result[name][day], positive, market[i]
                ).items():
                    result[mode][day] = selected
    result["official"] = days
    return result


def events(root: Path, signals: dict, available: dict[str, bool]) -> dict:
    """选股完成后才加载结局。共同成交只统计换股且两笔均已平仓的日期。"""
    with np.load(root / PANEL, allow_pickle=False) as p:
        days, codes, t, c, y, known = (
            p[k] for k in ("days", "codes", "t", "c", "y", "known")
        )
    lookup = {
        (days[i], codes[j]): v
        for i, j, v in zip(t, c, np.where(known == t + 1, np.nan, y), strict=True)
    }
    incomplete = set(days[t[known >= len(days)]])
    dates = sorted(set(signals["official"]) - incomplete)

    def returns(plan: dict) -> np.ndarray:
        return np.array([lookup[d, plan[d]] for d in dates])

    baseline = signals["official"]
    orig = returns(baseline)
    result = {}
    for name, plan in signals.items():
        if plan.keys() != baseline.keys():
            raise ValueError("日期覆盖不一致")
        candidate = returns(plan)
        changed = np.array([plan[d] != baseline[d] for d in dates])
        filled = np.isfinite(candidate)
        paired = changed & filled & np.isfinite(orig)
        result[name] = {
            "switches": sum(plan[d] != baseline[d] for d in plan),
            "closed": int(filled.sum()),
            "win": float(100 * np.mean(candidate[filled] > 0)),
            "paired": int(paired.sum()),
            "rescued": int(np.sum(paired & (orig <= 0) & (candidate > 0))),
            "lost": int(np.sum(paired & (orig > 0) & (candidate <= 0))),
            "gained_fill": int(np.sum(filled & ~np.isfinite(orig))),
            "lost_fill": int(np.sum(~filled & np.isfinite(orig))),
        }
    confirmed = returns(signals["confirm"])
    conditional = {}
    for label, strong in (("strong", True), ("other", False)):
        opportunity = np.array(
            [
                d in available
                and available[d] == strong
                and signals["confirm"][d] != baseline[d]
                for d in dates
            ]
        )
        shared = opportunity & np.isfinite(confirmed) & np.isfinite(orig)
        conditional[label] = {
            "available": int(opportunity.sum()),
            "paired": int(shared.sum()),
            "rescued": int(np.sum(shared & (orig <= 0) & (confirmed > 0))),
            "lost": int(np.sum(shared & (orig > 0) & (confirmed <= 0))),
        }
    return {
        "days": len(baseline),
        "settled": len(dates),
        "rows": result,
        "conditional": conditional,
    }


def study(root: Path) -> dict:
    """重放十种首名替换，两组对照均与原报告逐段及逐年对账。"""
    _, tape = frozen(root)
    original = json.loads((root / RESULT).read_bytes())["plans"]
    prior = json.loads((root / PRIOR).read_bytes())
    signals = plans(root, tape, original)
    picks = {k: orders(tape, v) for k, v in signals.items()}
    fn = reviewer(load_scores(root, tape), "shorten")
    methods = {
        "official": ("official", None),
        BASE: ("official", fn),
        **{k: (k, fn) for k in MODES},
    }
    calendar = tape.raw["days"].tolist()
    windows = {}
    for period, start, stop in PERIODS:
        days = [d for d in calendar if start <= d < stop]
        group = {}
        for name, (key, rule) in methods.items():
            row = account(tape, days, picks[key], set(), False, on_close=rule)
            row["flat"] = row["actions"]["flat"] + row["actions"]["sell"]
            if name in CONTROLS and row != prior["windows"][period][name]:
                raise ValueError("分段基准未复现")
            run = replay_desk(days, picks[key], tape, on_close=rule)
            row["final"] = run["ledger"][-1]["nav"]
            row["wins"] = sum(t["profit"] > 0 for t in run["trades"])
            row["floating"] = run["floating"]
            group[name] = row
        windows[period] = group
    years = annual(tape, calendar, picks, prior["years"], methods)
    for key, rows in [*years["windows"].items(), ("recent", years["recent"])]:
        reference = (
            prior["years"]["recent"]
            if key == "recent"
            else prior["years"]["windows"][key]
        )
        if any(rows[k] != reference[k] for k in CONTROLS):
            raise ValueError("年度对照不符")
    recent = years["recent"]
    ref = recent["official"]
    days = [d for d in calendar if ref["start"] <= d <= ref["end"]]
    sensitivity = {}
    for name, (key, rule) in methods.items():
        run, stress, trimmed = replay_scenarios(
            tape, days, picks[key], set(), False, on_close=rule
        )
        if run["ledger"][-1]["nav"] != recent[name]["final"]:
            raise ValueError("最近一年压力测试原值不符")
        sensitivity[name] = {
            "stress": stress["ledger"][-1]["nav"],
            "trimmed": trimmed["ledger"][-1]["nav"],
            "floating": run["floating"],
        }
    market = strong_days(tape.raw)
    baseline = replay_desk(
        [d for d in calendar if d >= START],
        picks["official"],
        tape,
        on_close=fn,
        record_actions=True,
    )
    available = {
        r["day"]: bool(market[tape.days[r["day"]]])
        for r in baseline["ledger"]
        if not r["holding"]
    }
    checks = {n: {k: verdict(windows, years, n, k) for k in CONTROLS} for n in MODES}
    passed = [n for n in MODES if all(r["passed"] for r in checks[n].values())]
    return {
        "windows": windows,
        "years": years,
        "checks": checks,
        "passed": passed,
        "events": events(root, signals, available),
        "sensitivity": sensitivity,
        "signals": signals,
        "training": digest(root / META),
        "reference": digest(root / PRIOR),
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / REPORT,
        json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False).encode(),
    )
    print(result["passed"])
