"""实验 63。联合扣费增长与盈亏方向训练，重放跨年连续单仓账户。"""
from itertools import groupby
from pathlib import Path
import json
import sys

import numpy as np

from desk_replay import replay_desk
from desk_study import account, prepare
from eligible_rank import train
from leader_features import load_snapshots
from speed_train import DATA, END
from strength_rank import STRONG_FIELDS, strong_inputs
from strength_retrain import compare, rerank
from youzi_quant.services.weekly_performance import weekly_performance


def joint_target(growth: np.ndarray) -> np.ndarray:
    """不成交记零，未知结果仍为缺失，不向任何实际资金账本加分。"""
    return growth + 3 * np.sign(growth)


def annual_rate(ledger: list[dict]) -> float | None:
    """与项目其他组合口径一致，至少 242 日才年化。"""
    if len(ledger) < 242:
        return None
    return 100 * ((ledger[-1]["nav"] / ledger[0]["before"]) ** (242 / len(ledger)) - 1)


def calendar_groups(ledger: list[dict], width: int) -> list[tuple]:
    """月和年分别按自然日期划分，保留最后未完的期间。"""
    periods = []
    for _, group in groupby(ledger, key=lambda row: row["day"][:width]):
        rows = list(group)
        periods.append((rows[0]["day"], rows[-1]["day"], len(rows), rows[-1]["nav"]))
    return periods


def periods(ledger: list[dict]) -> dict:
    """周、月、年只输出各自期末权益，期间期初均承接上一期。"""
    weekly = weekly_performance(ledger)
    weeks = weekly["weeks"]
    floors = []
    cursor = 0
    for week in weeks:
        dates = ledger[cursor:cursor + week["days"]]
        cursor += len(dates)
        if len(dates) == 5:
            floors.append(min(round(row["nav"] * 100) * 100 / round(row["before"] * 100)
                              for row in dates))
    all_weeks = weeks + ([weekly["pending"]] if weekly["pending"] else [])
    return dict(annual=annual_rate(ledger), days=len(ledger), full=len(floors),
                daily2=sum(rate >= 102 for rate in floors), daily5=sum(rate >= 105 for rate in floors),
                week_hits=weekly["hits"], week_count=len(weeks),
                weeks=[(w["start"], w["end"], w["days"], w["balance"]) for w in all_weeks],
                months=calendar_groups(ledger, 7), years=calendar_groups(ledger, 4))


def study(root: Path) -> dict:
    """核对冻结对照、滚动时界和分段账户，再独立重跑连续账户。"""
    reference = json.loads(Path(__file__).with_name("strength_rank_60.json").read_bytes())
    daily = json.loads(Path(__file__).with_name("strength_59.json").read_bytes())["daily"]
    sample = prepare(root)
    raw = sample.tape.raw
    days = raw["days"]
    snaps, mapping = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    rows, x = strong_inputs(sample, snaps, mapping, daily)
    times, known, growth = sample.times[rows], sample.known[rows], sample.growth[rows]
    scores, meta = train(days, times, x, known, growth, fields=STRONG_FIELDS)
    trial, training = train(days, times, x, known, joint_target(growth), fields=STRONG_FIELDS)
    if meta != reference["training"] or meta["folds"] != training["folds"] or days[-1] != END:
        raise ValueError("原模型、季度边界或行情截止日不一致")
    results = compare(sample, rows, scores, trial, reference)
    plans = dict(base=sample.plan, learned=rerank(sample, rows, scores), joint=rerank(sample, rows, trial))
    windows = {}
    for start in ("2019", "2024"):
        cal = days[days >= start].tolist()
        windows[start] = {}
        for method, plan in plans.items():
            run = replay_desk(cal, plan, sample.tape)
            summary = account(cal, sample.tape, plan)
            if start == "2024" and summary != results[start][dict(learned="previous", joint="trial", base="base")[method]]:
                raise ValueError("近期账户未复现")
            windows[start][method] = dict(summary=summary, **periods(run["ledger"]))
        segment = days[(days >= start) & (days < ("2024" if start == "2019" else "9999"))].tolist()
        check = results[start]
        check["annual"] = annual_rate(replay_desk(segment, plans["joint"], sample.tape)["ledger"])

    full = windows["2019"]["joint"]
    metrics = full["summary"]
    passed = (not results["2019"]["failed"] and not results["2024"]["failed"]
              and metrics["win"] >= 60
              and full["week_hits"] == full["week_count"] > 0 and metrics["hits"] == metrics["months"] > 0)
    return dict(revision="strength-goals-63", end=END, windows=windows, training=training,
                segments=results, passed=passed)


if __name__ == "__main__":
    result = study(DATA)
    blob = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
    with Path(sys.argv[1]).open("xb") as output:
        output.write(blob.encode("utf-8"))
    print(result["training"]["quarters"], result["passed"])
