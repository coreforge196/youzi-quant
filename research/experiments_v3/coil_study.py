"""缩量回踩与强势退出独立回放，分清同一买入的差额和账户变化。"""

import hashlib
import json
from pathlib import Path

import numpy as np
from anticipate import Tape
from board_window_study import observable, signals, verify_trades
from board_window_train import event
from coil_train import FILE, MODEL
from desk_replay import buy_order, charge, replay_desk, settle, summarize
from holding_rotation import account
from period_rank import WINDOWS
from speed_train import DATA
from start_exit_study import orders
from start_exit_train import REFERENCE, frozen, save
from youzi_quant.services.short_portfolio import CASH, check_exit


def strong_close(tape: Tape, pos: dict, day: str) -> bool:
    """只看买入起到当前收盘。停牌、风险和除权断裂不放宽。"""
    end = tape.days[day]
    start = tape.days[pos["entry"]]
    if end < 4 or start > end or pos["value"] <= pos["entry_value"]:
        return False
    begin = min(start, end - 4)
    ix = slice(begin, end + 1), tape.codes[pos["code"]]
    close, prev, state = (tape.raw[k][ix] for k in ("close", "prev", "status"))
    if (
        np.any(state != 1)
        or np.any(close[:-1] != prev[1:])
        or close[-1] * 5 < close[-5:].sum()
    ):
        return False
    return bool(
        np.any(close[start - begin :] == (prev[start - begin :] * 11 + 5) // 10)
    )


def flexible(tape: Tape):
    """先计算原卖点。只复核当天新出现的跟踪止盈，不接触已锁定委托或硬止损。"""

    def review(pos: dict, day: str, i: int) -> None:
        if pos.get("trigger") or pos["deferred"]:
            return
        trial = pos.copy()
        check_exit(trial, day)
        if trial.get("reason") == "跟踪止盈" and strong_close(tape, pos, day):
            multiple = pos["value"] / pos["entry_value"]
            if multiple > trial["peak"] * 0.93:
                pos["peak"] = trial["peak"]
                return
        pos.update(trial)

    return review


def same_buy(tape: Tape, days: list, plan: dict, run: dict) -> dict:
    """从每笔实际买入的相同价格和手数恢复原退出，重算净差额。"""
    by_day = {d: i for i, d in enumerate(days)}
    changes = []
    unknown = 0
    for new in run["trades"]:
        d, code = new["entry"], new["code"]
        i = by_day[d]
        row = plan[new["signal"]][0]
        first = tape.get((d, code))
        pos = buy_order(row, first, d, i, round(CASH * 100), False)
        if pos is None:
            raise ValueError("买入约束不一致")
        amount = round(first[0] * 100) * new["shares"]
        fee = charge(amount, True, False)
        pos.update(
            qty=new["shares"],
            paid=amount + fee,
            fee=fee,
            value=amount,
            entry_value=amount,
        )
        for j in range(i, len(days)):
            old = settle(pos, days[j], j, tape.get((days[j], code)), False, None)
            if old:
                if (old["exit"], old["at_open"]) != (new["exit"], new["at_open"]):
                    changes.append(new["net"] - old["net"])
                elif old["profit"] != new["profit"]:
                    raise ValueError("同买同卖账本不一致")
                break
        else:
            unknown += 1
    return {
        "changed": len(changes),
        "won": sum(v > 0 for v in changes),
        "lost": sum(v < 0 for v in changes),
        "mean": sum(changes) / len(changes) if changes else None,
        "pending": unknown + run["remaining"],
    }


def evaluate(tape: Tape, days: list, plan: dict, records: dict, follow: bool) -> dict:
    """原撮合、加费和去三笔使用各自的真实仓位。"""
    rule = flexible(tape) if follow else None
    result = account(tape, days, plan, set(), False, exit_rule=rule)
    run = replay_desk(days, plan, tape, exit_rule=rule)
    if any(result["summary"][k] != v for k, v in summarize(run).items()):
        raise ValueError("标准账户未对平")
    last = tape.days[days[-1]]
    complete = [r for d, r in records.items() if observable(r, last - tape.days[d])]
    evidence = signals(complete)
    evidence["account"] = verify_trades(days, records, run["trades"])
    evidence["unknown"] = len(records) - len(complete)
    result.update(events=evidence, trades=run["trades"], nav=run["ledger"][-1]["nav"])
    if follow:
        result["paired"] = same_buy(tape, days, plan, run)
    return result


def judge(row: dict, controls: list[dict]) -> list[str]:
    """检查实际改变卖点的交易数，不以候选数量代替。"""
    s = row["summary"]
    failures = []
    if s["closed"] < 30 or row["paired"]["changed"] < 10:
        failures.append("样本")
    if min(s["trimmed"], s["stress"]) <= 0:
        failures.append("压力")
    for k, label in (("total", "收益"), ("win", "胜率"), ("drawdown", "回撤")):
        bound = max(control["summary"][k] for control in controls)
        if s[k] is None or s[k] < bound or (k == "total" and s[k] == bound):
            failures.append(label)
    return failures


def study(root: Path) -> dict:
    """原策略复现后逐段独立比较，案例不进入账户。"""
    ref, tape = frozen(root)
    payload = (root / FILE).read_bytes()
    data = json.loads(payload)
    if (
        data["source"] != REFERENCE
        or hashlib.sha256((root / MODEL).read_bytes()).hexdigest() != data["digest"]
    ):
        raise ValueError("回放输入不一致")
    daily = {k: ref["daily"][k] for k in ("official", "start_rank")}
    daily.update(data["daily"])
    calendar = tape.raw["days"].tolist()
    windows = {}
    for window, start, stop in WINDOWS:
        days = [d for d in calendar if start <= d < stop]
        group = {}
        for method, source in daily.items():
            plan = orders(tape, {d: source[d] for d in days if d in source})
            records = {}
            for d in plan:
                offset, bought, caught = event(
                    tape, tape.days[d], tape.codes[source[d]]
                )
                records[d] = {"offset": offset, "bought": bought, "caught": caught}
            normal = evaluate(tape, days, plan, records, False)
            if method in ("official", "start_rank"):
                prior = ref["windows"][window][method]
                if any(
                    prior["summary"][k] != v for k, v in normal["summary"].items()
                ) or any(prior[k] != normal[k] for k in ("week", "month")):
                    raise ValueError("原版账户复核失败")
            group[method] = normal
            follow = evaluate(tape, days, plan, records, True)
            follow["failed"] = judge(follow, [normal])
            group[method + "_follow"] = follow
        group["positive_follow"]["joint_failed"] = judge(
            group["positive_follow"],
            [group[k] for k in ("official", "start_rank", "amount", "positive")],
        )
        windows[window] = group
        print(window, group["positive_follow"]["joint_failed"], flush=True)
    cases = {}
    for d in ("2026-12-04", "2026-12-07", "2026-12-08"):
        plan = orders(tape, {d: "002467"})
        span = calendar[tape.days[d] :]
        cases[d] = [
            replay_desk(span, plan, tape, exit_rule=rule)
            for rule in (None, flexible(tape))
        ]
    return {
        "input": hashlib.sha256(payload).hexdigest(),
        "windows": windows,
        "cases": cases,
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / "coil-results-v1.json",
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
