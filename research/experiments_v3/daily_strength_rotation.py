"""验证相同首名下的补充短持与开盘实卖后收盘换仓。"""

import json
from pathlib import Path

from daily_strength_study import DATA, plans
from holding_rotation import account
from period_rank import WINDOWS
from start_exit_study import orders
from start_exit_train import frozen, save


def compare(row: dict, base: dict) -> list[str]:
    """胜率、回撤和持仓覆盖独立检查，净收益不能退步。"""
    a, b = row["summary"], base["summary"]
    checks = {
        "空仓未减少": row["flat"] >= base["flat"],
        "胜率未提高": a["win"] is None or a["win"] <= b["win"],
        "回撤未缩小": a["drawdown"] <= b["drawdown"],
        "净收益降低": a["total"] < b["total"],
        "加费未盈利": a["stress"] <= 0,
        "去三笔未盈利": a["trimmed"] <= 0,
    }
    return [k for k, v in checks.items() if v]


def study(root: Path) -> dict:
    """每个试验从同一本金独立重跑，不根据后来首名是否能买到决定卖出。"""
    ref, tape = frozen(root)
    original = ref["daily"]["official"]
    variants = plans(root, tape.raw, original)
    return evaluate(root, tape, original, variants, ("swap", "short", "both"))


def evaluate(
    root: Path, tape, original: dict, variants: dict, modes: tuple[str, ...]
) -> dict:
    """相同的补充持仓及换仓规则用于两个独立训练目标。"""
    initial = json.loads((root / "daily-strength-study-v1.json").read_bytes())[
        "windows"
    ]
    windows = {}

    def overnight(pos: dict, day: str, i: int) -> None:
        if pos["signal"] not in original and i >= pos["entered"]:
            pos.update(trigger=day, reason="补充短持")

    for key, start, end in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < end]
        group = {}
        base = initial[key]["official"]
        for name, signals in variants.items():
            plan = orders(tape, {d: signals[d] for d in days if d in signals})
            for mode in modes:
                if name == "official" and mode != "swap":
                    continue
                row = account(
                    tape,
                    days,
                    plan,
                    set(),
                    mode != "short",
                    on_close=overnight if mode != "swap" else None,
                )
                row["flat"] = row["actions"]["sell"] + row["actions"]["flat"]
                row["failed"] = compare(row, base)
                group[name + "_" + mode] = row
        windows[key] = group
    return {
        "windows": windows,
        "passed": [
            name
            for name in windows["full"]
            if all(not g[name]["failed"] for g in windows.values())
        ],
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / "daily-strength-rotation-v1.json",
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode(),
    )
    print(result["passed"])
