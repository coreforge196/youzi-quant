"""实验 59。冻结量价正式池与原次序，只在信号日收盘核对强势蓄势条件。"""
from collections import defaultdict
from collections.abc import Iterator
import json
from pathlib import Path
from statistics import median

import numpy as np

from anticipate import Tape
from desk_replay import replay_desk, summarize
from exit_check import acceleration
from flow_drawdown import DATA, END, PARENT_LEDGER, WINDOWS, frozen
from leader_features import load_snapshots
from rank_coverage import rankings
from youzi_quant.services.flow_strength import measure

PRIMARY = "strong"


def eligible(events: list[dict], picks: dict) -> dict[str, list[str]]:
    """只取原入围日期、代码及排名。成交和标签字段不得参与筛选。"""
    ranked = defaultdict(list)
    for row in events:
        rank = row["ranks"]["flow"]
        if rank > 0:
            ranked[row["day"]].append((rank, row["code"]))
    if ranked.keys() != picks.keys():
        raise ValueError("原正式入围日期有变化")
    pools = {}
    for day, rows in sorted(ranked.items()):
        order, = picks[day]
        ranks, codes = zip(*sorted(rows), strict=True)
        if (list(ranks) != list(range(1, order["size"] + 1)) or len(set(codes)) != len(codes)
                or codes[0] != order["code"]):
            raise ValueError("入围数、排序或原首名不符")
        pools[day] = list(codes)
    return pools


def evidence_by_day(tape: Tape, pools: dict, snapshots: np.ndarray,
                    mapping: np.ndarray) -> Iterator[tuple[str, list[str], list[dict]]]:
    """逐日只传入当日及此前 19 个交易日和严格早于信号日的行业。"""
    if not np.all(snapshots[1:] > snapshots[:-1]) or len(snapshots) != len(mapping):
        raise ValueError("行业快照未严格排序或数量不一致")
    raw = tape.raw
    for day, codes in pools.items():
        t = tape.days[day]
        slot = np.searchsorted(snapshots, day, side="left") - 1
        if t < 19 or slot < 0:
            raise ValueError("历史行业或量价窗口不足")
        window = slice(t - 19, t + 1)
        bars = {key: raw[key][window] for key in ("close", "prev", "amount")}
        bars["valid"] = raw["status"][window] == 1
        indices = np.array([tape.codes[code] for code in codes])
        if not bars["valid"][-1, indices].all():
            raise ValueError("原正式入围交易状态异常")
        yield day, codes, measure(bars, mapping[slot], indices)


def screen(tape: Tape, pools: dict, snapshots: np.ndarray, mapping: np.ndarray) -> tuple[dict, dict]:
    """按原量价顺序取各组首名。"""
    plans = {"flow": {}, "gate": {}, PRIMARY: {}}
    daily = {}
    raw = tape.raw
    for day, codes, evidence in evidence_by_day(tape, pools, snapshots, mapping):
        t = tape.days[day]
        matched = [code for code, item in zip(codes, evidence, strict=True) if item["matched"]]
        daily[day] = len(matched)
        picks = {"flow": codes[0]}
        if matched:
            picks[PRIMARY] = matched[0]
            if codes[0] == matched[0]:
                picks["gate"] = codes[0]
        for key, code in picks.items():
            price = int(raw["close"][t, tape.codes[code]]) / 100
            plans[key][day] = [dict(day=day, code=code, price=price, risk=3)]
    return plans, daily


def account(days: list[str], orders: dict, tape: Tape) -> dict:
    """从空仓独立重跑双档与去三笔。加速只检查持有时的收盘，开盘退出当天不计。"""
    picks = {d: orders[d] for d in days if d in orders}
    normal = replay_desk(days, picks, tape)
    stress = replay_desk(days, picks, tape, True)
    winners = sorted((t for t in normal["trades"] if t["profit"] > 0), key=lambda r: -r["profit"])
    removed = {r["signal"] for r in winners[:3]}
    rest = {d: rows for d, rows in picks.items() if d not in removed}
    trimmed = replay_desk(days, rest, tape)
    result = dict(signals=len(picks), pending=int(days[-1] in picks), removed=len(removed))
    for name, run, plan in (("standard", normal, picks), ("stress", stress, picks), ("trimmed", trimmed, rest)):
        row = summarize(run)
        bought = row["closed"] + row["remaining"]
        if bought + run["skipped"] + int(days[-1] in plan) != len(plan):
            raise ValueError("信号日与交易数未对平")
        won = acceleration(tape, run["trades"])["won"] if row["closed"] else 0
        result[name] = dict(row, occupied=run["occupied"], bought=bought, missed=run["skipped"] - run["occupied"],
                            accelerated=won, rate=100 * won / row["closed"] if row["closed"] else None)
    return result


