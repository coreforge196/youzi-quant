"""对照情绪过滤与退出规则。账户收益和同笔卖点差异分别统计。"""

import hashlib
import json
from pathlib import Path
from statistics import mean

import numpy as np
from anticipate import Tape
from cycle_phase import PHASES, STAGE, environment, stages
from cycle_phase_train import FILE, MODEL
from desk_replay import CloseReview, buy_order, quarter, replay_desk, settle, summarize
from holding_rotation import account
from period_rank import WINDOWS
from speed_train import DATA
from start_exit_study import orders
from start_exit_train import REFERENCE, frozen, save
from youzi_quant.services.short_portfolio import CASH, check_exit

RESULT = "cycle-phase-study-v1.json"
CONTROLS = ("official", "start_rank", "joint")
MODES = ("original", "filter", "delay", "protect", "both", "complete")


def review(tape: Tape, phase: np.ndarray, mode: str) -> CloseReview | None:
    """新触发当天才可更改决策。查表用冻结日历，账户日序仅供撮合。"""
    if mode in ("filter", "original"):
        return None
    if mode not in MODES:
        raise ValueError("未知的退出方式")

    def decide(pos: dict, day: str, _i: int) -> None:
        if pos.get("trigger") or pos["deferred"]:
            return
        check_exit(pos, day)
        t = tape.days[day]
        if t < 10 or pos["value"] <= pos["entry_value"]:
            return
        multiple = pos["value"] / pos["entry_value"]
        delay = (
            mode != "protect"
            and phase[t] in (1, 2)
            and pos.get("reason") == "跟踪止盈"
            and not pos.get("grace")
            and multiple >= pos["peak"] * 0.95 - 1e-10
        )
        protect = (
            mode != "delay"
            and phase[t] == 4
            and not pos.get("trigger")
            and pos["peak"] >= 1.04 - 1e-10
        )
        if not (delay or protect):
            return
        c = tape.codes[pos["code"]]
        row = stages(tape.raw, np.array([t]), np.array([c]))[0]
        if not np.isfinite(row).all():
            return
        if protect and row[STAGE.index("weakening")]:
            pos.update(trigger=day, reason="退潮保护")
        if delay and row[STAGE.index("active10")] > 0:
            prices = tape.raw["close"][t - 4 : t + 1, c]
            if prices[-1] * 5 >= prices.sum():
                pos.pop("trigger")
                pos.pop("reason")
                pos.update(grace=day, skip_extension=True)

    return decide


def attribution(trades: list, tape: Tape, phase: np.ndarray) -> dict:
    """按信号日归因，不能用买入或卖出日状态替代。"""
    result = {}
    for i, label in enumerate(PHASES):
        nets = [v["net"] for v in trades if phase[tape.days[v["signal"]]] == i]
        result[label] = {
            "closed": len(nets),
            "win": 100 * sum(v > 0 for v in nets) / len(nets) if nets else None,
            "mean": mean(nets) if nets else None,
        }
    return result


def replay(tape: Tape, days: list, source: dict, phase: np.ndarray, mode: str) -> dict:
    """每种费用与删单情形重新撮合，保持原单仓限制。"""
    signals = {
        d: source[d]
        for d in days
        if d in source
        and (mode not in ("filter", "complete") or phase[tape.days[d]] != 4)
    }
    plan = orders(tape, signals)
    callback = review(tape, phase, mode)
    result = account(tape, days, plan, set(), False, exit_rule=callback)
    run = replay_desk(days, plan, tape, exit_rule=callback)
    if any(result["summary"][k] != v for k, v in summarize(run).items()):
        raise ValueError("单仓回放未对平")
    result.update(
        count=len(plan),
        trades=run["trades"],
        nav=run["ledger"][-1]["nav"],
        states=attribution(run["trades"], tape, phase),
    )
    return result


