"""统计首板观察、独立撮合及单仓成交，三者分别核算。"""

import hashlib
import json
from pathlib import Path

from board_window_train import CONTROLS, METHODS, OUTPUT
from period_rank import WINDOWS
from speed_train import DATA
from start_exit_study import calculate, orders
from start_exit_train import REFERENCE, frozen, save


def observable(record: dict, remaining: int) -> bool:
    """只统计窗口内已知的首板或完整三日未命中。"""
    offset = record["offset"]
    return offset >= 0 and (offset or 3) <= remaining


def signals(records: list[dict]) -> dict:
    """输入仅含已观察到结局的信号，保留未买入和中途卖出的情况。"""
    days = [sum(r["offset"] == i for r in records) for i in (1, 2, 3)]
    boarded = [r for r in records if r["offset"] > 0]
    bought = sum(r["bought"] for r in boarded)
    caught = sum(r["caught"] for r in boarded)
    return {
        "count": len(records),
        "timing": days,
        "boards": len(boarded),
        "open": bought,
        "caught": caught,
        "blocked": len(boarded) - bought,
        "sold": bought - caught,
    }


def factor_groups(observations: dict, left: dict) -> dict:
    """不按结局决定分组，未知事件与行业缺失单列。"""
    pool = [
        (r, left[d])
        for d, rows in observations.items()
        if d in left
        for r in rows.values()
    ]
    results = {}
    for key in ("expansion", "rising", "leading"):
        result = {"missing": sum(r[key] is None for r, _ in pool), "pool": len(pool)}
        for name, high in (("yes", True), ("no", False)):
            group = [(r, n) for r, n in pool if r[key] is high]
            row = signals([r for r, n in group if observable(r, n)])
            row["unknown"] = len(group) - row["count"]
            result[name] = row
        results[key] = result
    return results


def verify_trades(days: list[str], selected: dict, trades: list[dict]) -> int:
    """按真实模拟卖出时点确认是否持有到首次涨停收盘。"""
    index = {d: i for i, d in enumerate(days)}
    total = 0
    for trade in trades:
        d = trade["signal"]
        event = selected[d]
        if not event["bought"] or index[trade["entry"]] != index[d] + 1:
            raise ValueError("独立买入与账户买入不符")
        if event["offset"] <= 0:
            continue
        board = index[d] + event["offset"]
        sold = index[trade["exit"]]
        held = sold > board or (sold == board and not trade["at_open"])
        if board < len(days) and held != event["caught"]:
            raise ValueError("首板时持仓未对平")
        total += int(held)
    return total


def comparisons(selected: dict, controls: dict) -> dict:
    """同日两边均可比时才统计捕捉差，防止缺失造成假增益。"""
    result = {}
    for name, base in controls.items():
        common = selected.keys() & base.keys()
        gain = sum(selected[d]["caught"] and not base[d]["caught"] for d in common)
        loss = sum(base[d]["caught"] and not selected[d]["caught"] for d in common)
        result[name] = {"count": len(common), "gain": gain, "loss": loss}
    return result


def failures(row: dict, group: dict) -> list[str]:
    """收益、捕捉与风险须同时满足登记条件。"""
    summary = row["summary"]
    failed = []
    if summary["closed"] < 30 or row["swaps"] < 30:
        failed.append("样本")
    if any(r["gain"] <= r["loss"] for r in row["pairs"].values()):
        failed.append("捕捉")
    if min(summary["stress"], summary["trimmed"]) <= 0:
        failed.append("压力")
    for key, label in (("total", "收益"), ("win", "胜率"), ("drawdown", "回撤")):
        required = max(group[k]["summary"][key] for k in CONTROLS)
        value = summary[key]
        if value is None or value < required or (key == "total" and value == required):
            failed.append(label)
    return failed


def study(root: Path, extra: dict | None = None) -> dict:
    """复核训练文件、两项旧账户和每笔交易，区间各自独立。"""
    ref, tape = frozen(root)
    blob = (root / OUTPUT).read_bytes()
    data = json.loads(blob)
    model = root / "research-board-window-2026Q4.txt"
    if (
        data["source"] != REFERENCE
        or hashlib.sha256(model.read_bytes()).hexdigest()
        != data["training"]["leader"]["last_model"]
    ):
        raise ValueError("训练输入或主模型不一致")
    daily = data["daily"]
    if extra:
        if daily.keys() & extra.keys():
            raise ValueError("补充方案不能覆盖已登记组")
        daily.update(extra)
    for key in CONTROLS[:2]:
        if daily[key] != ref["daily"][key]:
            raise ValueError("对照首名不一致")
    observations = data["observations"]
    if any(p.keys() != observations.keys() for p in daily.values()):
        raise ValueError("候选日不一致")
    windows, factors = {}, {}
    for window, start, stop in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < stop]
        left = {d: len(days) - i - 1 for i, d in enumerate(days)}
        group, controls = {}, {}
        factors[window] = factor_groups(observations, left)
        for key in (*CONTROLS[:2], *METHODS, *(extra or {})):
            plan = {d: c for d, c in daily[key].items() if d in left}
            result = calculate(tape, days, orders(tape, plan), "start_rank", {})
            if key in CONTROLS[:2]:
                original = ref["windows"][window][key]
                if any(
                    result["summary"][k] != original["summary"][k]
                    for k in result["summary"]
                ) or any(result[k] != original[k] for k in ("week", "month")):
                    raise ValueError("原始账户未复现")
            selected = {d: observations[d][c] for d, c in plan.items()}
            complete = {d: r for d, r in selected.items() if observable(r, left[d])}
            evidence = signals(list(complete.values()))
            evidence["unknown"] = len(selected) - len(complete)
            evidence["account"] = verify_trades(days, selected, result["trades"])
            result["events"] = evidence
            result["swaps"] = sum(daily["start_rank"][d] != c for d, c in plan.items())
            if key in CONTROLS:
                controls[key] = complete
            else:
                result["pairs"] = comparisons(complete, controls)
                result["failed"] = failures(result, group)
            group[key] = result
        windows[window] = group
    passed = {
        key: all(not windows[w][key]["failed"] for w in ("early", "recent"))
        for key in (*METHODS[1:], *(extra or {}))
    }
    return {
        "input": hashlib.sha256(blob).hexdigest(),
        "windows": windows,
        "factors": factors,
        "passed": passed,
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / "board-window-results-v1.json",
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    print(result["passed"])
