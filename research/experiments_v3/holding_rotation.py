"""实验 86～90。单只满仓每日最多两笔成交，逐日核对资金与仓位。"""

import json
import sys
from pathlib import Path
from statistics import mean

from youzi_quant.services.weekly_performance import (
    monthly_performance,
    period_goals,
    weekly_performance,
)

from anticipate import Tape
from desk_replay import CloseReview, EntrySwitch, replay_desk, summarize
from period_rank import WINDOWS
from period_rank import summarize as period_summary
from speed_train import DATA, END, dataset


def confirmed(days: list[str], signals: set[tuple]) -> set[tuple]:
    """连续两天指向同一仓位，不跨越停牌或无信号日。"""
    previous = dict(zip(days[1:], days[:-1], strict=True))
    return {(s, c, d) for s, c, d in signals if (s, c, previous.get(d)) in signals}


def activity(run: dict) -> dict:
    """成交按实际买卖两侧分别计数，无成交日再分空仓与持有。"""
    counts = {"flat": 0, "hold": 0, "buy": 0, "sell": 0, "swap": 0}
    occupied = False
    for row in run["ledger"]:
        bought, sold = row["bought"], row["sold"]
        if sold and not occupied or bought and occupied and not sold:
            raise ValueError("仓位重叠或当天回转")
        occupied = bought or (occupied and not sold)
        if occupied != row["holding"]:
            raise ValueError("仓位未对平")
        if sold:
            key = "swap" if bought else "sell"
        elif bought:
            key = "buy"
        else:
            key = "hold" if occupied else "flat"
        counts[key] += 1
    if (
        counts["sell"] + counts["swap"] != len(run["trades"])
        or counts["buy"] - counts["sell"] != run["remaining"]
    ):
        raise ValueError("成交未对平")
    return counts


def replay_scenarios(
    tape: Tape, days: list[str], picks: dict, exits: set[tuple], rotate: bool,
    *, on_close: CloseReview | None = None, exit_rule: CloseReview | None = None,
    entry_switch: EntrySwitch | None = None,
) -> tuple[dict, dict, dict]:
    """三种假设均从相同本金独立开始。减少信号后须重跑占仓冲突。"""

    def execute(plan: dict, stress: bool = False) -> dict:
        return replay_desk(
            days,
            plan,
            tape,
            stress,
            rotate_close=rotate,
            on_close=on_close,
            exit_rule=exit_rule,
            entry_switch=entry_switch,
            record_actions=True,
            exit_signal=lambda s, c, d: (s, c, d) in exits,
        )

    normal = execute(picks)
    stress = execute(picks, True)
    trades = normal["trades"]
    winners = sorted((t for t in trades if t["profit"] > 0), key=lambda t: -t["profit"])
    remove = {t["signal"] for t in winners[:3]}
    trimmed = execute({s: v for s, v in picks.items() if s not in remove})
    for run in (normal, stress, trimmed):
        activity(run)
        if any(t["entry"] >= t["exit"] for t in run["trades"]):
            raise ValueError("新仓当日卖出")
    return normal, stress, trimmed


def account(tape: Tape, days: list[str], picks: dict, exits: set[tuple], rotate: bool,
            *, on_close: CloseReview | None = None, exit_rule: CloseReview | None = None,
            entry_switch: EntrySwitch | None = None) -> dict:
    """对完整研究区间额外核对周、月目标统计。"""
    normal, stress, trimmed = replay_scenarios(
        tape, days, picks, exits, rotate, on_close=on_close,
        exit_rule=exit_rule, entry_switch=entry_switch,
    )
    trades = normal["trades"]
    ledger = normal["ledger"]
    weekly, monthly = weekly_performance(ledger), monthly_performance(ledger)
    summary = summarize(normal)
    if (summary["months"], summary["hits"]) != (monthly["count"], monthly["hits"]):
        raise ValueError("月度统计未对平")
    summary.update(
        stress=summarize(stress)["total"],
        trimmed=summarize(trimmed)["total"],
        held=mean(t["held"] for t in trades) if trades else None,
        early=sum(t["reason"] == "提前退出" for t in trades),
    )
    return {
        "summary": summary,
        "actions": activity(normal),
        "week": period_summary(weekly, "weeks"),
        "month": period_summary(monthly, "months"),
        "goals": period_goals(weekly, monthly),
    }


def study(root: Path, model: dict) -> dict:
    reference = json.loads(Path(__file__).with_name("period_sector_82.json").read_bytes())
    meta = model["training"]
    if model["end"] != END or len(meta["folds"]) != 32 or any(f["last"] >= f["start"] for f in meta["folds"]):
        raise ValueError("时界不符")
    tape = Tape(dataset(root))
    calendar = tape.raw["days"].tolist()
    signals = set(map(tuple, model["exit"]))
    twice = confirmed(calendar, signals)
    methods = {
        "switch": (set(), False),
        "fill": (set(), False),
        "daily": (signals, False),
        "confirm": (twice, False),
        "swap": (set(), True),
        "daily_swap": (signals, True),
        "confirm_swap": (twice, True),
    }
    protected = model.get("protection")
    if protected:
        if set(protected["training"]) != {"admitted", "protect"} or any(
            len(m["folds"]) != 32 or any(f["last"] >= f["start"] for f in m["folds"])
            for m in protected["training"].values()
        ):
            raise ValueError("保护模型时界不符")
        original = json.loads(Path(__file__).with_name("holding_rotation_90.json").read_bytes())
        methods = {k: methods[k] for k in ("fill", "daily")}
        for name in ("admitted", "protect", "weak"):
            methods[name] = (set(map(tuple, protected["signals"][name])), False)
        methods["weak_swap"] = (methods["weak"][0], True)
    windows = {}
    for window, start, stop in WINDOWS:
        days = [d for d in calendar if start <= d < stop]
        windows[window] = {}
        for name, (exits, rotate) in methods.items():
            source = "switch" if name == "switch" else "fill"
            result = account(tape, days, model["plans"][source], exits, rotate)
            if name in ("switch", "fill"):
                control = reference["windows"][window][name]
                if any(result[k] != control[k] for k in ("week", "month", "goals")) or any(
                    v != control["summary"][k] for k, v in result["summary"].items()
                ):
                    raise ValueError(f"{name} 历史对照发生变化")
            if protected and name in ("fill", "daily") and result != original["windows"][window][name]:
                raise ValueError("原持仓对照未复现")
            windows[window][name] = result
    source = protected or model
    return {
        "revision": "holding-94" if protected else "holding-90",
        "end": END,
        "training": source["training"],
        "decisions": source["decisions"],
        "windows": windows,
        "passed": {k: all(w[k]["goals"]["passed"] for w in windows.values()) for k in methods},
    }


if __name__ == "__main__":
    report = study(DATA, json.loads(Path(sys.argv[1]).read_bytes()))
    with Path(sys.argv[2]).open("xb") as stream:
        stream.write((json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode())
    print(report["passed"])
