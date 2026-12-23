"""实验 48。冻结原量价首名，仅对照次日不低开及确认后的买入成本压力。"""
import hashlib
import json
from pathlib import Path
from statistics import median

import numpy as np

from anticipate import Tape
from flow_comparison import FULL_YEARS, sources
from flow_drawdown import COMPARISON
from personal_audit import frozen, reconcile
from regime_study import PERIODS
from regime_train import INPUT_HASH
from short_flow import PARENT_LEDGER
from speed_train import DATA, END, RULES
from youzi_quant.services.short_portfolio import available, replay, statistics

TICKS = (0, 1, 2)


def entry(reference: float, bar: tuple | None, support: bool, ticks: int) -> tuple[tuple | None, str]:
    """核验真实开盘后才计成本压力，低开判断不看加价。所有边界比较以分为单位。"""
    if not available(bar, RULES.price_band) or not RULES.accepts(reference, bar):
        return None, "restricted"
    opened = round(bar[0] * 100)
    if support and opened < round(reference * 100):
        return None, "lower"
    adjusted = ((opened + ticks) / 100, *bar[1:])
    if not available(adjusted, RULES.price_band) or not RULES.accepts(reference, adjusted):
        return None, "premium"
    return adjusted, "bought"


class OpeningTape(Tape):
    """在原单仓引擎内以信号日区分同股的不同委托，避免新委托的加价污染旧仓卖出。"""

    def __init__(self, raw: dict, support: bool, ticks: int):
        super().__init__(raw)
        if ticks not in TICKS or not RULES.single_full or RULES.limit != 101:
            raise ValueError("只允许已登记的单仓限价及压力档")
        self.support = support
        self.ticks = ticks

    def get(self, key: tuple) -> tuple | None:
        day, (signal, code) = key
        bar = super().get((day, code))
        if self.days[day] != self.days[signal] + 1:
            return bar
        reference = super().get((signal, code))[1]
        return entry(reference, bar, self.support, self.ticks)[0]


def coverage(days: list[str], orders: dict, tape: OpeningTape, run: dict) -> dict:
    """从标准账户逐笔还原占仓和未成交原因，卖出日开盘不能复用资金。"""
    closed = {t["signal"]: t for t in run["trades"]}
    counts = dict(bought=0, blocked=0, restricted=0, lower=0, premium=0, pending=int(days[-1] in orders))
    occupied_until = ""
    for i, signal in enumerate(days[:-1]):
        if signal not in orders:
            continue
        day = days[i + 1]
        if day <= occupied_until:
            counts["blocked"] += 1
            continue
        order, = orders[signal]
        code = order["code"][1]
        bar = Tape.get(tape, (day, code))
        _, reason = entry(order["price"], bar, tape.support, tape.ticks)
        ceiling = round(order["price"] * 100) * RULES.limit // 100
        if run["ledger"][i + 1]["before"] < ceiling * 1.0008:
            reason = "restricted"
        counts[reason] += 1
        if reason == "bought":
            if signal in closed:
                trade = closed[signal]
                if trade["entry"] != day or trade["code"] != order["code"]:
                    raise ValueError("成交日期或首名不符")
                occupied_until = trade["exit"]
            else:
                occupied_until = days[-1]
    bought = len(closed) + run["remaining"]
    if (sum(counts.values()) != len(orders) or counts["bought"] != bought
            or bought + run["skipped"] + counts["pending"] != len(orders)):
        raise ValueError("买入和跳过原因未与账户对平")
    return dict(signals=len(orders), **counts)