def paired(tape: Tape, days: list, source: dict, phase: np.ndarray) -> dict:
    """同股票、同一开盘、同一股数比较，窗口末未平仓不填补卖价。"""
    rules = {k: review(tape, phase, k) for k in ("original", "delay", "protect")}
    differences = {k: [] for k in ("delay", "protect")}
    pending = dict.fromkeys(differences, 0)
    entries = 0
    for i, day in enumerate(days[:-1]):
        if day not in source or quarter(day) != quarter(days[i + 1]):
            continue
        for code in source[day]:
            order = {"code": code, "day": day, "price": tape.get((day, code))[1]}
            entry = buy_order(
                order,
                tape.get((days[i + 1], code)),
                days[i + 1],
                i + 1,
                round(CASH * 100),
                False,
            )
            if not entry:
                continue
            entries += 1
            paths = {k: entry.copy() for k in rules}
            trades = {}
            for j in range(i + 1, len(days)):
                current = days[j]
                bar = tape.get((current, code))
                if not bar:
                    break
                for key, pos in paths.items():
                    if key in trades:
                        continue
                    closed = settle(pos, current, j, bar, False, None, rules[key])
                    if closed:
                        trades[key] = closed
                if len(trades) == len(paths):
                    break
            for key, records in differences.items():
                if key not in trades or "original" not in trades:
                    pending[key] += 1
                    continue
                old, new = trades["original"], trades[key]
                if (old["exit"], old["at_open"]) != (new["exit"], new["at_open"]):
                    records.append(
                        {
                            "signal": day,
                            "code": code,
                            "entry": entry["entry"],
                            "before": old["exit"],
                            "after": new["exit"],
                            "delta": new["net"] - old["net"],
                        }
                    )
                elif old["profit"] != new["profit"]:
                    raise ValueError("相同买卖时点的损益未对平")
    result = {}
    for key, records in differences.items():
        values = [v["delta"] for v in records]
        result[key] = {
            "entries": entries,
            "pending": pending[key],
            "changes": records,
            "won": sum(v > 0 for v in values),
            "lost": sum(v < 0 for v in values),
            "mean": mean(values) if values else None,
            "passed": len(values) >= 30 and mean(values) > 0,
        }
    return result


def failed(group: dict) -> list[str]:
    """主方案必须同时超过三个原退出账户。"""
    candidate = group["joint"]["complete"]["summary"]
    failures = []
    if candidate["closed"] < 30:
        failures.append("笔数")
    for key, label in (("total", "收益"), ("win", "胜率"), ("drawdown", "回撤")):
        control = max(group[k]["original"]["summary"][key] for k in CONTROLS)
        value = candidate[key]
        if value is None or value < control or (key == "total" and value == control):
            failures.append(label)
    if candidate["stress"] <= 0:
        failures.append("加费")
    if candidate["trimmed"] <= 0:
        failures.append("去三笔")
    return failures


def study(root: Path) -> dict:
    """验证原版账户、市场状态、首名来源和全部条件。"""
    ref, tape = frozen(root)
    payload = (root / FILE).read_bytes()
    data = json.loads(payload)
    if (
        data["source"] != REFERENCE
        or hashlib.sha256((root / MODEL).read_bytes()).hexdigest() != data["digest"]
    ):
        raise ValueError("训练来源不符")
    phase, _ = environment(tape.raw)
    if phase.tolist() != data["phase"]:
        raise ValueError("市场阶段不能复现")
    if any(
        set(picks) != set(data["admitted"])
        or any(code not in data["admitted"][d] for d, code in picks.items())
        for picks in data["daily"].values()
    ):
        raise ValueError("首名不在原始入选池")
    windows = {}
    for key, start, end in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < end]
        group = {}
        for name, source in data["daily"].items():
            group[name] = {
                mode: replay(tape, days, source, phase, mode)
                for mode in (MODES if name in CONTROLS else ("original",))
            }
            if name in ("official", "start_rank"):
                baseline = ref["windows"][key][name]
                original = group[name]["original"]
                if any(
                    baseline["summary"][k] != v for k, v in original["summary"].items()
                ) or any(original[k] != baseline[k] for k in ("week", "month")):
                    raise ValueError("未复现原始账户")
        changes = paired(tape, days, data["admitted"], phase)
        windows[key] = {"group": group, "paired": changes, "failed": failed(group)}
        print(
            key,
            failed(group),
            [(k, len(v["changes"]), v["mean"]) for k, v in changes.items()],
            flush=True,
        )
    return {"input": hashlib.sha256(payload).hexdigest(), "windows": windows}


if __name__ == "__main__":
    save(
        DATA / RESULT,
        json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
