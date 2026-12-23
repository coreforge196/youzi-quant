"""在相同的候选与卖法下核对五个排序版本，评估单年集中风险。"""

import hashlib
import json
from math import prod
from pathlib import Path
from statistics import median

from cycle_phase_study import RESULT
from cycle_phase_train import FILE
from desk_replay import replay_desk, summarize
from speed_train import DATA
from start_exit_study import orders
from start_exit_train import frozen, save

SOURCES = ("official", "start_rank", "mood", "leader", "joint")


def robustness(annual: list[float], segments: list[dict]) -> dict:
    """剔除单个自然年时只组合剩余年度的收益因子。"""
    if len(annual) != 8 or len(segments) != 2:
        raise ValueError("缺少年度或分段结果")
    worst = min(
        prod(1 + r / 100 for i, r in enumerate(annual) if i != skip)
        for skip in range(8)
    )
    positive = sum(r > 0 for r in annual)
    tests = all(
        s["closed"] >= 30 and min(s["total"], s["stress"], s["trimmed"]) > 0
        for s in segments
    )
    return {
        "positive": positive,
        "median": median(annual),
        "worst": min(annual),
        "omit": 100 * (worst - 1),
        "segments_pass": tests,
        "annual_pass": positive >= 5 and worst > 1,
        "floor": min(s["trimmed"] for s in segments),
        "drawdown": min(s["drawdown"] for s in segments),
    }


def choose(rows: dict) -> str:
    """只有双段同时胜过正式版并通过压力检查的排序才有替换资格。"""
    eligible = []
    base = rows["official"]["segments"]
    for name, row in rows.items():
        if not row["segments_pass"] or not row["annual_pass"]:
            continue
        if name == "official" or all(
            all(new[k] > old[k] for k in ("total", "win", "drawdown"))
            for new, old in zip(row["segments"], base, strict=True)
        ):
            eligible.append(name)
    return max(
        eligible,
        key=lambda name: (rows[name]["floor"], rows[name]["drawdown"]),
        default="official",
    )


def study(root: Path) -> dict:
    """同日入围校验，分年独立建账并复核两个原始区间。"""
    ref, tape = frozen(root)
    blob = (root / FILE).read_bytes()
    data = json.loads(blob)
    report = json.loads((root / RESULT).read_bytes())
    if (
        hashlib.sha256(blob).hexdigest() != report["input"]
        or data["daily"]["official"] != ref["daily"]["official"]
    ):
        raise ValueError("冻结的对照发生变化")
    rows = {}
    for name in SOURCES:
        picks = data["daily"][name]
        if set(picks) != set(data["admitted"]) or any(
            code not in data["admitted"][d] for d, code in picks.items()
        ):
            raise ValueError("初筛池不一致")

        def run(start: str, end: str, picks: dict = picks) -> dict:
            days = [d for d in tape.raw["days"].tolist() if start <= d <= end]
            plan = orders(tape, {d: picks[d] for d in days if d in picks})
            return summarize(replay_desk(days, plan, tape))

        segments = []
        for key, start, end in (
            ("early", "2019-01-01", "2023-12-31"),
            ("recent", "2024-01-01", "2026-12-17"),
        ):
            prior = report["windows"][key]["group"][name]["original"]["summary"]
            if any(prior[k] != v for k, v in run(start, end).items()):
                raise ValueError("原版退出未对平")
            segments.append(prior)
        annual = [
            run(f"{y}-01-01", min(f"{y}-12-31", "2026-12-17"))
            for y in range(2019, 2027)
        ]
        rows[name] = {
            "annual": annual,
            "segments": segments,
            **robustness([s["total"] for s in annual], segments),
        }
    return {"input": report["input"], "models": rows, "selected": choose(rows)}


if __name__ == "__main__":
    result = study(DATA)
    print(result["selected"])
    save(
        DATA / "selection-review-v1.json",
        json.dumps(result, allow_nan=False, indent=2).encode(),
    )
