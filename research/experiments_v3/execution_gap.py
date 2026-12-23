"""实验 53。只核对已平仓的原始交易与当前个人模拟限制，不构造替代收益。"""
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from flow_drawdown import COMPARISON, DATA, END, INPUT_HASH, PARENT_LEDGER, WINDOWS, equal, frozen
from youzi_quant.services.auto_intraday import full_shares
from youzi_quant.services.flow_selection import quarter
from youzi_quant.services.short_portfolio import CASH


def tags(trade: dict, order: dict, tape: Tape, before: float) -> tuple[dict, int, float]:
    """在交易结束后标记差异。全天最高只分组，不能用于推断早盘成交。"""
    code, signal, entry, exit_day = (trade[k] for k in ("code", "signal", "entry", "exit"))
    i, j, k = (tape.days[d] for d in (signal, entry, exit_day))
    if not (i + 1 == j < k and code == order["code"] and signal == order["day"]):
        raise ValueError("首名或成交时序不符")
    idx = tape.codes[code]
    raw = tape.raw
    opening, high, close, prev, status, amount = (
        raw[key][:, idx] for key in ("opening", "high", "close", "prev", "status", "amount")
    )
    ref, price = int(close[i]), int(opening[j])
    ceiling = ref * 101 // 100
    if (status[j] != 1 or prev[j] != ref or ref != round(order["price"] * 100)
            or not 100 <= price <= 1000 or not (ref * 9 + 5) // 10 < price < ceiling
            or high[j] < price or amount[j] <= 0):
        raise ValueError("开盘成交条件不符")
    shares = int(before / (ceiling * 1.0008)) * 100
    if shares <= 0 or shares != trade["shares"]:
        raise ValueError("原账本整手数量不符")
    paper_qty = full_shares(round(before * 100), min(1000, ceiling - 1))
    gap = paper_qty - shares

    at_open = trade["at_open"]
    if at_open and not (trade["trigger"] and entry <= trade["trigger"] < exit_day):
        raise ValueError("卖出未提前触发")
    if not at_open and k - j < (8 if trade["extended"] else 5):
        raise ValueError("到期退出日期错误")
    sale = int(opening[k] if at_open else close[k])
    floor = (int(prev[k]) * (95 if status[k] == 3 else 90) + 50) // 100
    if status[k] in (0, 2) or sale <= floor or amount[k] <= 0:
        raise ValueError("退出日不可卖")
    # 原引擎按逐日价格相对昨收滚动估值。昨收变化不能当成已核实的权益到账。
    value = float(close[j])
    for t in range(j + 1, k + 1):
        if status[t] == 0:
            raise ValueError("持仓行情缺失")
        if status[t] != 2:
            value *= (sale if t == k else int(close[t])) / int(prev[t])
    equal(trade["profit"], shares * (value * .9987 - price * 1.0008) / 100)
    fee = shares * (price * .0008 + value * .0013) / 100
    upper = (int(prev[k]) * 11 + 5) // 10
    surge = high[j] * 100 >= ref * 103
    flags = dict(
        high3=surge, below3=not surge, opening3=price * 100 >= ref * 103,
        cross_quarter=quarter(signal) != quarter(entry), size_diff=gap != 0,
        suspended=np.any(status[j:k + 1] == 2), risk=np.any(status[j:k + 1] == 3),
        discontinuity=np.any(prev[j + 1:k + 1] != close[j:k]),
        exit_open=at_open, exit_close=not at_open,
        open_cap=at_open and sale >= upper, close_cap=not at_open and sale >= upper,
        locked_cap=int(raw["low"][k, idx]) == int(high[k]) == upper,
    )
    return flags, gap, fee


def audit(run: dict, orders: dict, tape: Tape, reference: dict) -> dict:
    """检查原手续费和本金，逐项累加原账本人民币贡献。"""
    ledger = run["ledger"]
    equal(ledger[0]["before"], CASH)
    before = {day["day"]: day["before"] for day in ledger}
    if run["remaining"] or len(run["trades"]) != reference["trades"]["closed"]:
        raise ValueError("交易数量与冻结摘要不同或仍有未平仓")
    groups = {}
    diff = largest = 0
    fees = profit = 0.
    previous = ""
    for trade in run["trades"]:
        if trade["entry"] <= previous:
            raise ValueError("单仓持有期重叠")
        previous = trade["exit"]
        order, = orders[trade["signal"]]
        flags, delta, fee = tags(trade, order, tape, before[trade["entry"]])
        diff += delta
        largest = max(largest, abs(delta))
        profit += trade["profit"]
        fees += fee
        for key, belongs in flags.items():
            row = groups.setdefault(key, dict(count=0, net=0.))
            if belongs:
                row["count"] += 1
                row["net"] += trade["profit"]
    equal(profit, ledger[-1]["nav"] - CASH)
    equal(profit, reference["trades"]["net"])
    equal(fees, run["fees"])
    equal(fees, reference["fees"])
    count = len(run["trades"])
    for left, right in (("high3", "below3"), ("exit_open", "exit_close")):
        if groups[left]["count"] + groups[right]["count"] != count:
            raise ValueError("互斥分组笔数错误")
        equal(groups[left]["net"] + groups[right]["net"], profit)
    for row in groups.values():
        row["net"] = round(row["net"], 2)
    return dict(count=count, net=round(profit, 2), fees=round(fees, 2), quantity_delta=diff,
                largest_delta=largest, groups=groups)


def study(root: Path) -> dict:
    """只读冻结 29 和 41 账本、冻结日线及 46 汇总。不使用任何个人账户数据。"""
    path = root / "anticipate-19.npz"
    with path.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != INPUT_HASH:
            raise ValueError("历史行情摘要错误")
    with np.load(path, allow_pickle=False) as data:
        tape = Tape({key: data[key] for key in (
            "codes", "days", "opening", "high", "low", "close", "prev", "status", "amount"
        )})
    leader = frozen(root, PARENT_LEDGER)
    history = frozen(root, COMPARISON)
    prior = json.loads(Path(__file__).with_name("loss_46.json").read_bytes())
    if (prior["revision"] != "flow-loss-46" or leader["revision"] != "leader-29"
            or history["revision"] != "flow-comparison-41"
            or any(source["end"] != END for source in (prior, leader, history))):
        raise ValueError("证据版本不符")
    runs = {r["start"][:4]: records[0]
            for r, records in zip(leader["results"], leader["records"], strict=True)
            if r["key"] == "flow" and not r["stress"]}
    runs["2026"] = history["records"]["flow"]["2026"][0]
    segments = {}
    for start, stop in WINDOWS:
        days = [d for d in tape.raw["days"] if start <= d < stop]
        if days != [r["day"] for r in runs[start]["ledger"]]:
            raise ValueError("账本日历有误")
        segments[start] = audit(runs[start], leader["plans"]["flow"], tape, prior["segments"][start])
    return dict(revision="execution-gap-53", end=END, segments=segments)


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