def path(days: list[str], orders: dict, tape: OpeningTape, reference: list | None = None) -> dict:
    """原引擎重放两档费用，逐笔重建净值，按该组盈利金额删除三笔信号再重放。"""
    def run_once(picks: dict, high: bool) -> dict:
        run = replay(picks, high, days, tape, 5, account=RULES)
        reconcile(days, picks, dict.fromkeys(picks, 5), tape, high, run)
        return run

    normal, stress = run_once(orders, False), run_once(orders, True)
    if reference is not None:
        for run, expected in zip((normal, stress), reference, strict=True):
            trades = [dict(t, code=t["code"][1]) for t in run["trades"]]
            if dict(run, trades=trades) != expected:
                raise ValueError("原版账户未与冻结账本逐日对齐")
    best = sorted((t for t in normal["trades"] if t["profit"] > 0), key=lambda t: -t["profit"])
    removed = {t["signal"] for t in best[:3]}
    trimmed = run_once({d: rows for d, rows in orders.items() if d not in removed}, False)
    base = statistics(normal["ledger"], normal["trades"])
    return dict(total=base["total"], stress=statistics(stress["ledger"], stress["trades"])["total"],
                trimmed=statistics(trimmed["ledger"], trimmed["trades"])["total"], removed=len(removed),
                closed=base["closed"], win=base["win"], drawdown=base["drawdown"],
                remaining=normal["remaining"], **coverage(days, orders, tape, normal))


def failures(base: dict, result: dict) -> list[str]:
    """各项均按未舍入数值比较，不用高收益抵消回撤或样本量限制。"""
    checks = {
        "标准净收益": result["total"] > max(0., base["total"]),
        "压力净收益": result["stress"] > max(0., base["stress"]),
        "胜率": result["win"] is not None and result["win"] >= base["win"],
        "最大回撤": result["drawdown"] >= base["drawdown"],
        "平仓数": result["closed"] >= 40,
        "去三笔": result["trimmed"] > 0,
    }
    return [label for label, passed in checks.items() if not passed]


def study(root: Path) -> dict:
    """只读取实验 19 日线和原首名账本，复核分段与全部独立年度，输出脱敏汇总。"""
    filename = root / "anticipate-19.npz"
    with filename.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != INPUT_HASH:
            raise ValueError("行情摘要不匹配")
    with np.load(filename, allow_pickle=False) as archive:
        raw = {k: archive[k] for k in ("days", "codes", "opening", "close", "amount", "prev", "status")}
    days = raw["days"].tolist()
    if days[-1] != END or days != sorted(set(days)):
        raise ValueError("交易日历不一致")
    history = frozen(root, COMPARISON)
    if history["revision"] != "flow-comparison-41" or history["end"] != END:
        raise ValueError("原版账户版本不符")
    _, _, references = sources(root)
    picks = frozen(root, PARENT_LEDGER)["plans"]["flow"]
    original = Tape(raw)
    orders = {}
    for signal, (order,) in picks.items():
        code = order["code"]
        if order["day"] != signal or original.get((signal, code))[1] != order["price"]:
            raise ValueError("首名信号与冻结行情不一致")
        orders[signal] = [dict(order, code=(signal, code))]

    tapes = {f"{key}_{ticks}": OpeningTape(raw, key == "support", ticks)
             for ticks in TICKS for key in ("base", "support")}

    def compare(window: list[str], reference: list, prior: dict) -> dict:
        selected = {day: orders[day] for day in window if day in orders}
        rows = {}
        for key, tape in tapes.items():
            rows[key] = path(window, selected, tape, reference if key == "base_0" else None)
        if any(rows["base_0"][k] != prior[k] for k in ("total", "stress", "win", "closed", "drawdown")):
            raise ValueError("原版聚合统计与实验 41 不符")
        return rows

    segments = {}
    for start, stop in PERIODS:
        window = [d for d in days if start <= d < stop]
        prior = history["segments"][start]["flow"]
        segments[start] = compare(window, references[start, "flow"][0], prior)
        if segments[start]["base_0"]["trimmed"] != prior["trimmed"]:
            raise ValueError("原版去三笔净收益不符")
    annual = {}
    for year in (*FULL_YEARS, END[:4]):
        window = [d for d in days if d.startswith(year)]
        annual[year] = compare(window, history["records"]["flow"][year], history["annual"]["flow"][year])
    medians = {key: median(annual[y][key]["total"] for y in FULL_YEARS) for key in tapes}
    failed = {}
    for ticks in TICKS:
        key, base = f"support_{ticks}", f"base_{ticks}"
        failed[key] = {start: failures(rows[base], rows[key]) for start, rows in segments.items()}
        failed[key]["median"] = medians[key] < medians[base]
    passed = all(not any(checks.values()) for checks in failed.values())
    return dict(revision="opening-48", end=END, segments=segments, annual=annual,
                median=medians, failed=failed, passed=passed)


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
