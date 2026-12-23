"""一周持有对照。同笔收益差与有限资金账户分别核算。"""

import hashlib
import json
from pathlib import Path
from statistics import mean

from anticipate import Tape
from desk_replay import CloseReview, replay_desk, summarize
from holding_rotation import account
from period_rank import WINDOWS
from speed_train import DATA
from start_exit_study import orders
from start_exit_train import REFERENCE, frozen, save
from week_keep_train import FILE, MODEL, technical
from youzi_quant.services.short_portfolio import CASH, check_exit

MODES = ("original", "three", "five", "next", "trend", "model")
RESULT = "week-keep-study-v1.json"


def reviewer(
    tape: Tape, checks: dict, mode: str, log: list | None = None
) -> CloseReview | None:
    """预定收盘退出与复判后次日开盘出售分开。先执行风险检查，不能撤回。"""
    if mode not in MODES:
        raise ValueError("未知持有策略")
    if mode == "original":
        return None

    def decide(pos: dict, day: str, i: int) -> None:
        age = i - pos["entered"]
        if age == 0:
            pos["due"] = i + (2 if mode == "three" else 4)
        check_exit(pos, day)
        if (
            age != 2
            or mode in ("three", "five")
            or pos.get("trigger")
            or pos["deferred"]
        ):
            return
        code = pos["code"]
        if technical(tape.raw, tape.days[day], tape.codes[code]) is None:
            return
        record = checks.get(pos["signal"], {}).get(code)
        if not record or record["day"] != day:
            raise ValueError("可用复判日缺少当时预测")
        hold = (mode == "model" and record["score"] > 0) or (
            mode == "trend" and record["trend"]
        )
        if log is not None:
            log.append(
                {"signal": pos["signal"], "code": code, "day": day, "hold": hold}
            )
        if not hold:
            pos.update(trigger=day, reason="第三日复判")

    return decide


def run(tape: Tape, days: list, plan: dict, checks: dict, mode: str) -> dict:
    """对平标准净值和交易数，压力与删单账户不共用成交结果。"""
    result = account(
        tape, days, plan, set(), False, exit_rule=reviewer(tape, checks, mode)
    )
    log = []
    replay = replay_desk(days, plan, tape, exit_rule=reviewer(tape, checks, mode, log))
    if any(result["summary"][k] != v for k, v in summarize(replay).items()):
        raise ValueError("账户回放未对平")
    result.update(
        decisions=log, trades=replay["trades"], nav=replay["ledger"][-1]["nav"]
    )
    return result


def paired(tape: Tape, days: list, plan: dict, checks: dict) -> dict:
    """只统计达到有效复判日的独立入场。两种卖法的成交日期在窗口内才比较。"""
    ix = {d: i for i, d in enumerate(days)}
    result = {}
    for hold in (True, False):
        balance = []
        pending = 0
        risk = 0
        for signal, orders_for_day in plan.items():
            code = orders_for_day[0]["code"]
            info = checks.get(signal, {}).get(code)
            if not info or info["day"] > days[-1] or (info["score"] > 0) != hold:
                continue
            if ix[info["day"]] != ix[signal] + 3:
                raise ValueError("复判日期与交易日历错位")
            span = days[ix[signal] :]
            sides = []
            for mode in ("next", "five"):
                for stop in (min(12, len(span)), len(span)):
                    record = replay_desk(
                        span[:stop],
                        {signal: orders_for_day},
                        tape,
                        exit_rule=reviewer(tape, checks, mode),
                    )
                    if not record["remaining"] or stop == len(span):
                        break
                if not record["trades"] and not record["remaining"]:
                    raise ValueError("存在未入场复判")
                sides.append(record["trades"][0] if record["trades"] else None)
            early, late = sides
            if not early or not late:
                pending += 1
                continue
            if (
                early["shares"] != late["shares"]
                or early["entry"] != late["entry"]
                or early["trigger"] != info["day"]
            ):
                raise ValueError("同买路径异常")
            risk += int(late["trigger"] is not None)
            balance.append(100 * (late["profit"] - early["profit"]) / CASH)
        result["keep" if hold else "exit"] = {
            "closed": len(balance),
            "pending": pending,
            "risk": risk,
            "better": sum(v > 0 for v in balance),
            "worse": sum(v < 0 for v in balance),
            "mean": mean(balance) if balance else None,
        }
    return result


def judge(group: dict) -> list[str]:
    """收益须严格领先同一首名各对照，原版回撤和胜率为底线。"""
    s = group["model"]["summary"]
    original = group["original"]["summary"]
    failed = []
    if min(s["closed"], len(group["model"]["decisions"])) < 30:
        failed.append("样本")
    if s["total"] <= max(group[k]["summary"]["total"] for k in MODES if k != "model"):
        failed.append("收益")
    if s["win"] is None or s["win"] < original["win"]:
        failed.append("胜率")
    if s["drawdown"] < original["drawdown"]:
        failed.append("回撤")
    if s["stress"] <= 0:
        failed.append("加费")
    if s["trimmed"] <= 0:
        failed.append("去三笔")
    return failed


def study(root: Path) -> dict:
    """按两个首名分别比较，不让一套策略替另一套抵消亏损。"""
    ref, tape = frozen(root)
    payload = (root / FILE).read_bytes()
    data = json.loads(payload)
    if (
        data["source"] != REFERENCE
        or data["digest"] != hashlib.sha256((root / MODEL).read_bytes()).hexdigest()
    ):
        raise ValueError("一周持有模型或信号源变化")
    windows = {}
    for key, begin, end in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if begin <= d < end]
        windows[key] = {}
        for source in ("official", "start_rank"):
            picks = ref["daily"][source]
            plan = orders(tape, {d: picks[d] for d in days if d in picks})
            group = {
                mode: run(tape, days, plan, data["checks"], mode) for mode in MODES
            }
            old = ref["windows"][key][source]
            if any(
                old["summary"][k] != value
                for k, value in group["original"]["summary"].items()
            ) or any(group["original"][k] != old[k] for k in ("week", "month")):
                raise ValueError("原版账户不一致")
            comparison = paired(tape, days, plan, data["checks"])
            windows[key][source] = {
                "group": group,
                "paired": comparison,
                "failed": judge(group),
            }
            print(
                key,
                source,
                judge(group),
                [round(v["summary"]["total"], 2) for v in group.values()],
                flush=True,
            )
    return {"source": hashlib.sha256(payload).hexdigest(), "windows": windows}


if __name__ == "__main__":
    save(
        DATA / RESULT,
        json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