def failures(chosen: dict, original: dict) -> list[str]:
    """严格按登记比较，不在看到结果后放宽小样本限制。"""
    cur, base = chosen["standard"], original["standard"]
    tests = {key: chosen[key]["total"] > max(0, original[key]["total"])
             for key in ("standard", "stress", "trimmed")}
    tests.update(closed=cur["closed"] >= 40, win=cur["win"] is not None and cur["win"] >= max(60, base["win"]),
                 drawdown=cur["drawdown"] >= base["drawdown"],
                 accelerated=cur["closed"] > 0
                 and cur["accelerated"] * base["closed"] >= base["accelerated"] * cur["closed"])
    return [name for name, ok in tests.items() if not ok]


def study(root: Path) -> dict:
    """先复现原完整排名，再载入成交矩阵，避免同时保留两套全量行情。"""
    prior = frozen(root, PARENT_LEDGER)
    if (prior["revision"] != "leader-29" or prior["end"] != END or len(prior["folds"]) != 40
            or any(f["last"] >= f["start"] for f in prior["folds"])):
        raise ValueError("冻结模型或季度时界不符")
    events, calendar = rankings(root, prior)
    original = prior["plans"]["flow"]
    pools = eligible(events, original)
    del events, prior
    if len(pools) != 839 or sum(map(len, pools.values())) != 17889:
        raise ValueError("原量价正式入围数不符")
    with np.load(root / "anticipate-19.npz", allow_pickle=False) as raw:
        tape = Tape({k: raw[k] for k in ("days", "codes", "close", "prev", "amount", "status", "opening")})
    np.testing.assert_array_equal(tape.raw["days"], calendar)
    snapshots, mapping = load_snapshots(root / "ashare_pit.duckdb", tape.raw["codes"], END)
    plans, daily = screen(tape, pools, snapshots, mapping)
    if any(any(original[d][0][k] != v for k, v in rows[0].items()) for d, rows in plans["flow"].items()):
        raise ValueError("首名价格或原始信号不符")
    baseline = json.loads(Path(__file__).with_name("desk_55.json").read_bytes())
    if baseline["revision"] != "desk-55" or baseline["end"] != END:
        raise ValueError("原账户版本不符")
    segments = {}
    for start, stop in WINDOWS:
        days = [d for d in calendar.tolist() if start <= d < stop]
        rows = {key: account(days, orders, tape) for key, orders in plans.items()}
        ref = baseline["segments"][start]["desk"]
        for scenario in ("standard", "stress", "trimmed"):
            if any(rows["flow"][scenario][k] != value for k, value in ref[scenario].items()):
                raise ValueError("实验 55 原账户统计未复现")
        counts = [daily[d] for d in days if d in daily]
        coverage = dict(days=len(counts), candidates=sum(len(pools[d]) for d in days if d in pools),
                        matched=sum(counts), empty=counts.count(0), single=counts.count(1),
                        multi=sum(v >= 2 for v in counts), median=median(counts), maximum=max(counts),
                        changed=rows[PRIMARY]["signals"] - rows["gate"]["signals"])
        if coverage["days"] - coverage["empty"] != rows[PRIMARY]["signals"]:
            raise ValueError("强势信号覆盖不符")
        segments[start] = dict(**rows, coverage=coverage, failed=failures(rows[PRIMARY], rows["flow"]))
    return dict(revision="strength-59", end=END, primary=PRIMARY, segments=segments,
                qualified=not any(segments[y]["failed"] for y in ("2017", "2024")),
                last_industry=str(snapshots[-1]), daily=daily)


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
