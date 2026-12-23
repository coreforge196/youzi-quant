"""按同一首名的成交信号分解两条单仓账户的净值比。"""

import json
from math import isclose, prod
from pathlib import Path

from desk_replay import replay_desk
from golden_study import frozen, orders
from ma520_daily_hold_study import REPORT, load_scores, reviewer
from ma520_review_study import PERIODS, RESULT
from ma520_train import DATA, digest, save

OUTPUT = "ma520-daily-hold-attribution-v1.json"


def segments(run: dict, plan: dict) -> dict:
    """单仓每次进出用账户整体权益计算，未平仓使用末日扣费估值。"""
    ledger = run["ledger"]
    trades = {t["entry"]: t for t in run["trades"]}
    rates = {}
    nav = {r["day"]: r["nav"] for r in ledger}
    for i, r in enumerate(ledger):
        if not r["bought"]:
            continue
        signal = ledger[i - 1]["day"]
        code = plan[signal][0]["code"]
        trade = trades.get(r["day"])
        if trade and (trade["signal"], trade["code"]) != (signal, code):
            raise ValueError("交易信号与资金记录不符")
        end = trade["exit"] if trade else None
        rates[signal, code] = (end, nav[end or ledger[-1]["day"]] / r["before"])
    if len(rates) != len(trades) + run["remaining"] or not isclose(
        prod(v for _, v in rates.values()), ledger[-1]["nav"] / ledger[0]["before"]
    ):
        raise ValueError("分笔复利未对平")
    return rates


def split(base: dict, adjusted: dict, plan: dict) -> dict:
    """同一信号按退出日匹配，任一侧未结计入期末持仓项。"""
    old, new = segments(base, plan), segments(adjusted, plan)
    records = []
    for key in sorted(old.keys() | new.keys()):
        a, x = old.get(key, (None, 1.0))
        b, y = new.get(key, (None, 1.0))
        if (key in old and a is None) or (key in new and b is None):
            kind = "open"
        elif key not in old:
            kind = "added"
        elif key not in new:
            kind = "removed"
        elif a == b:
            kind = "same"
        else:
            kind = "changed"
        records.append(
            {
                "signal": key[0],
                "code": key[1],
                "original": a,
                "adjusted": b,
                "kind": kind,
                "ratio": y / x,
            }
        )
    summary = {}
    for kind in ("same", "changed", "added", "removed", "open"):
        ratios = [r["ratio"] for r in records if r["kind"] == kind]
        summary[kind] = {
            "count": len(ratios),
            "ratio": prod(ratios),
            "better": sum(v > 1 for v in ratios),
        }
    final = adjusted["ledger"][-1]["nav"] / base["ledger"][-1]["nav"]
    if not isclose(final, prod(r["ratio"] for r in summary.values())):
        raise ValueError("两账户期末比值未对平")
    return {"ratio": final, "summary": summary, "records": records}


def study(root: Path) -> dict:
    """复核原预设分段和最近一年，逐次对齐已存净收益。"""
    _, tape = frozen(root)
    calendar = tape.raw["days"].tolist()
    reference = json.loads((root / REPORT).read_bytes())
    picks = json.loads((root / RESULT).read_bytes())["plans"]["official"]
    plan = orders(tape, picks)
    fn = reviewer(load_scores(root, tape), "shorten")
    recent = reference["years"]["recent"]
    periods = {
        key: [d for d in calendar if start <= d < end] for key, start, end in PERIODS
    }
    periods["last"] = [
        d
        for d in calendar
        if recent["official"]["start"] <= d <= recent["official"]["end"]
    ]
    result = {}
    for k, days in periods.items():
        runs = []
        for name, decision in (("official", None), ("official.shorten", fn)):
            run = replay_desk(days, plan, tape, record_actions=True, on_close=decision)
            ledger = run["ledger"]
            expected = (
                recent[name]["total"]
                if k == "last"
                else reference["windows"][k][name]["summary"]["total"]
            )
            if not isclose(
                100 * (ledger[-1]["nav"] / ledger[0]["before"] - 1), expected
            ):
                raise ValueError("原资金曲线不符")
            runs.append(run)
        result[k] = split(*runs, plan)
    return {"source": digest(root / REPORT), "periods": result}


if __name__ == "__main__":
    save(DATA / OUTPUT, json.dumps(study(DATA), indent=2, allow_nan=False).encode())
