"""实验 26 的逐笔对账与大额盈利剔除诊断。不用于实时排序。"""
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from entry_exit import END
from growth_check import paired
from net_growth_study import metrics
from speed_train import DATA, RULES
from youzi_quant.services.short_portfolio import replay

SOURCE = "4dd7989bb0757c9f4a8d2463b6357dd594c099c1974c066c94abbabebca37a2a"


def verify_trade(tape: Tape, picks: dict, trade: dict, cash: float) -> float:
    """按整分行情和真实退出日重算成交损益，不使用原净值曲线。"""
    raw = tape.raw
    code = trade["code"]
    signal = trade["signal"]
    j = tape.codes[code]
    t = tape.days[signal]
    entry, exit_day = tape.days[trade["entry"]], tape.days[trade["exit"]]
    close = int(raw["close"][t, j])
    opening = int(raw["opening"][entry, j])
    ceiling = close * 101 // 100
    qty = 100 * int(cash / (ceiling * 1.0008))
    if (entry != t + 1 or exit_day <= entry or picks[signal][0]["code"] != code
            or round(picks[signal][0]["price"] * 100) != close or qty != trade["shares"]
            or raw["status"][entry, j] != 1 or raw["prev"][entry, j] != close
            or not (close * 9 + 5) // 10 < opening < ceiling or not 100 <= opening <= 1000):
        raise ValueError("买入时点、价格或数量不一致")
    value = qty * int(raw["close"][entry, j]) / 100
    for i in range(entry + 1, exit_day + 1):
        status = raw["status"][i, j]
        if status == 2:
            if i == exit_day:
                raise ValueError("停牌卖出")
            continue
        if status == 0:
            if i != exit_day or not trade.get("write_off"):
                raise ValueError("异常缺报")
            value = 0
            break
        prev = int(raw["prev"][i, j])
        field = "opening" if i == exit_day and trade["at_open"] else "close"
        price = int(raw[field][i, j])
        if i == exit_day and price <= (prev * (95 if status == 3 else 90) + 50) // 100:
            raise ValueError("跌停卖出")
        value *= price / prev
    pnl = value * 0.9987 - qty * opening / 100 * 1.0008
    if abs(pnl - trade["profit"]) > 0.01:
        raise ValueError("逐笔成本对账失败")
    return cash + pnl


def check(root: Path) -> list:
    payload = gzip.decompress((root / "training-history" / f"{END}-{SOURCE}.json.gz").read_bytes())
    if hashlib.sha256(payload).hexdigest() != SOURCE:
        raise ValueError("实验 26 摘要不匹配")
    report = json.loads(payload)
    with np.load(root / "anticipate-19.npz", allow_pickle=False) as src:
        raw = {key: src[key] for key in ("days", "codes", "close", "opening", "prev", "status", "amount")}
    tape = Tape(raw)
    results = []
    for row, records in zip(report["results"], report["records"], strict=True):
        if row["stress"] or row["key"] not in ("adjusted", "wide"):
            continue
        key = row["key"]
        picks = report["plans"][key]
        days = [str(d) for d in raw["days"] if row["start"] <= d <= row["end"]]
        trades = records[0]["trades"]
        cash = 40000.0
        last = ""
        for trade in trades:
            if trade["entry"] <= last:
                raise ValueError("前笔尚未退出")
            cash = verify_trade(tape, picks, trade, cash)
            last = trade["exit"]
        if abs(cash + records[0]["floating"] - row["balance"]) > 0.01:
            raise ValueError("累计收益对账失败")
        ordered = sorted((t for t in trades if t["profit"] > 0), key=lambda t: -t["profit"])
        paths = {}
        for n in (1, 3, 5):
            skip = {t["signal"] for t in ordered[:n]}
            selected = {d: r for d, r in picks.items() if d not in skip}
            run = metrics(replay(selected, False, days, tape, 5, account=RULES))
            paths[n] = [run["total"], run["drawdown"]]
        baseline = "joint" if key == "adjusted" else "growth"
        # 已有配对工具使用 103% 限价，本轮保持 101%。
        pairs = paired(days, tape, {"joint": picks, "matched": report["plans"][baseline]}, account=RULES)
        results.append(dict(start=row["start"], key=key, closed=len(trades), paths=paths,
                            n=len(pairs["rows"]), mean=pairs["mean"]))
    return results


if __name__ == "__main__":
    print(json.dumps(check(DATA)))
