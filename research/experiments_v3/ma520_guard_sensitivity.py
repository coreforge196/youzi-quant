"""复核单仓年度期末对首日、成本、少数盈利交易的依赖。"""

import json
from pathlib import Path
from statistics import median

import numpy as np
from anticipate import Tape
from desk_replay import EntrySwitch, replay_desk
from golden_study import CASH, frozen
from ma520_guard_study import REPORT, protect, recommendations
from ma520_guard_train import PANEL, START
from ma520_train import DATA, digest, save

OUTPUT = "ma520-guard-sensitivity-v3.json"
NAMES = ("lag_fill_joint", "lag_fill", "joint", "official", "blend")
MODES = ("base", "delay", "stress", "trimmed")


def scenarios(
    tape: Tape, days: list[str], plan: dict, switch: EntrySwitch | None
) -> dict:
    """顺延首日会少一个可用信号。其他压力测试不改日历。"""

    def run(calendar: list[str], orders: dict, stress: bool = False) -> dict:
        return replay_desk(calendar, orders, tape, stress, entry_switch=switch)

    original = run(days, plan)
    winners = sorted(
        (t for t in original["trades"] if t["profit"] > 0), key=lambda t: -t["profit"]
    )
    omit = {t["signal"] for t in winners[:3]}
    trimmed = {d: plan[d] for d in days if d in plan and d not in omit}
    runs = {
        "base": original,
        "delay": run(days[1:], plan),
        "stress": run(days, plan, True),
        "trimmed": run(days, trimmed),
    }
    return {k: v["ledger"][-1]["nav"] for k, v in runs.items()}


def events(root: Path, plans: dict) -> dict:
    """首名冻结后才对照标签。未成交记为缺失收益，不算风险识别成功。"""
    with np.load(root / PANEL, allow_pickle=False) as data:
        days, codes, t, c, known, net = (
            data[k] for k in ("days", "codes", "t", "c", "known", "net")
        )
    shared = set.intersection(*(set(p) for p in plans.values()))
    incomplete = set(days[t[known >= len(days)]])
    sample = sorted(d for d in shared - incomplete if d >= START)
    lookup = {(days[i], codes[j]): v for i, j, v in zip(t, c, net, strict=True)}
    result = {}
    for name, plan in plans.items():
        returns = np.array([lookup[d, plan[d][0]["code"]] for d in sample])
        closed = returns[np.isfinite(returns)]
        result[name] = {
            "unfilled": len(sample) - len(closed),
            "closed": len(closed),
            "win": float(100 * np.mean(closed > 0)),
            "loss": float(100 * np.mean(closed <= -3)),
        }
    return {
        "start": sample[0],
        "end": sample[-1],
        "days": len(sample),
        "results": result,
    }


def study(root: Path) -> dict:
    """所有方案都按相同月份重放，不排除原策略亏损窗口。"""
    _, tape = frozen(root)
    plans = recommendations(root, tape)
    calendar = tape.raw["days"].tolist()
    reference = json.loads((root / REPORT).read_bytes())["years"]["windows"]
    rows = {}
    for start, group in reference.items():
        days = calendar[
            tape.days[group["joint"]["start"]] : tape.days[group["joint"]["end"]] + 1
        ]
        rows[start] = {}
        for name in NAMES:
            guarded = name == "lag_fill_joint"
            plan = plans["lag_fill" if guarded else name]
            switch = protect(plans["joint"]) if guarded else None
            row = scenarios(tape, days, plan, switch)
            if row["base"] != group[name]["final"]:
                raise ValueError("原窗口期末不一致")
            rows[start][name] = row
    summary = {}
    for name in NAMES:
        results = [g[name] for g in rows.values()]
        summary[name] = {}
        for key in MODES:
            values = [r[key] for r in results]
            summary[name][key] = {
                "median": median(values),
                "min": min(values),
                "positive": sum(v > CASH for v in values),
            }
        summary[name]["flips"] = sum(
            (r["base"] > CASH) != (r["delay"] > CASH) for r in results
        )
    return {
        "source": digest(root / REPORT),
        "summary": summary,
        "windows": rows,
        "events": events(root, plans),
    }


if __name__ == "__main__":
    save(DATA / OUTPUT, json.dumps(study(DATA), indent=2, allow_nan=False).encode())
