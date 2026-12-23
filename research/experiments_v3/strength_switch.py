"""实验 70～71。每季只使用季首前 242 个交易日的独立参考账户权益。"""

import argparse
import json
from pathlib import Path
from statistics import mean, median

from youzi_quant.services.weekly_performance import weekly_performance

from desk_replay import quarter, replay_desk
from desk_study import account
from speed_train import DATA, END
from strength_goals import periods
from strength_timing import compare_paths, failures, prepare_controls


def choose(base: list[dict], learned: list[dict], start: int, *, guard: bool = False) -> str:
    """只取昨天和 242 个交易日前的本金，以整数分交叉相乘比较。"""
    if start < 242:
        return "base"

    def ends(ledger: list[dict]) -> tuple[int, int]:
        return round(ledger[start - 242]["before"] * 100), round(ledger[start - 1]["nav"] * 100)

    b0, b1 = ends(base)
    l0, l1 = ends(learned)
    if min(b0, b1, l0, l1) <= 0:
        raise ValueError("参考权益必须为正")
    if guard and b1 <= b0 and l1 <= l0:
        return "cash"
    return "learned" if l1 * b0 > b1 * l0 else "base"


def switch(days: list[str], ledgers: dict, plans: dict, *, guard: bool = False) -> tuple[dict, dict]:
    """季度内锁定一个来源，不递补，不重新安排持仓退出。"""
    selected, allocation = {}, {}
    if any([row["day"] for row in ledger] != days for ledger in ledgers.values()):
        raise ValueError("参考账户日历不同")
    for i, day in enumerate(days):
        q = quarter(day)
        if q not in allocation:
            source = choose(ledgers["base"], ledgers["learned"], i, guard=guard)
            allocation[q] = {"source": source, "through": days[i - 1] if i >= 242 else None}
        if allocation[q]["source"] == "cash":
            continue
        current = plans[allocation[q]["source"]]
        if day in current:
            selected[day] = current[day]
    return selected, allocation


def breakdown(ledger: list[dict]) -> dict:
    """自然年度按上一年期末权益结转，完整周才计入周统计。"""
    years = []
    for first, last, _, balance in periods(ledger)["years"]:
        before = years[-1]["balance"] if years else ledger[0]["before"]
        years.append(
            {"first": first, "last": last, "balance": balance, "total": 100 * (balance / before - 1)}
        )
    rates = [row["total"] for row in weekly_performance(ledger)["weeks"]]
    return {
        "years": years,
        "weekly_mean": mean(rates),
        "weekly_median": median(rates),
        "best": max(rates),
        "worst": min(rates),
    }


def study(root: Path, *, guard: bool = False) -> dict:
    """以已经核验的两个原模型恢复参考账户，统一在相同交易日结转。"""
    previous = json.loads(Path(__file__).with_name("strength_timing_66.json").read_bytes())
    sample, _, _, learned, _, _ = prepare_controls(root)
    days = sample.tape.raw["days"]
    plans = {"base": sample.plan, "learned": learned}
    full = days[days >= "2019"].tolist()
    ledger = {k: replay_desk(full, plan, sample.tape)["ledger"] for k, plan in plans.items()}
    picks, allocation = switch(full, ledger, plans, guard=guard)
    if guard:
        original = json.loads(Path(__file__).with_name("strength_switch_70.json").read_bytes())
        standard, prior = switch(full, ledger, plans)
        if prior != original["allocation"]:
            raise ValueError("季度来源与实验 70 不同")
    windows = {}
    for key, start, stop in (("full", "2019", "9999"), ("early", "2019", "2024"), ("recent", "2024", "9999")):
        cal = days[(days >= start) & (days < stop)].tolist()
        controls = previous["windows"][key]
        for name, plan in plans.items():
            if account(cal, sample.tape, plan) != controls[name]["summary"]:
                raise ValueError("原参考账户未复现")
        summary = account(cal, sample.tape, picks)
        path = replay_desk(cal, picks, sample.tape)["ledger"]
        calendar = periods(path)
        for unit in ("weeks", "months", "years"):
            calendar.pop(unit)
        row = dict(summary=summary, **calendar)
        row["failed"] = (
            failures(row, True)
            if key == "full"
            else compare_paths(row, [controls["base"], controls["learned"]])
        )
        if guard:
            ref = original["windows"][key]
            if account(cal, sample.tape, standard) != ref["summary"]:
                raise ValueError("季度择优参考未复现")
            row["switch"] = breakdown(replay_desk(cal, standard, sample.tape)["ledger"])
            row["guard"] = breakdown(path)
            if key != "full":
                if (summary["win"] or 0) < ref["summary"]["win"]:
                    row["failed"].append("胜率低于季度择优")
                if summary["drawdown"] < ref["summary"]["drawdown"]:
                    row["failed"].append("回撤大于季度择优")
        windows[key] = row
    return {
        "revision": "strength-guard-71" if guard else "strength-switch-70",
        "end": END,
        "allocation": allocation,
        "windows": windows,
        "passed": all(not row["failed"] for row in windows.values()),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--guard", action="store_true", help="复核实验 70 并检验暂停入场规则")
    args = parser.parse_args()
    result = study(DATA, guard=args.guard)
    with args.output.open("xb") as output:
        output.write(
            (json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
        )
    print(result["passed"])
