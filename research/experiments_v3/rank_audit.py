"""实验 51。固定所有入围条件，用同池等概率单选检验量价首名的贡献。"""
from functools import lru_cache
import json
from pathlib import Path
from statistics import mean, median

import numpy as np

from anticipate import Tape
from balanced_rank import ranking_sample
from flow_drawdown import COMPARISON
from personal_audit import frozen
from regime_audit import monthly
from regime_study import PERIODS
from short_flow import PARENT_LEDGER
from speed_train import DATA, END, RULES
from weak_sector import QUARTERS, checks
from youzi_quant.services.short_portfolio import replay, statistics

SEED = 20261220
TRIALS = 1000


def draw(pools: dict[str, dict], count: int = TRIALS) -> dict[str, list]:
    """在读取结果前抽取，同一日期在不同窗口、不同费用下复用相同选择。"""
    rng = np.random.Generator(np.random.PCG64(SEED))
    samples = {}
    for day, pool in sorted(pools.items()):
        if not pool:
            raise ValueError("信号日无候选")
        orders = [[pool[code]] for code in sorted(pool)]
        samples[day] = [orders[i] for i in rng.integers(len(orders), size=count)]
    return samples


def prepare(root: Path) -> tuple[Tape, dict, dict, dict]:
    """按季度当时能获得的评分复原入围池，核对首名、股数范围和信号价格。"""
    raw, ids, _, labels, folds, scores, picks = ranking_sample(root)
    checks(folds)
    tape = Tape(raw)
    t, c = raw["t"][ids], raw["c"][ids]
    test = np.flatnonzero(raw["days"][t] >= QUARTERS[0])
    chosen = test[scores[:, 1] > 0]
    pools, outcomes = {}, {}
    for i in chosen:
        day, code = str(raw["days"][t[i]]), str(raw["codes"][c[i]])
        pool = pools.setdefault(day, {})
        if code in pool or raw["status"][t[i], c[i]] != 1:
            raise ValueError("入围股票重复或交易状态异常")
        price = int(raw["close"][t[i], c[i]]) / 100
        pool[code] = dict(day=day, code=code, risk=3, price=price)
        outcomes[day, code] = int(labels["known"][i]), float(labels["growth"][i])
    if len(pools) != 839 or picks.keys() != pools.keys() or len(outcomes) != 17889:
        raise ValueError("入围池范围不符")
    for day, (pick,) in picks.items():
        order = pools[day][pick["code"]]
        if pick["size"] != len(pools[day]) or any(order[k] != pick[k] for k in order):
            raise ValueError("首名或候选数不符")
    return tape, pools, picks, independent(tape, pools, outcomes)


def independent(tape: Tape, pools: dict, outcomes: dict) -> dict:
    """用独立账户还原实际净变动，不能将训练时截断的对数标签直接反推为损失。"""
    days = tape.raw["days"].tolist()
    results = {}
    for (day, code), (known, growth) in outcomes.items():
        if known == len(days) and np.isnan(growth):
            results[day, code] = (known, None)
            continue
        i = tape.days[day]
        if not i < known < len(days) or not np.isfinite(growth):
            raise ValueError("标签日期异常")
        run = replay({day: [pools[day][code]]}, False, days[i:known+1], tape, 5, account=RULES)
        trades = run["trades"]
        exit_day = tape.days[trades[0]["exit"]] if trades else i + 1
        ratio = run["ledger"][-1]["nav"] / run["ledger"][0]["before"]
        if run["remaining"] or exit_day != known or abs(max(-100., 100 * np.log(ratio)) - growth) > 1e-10:
            raise ValueError("独立账户未复现原退出日或标签")
        results[day, code] = known, 100 * (ratio - 1)
    return results


def paired(pools: dict, picks: dict, outcomes: dict, cutoff: int) -> dict:
    """对每个可比较日等权，不让候选数量多的日期支配均值。"""
    single = pending = 0
    deltas = []
    for day, pool in pools.items():
        if len(pool) < 2:
            single += 1
            continue
        rows = {code: outcomes[day, code] for code in pool}
        if any(known > cutoff for known, _ in rows.values()):
            pending += 1
            continue
        if any(rate is None or not np.isfinite(rate) for _, rate in rows.values()):
            raise ValueError("已知事件缺少收益")
        rates = {code: rate for code, (_, rate) in rows.items()}
        deltas.append(rates[picks[day][0]["code"]] - mean(rates.values()))
    wins = sum(x > 1e-10 for x in deltas)
    losses = sum(x < -1e-10 for x in deltas)
    return dict(days=len(pools), single=single, pending=pending, compared=len(deltas),
                better=wins, worse=losses, equal=len(deltas) - wins - losses,
                mean=mean(deltas) if deltas else None, median=median(deltas) if deltas else None)


def account(days: list[str], tape: Tape, orders: dict, stress: bool, ref: dict | None = None) -> dict:
    """使用原撮合器从头重放，包含未成交和持仓挡住的信号。"""
    run = replay(orders, stress, days, tape, 5, account=RULES)
    if ref is not None and run != ref:
        raise ValueError("原策略逐日账本未复现")
    summary = statistics(run["ledger"], run["trades"])
    month = monthly(run["ledger"])
    if summary["win"] is None:
        raise ValueError("存在未平仓路径，不能计算胜率分位")
    return {k: summary[k] for k in ("total", "win", "drawdown", "closed")} | {
        "months": month["periods"], "hits": month["hits"], "positive": month["positive"],
        "month_median": month["median"], "worst_month": month["worst"]
    }


def comparison(base: dict, samples: list[dict]) -> dict:
    """严格超过才计入胜出次数。各指标分位数并非同一条交易路径。"""
    based = np.array([item["total"] for item in samples])
    percentiles = {key: np.percentile([r[key] for r in samples], [5, 50, 95]).tolist() for key in base}
    return dict(flow=base, random=percentiles, ahead=int((base["total"] > based).sum()),
                equal=int((base["total"] == based).sum()))


def failures(rows: dict) -> list[str]:
    """2026 年重启诊断不参与是否通过的判定。"""
    result = []
    for start, _ in PERIODS:
        for fee in ("standard", "stress"):
            item = rows[start][fee]
            if item["flow"]["total"] <= 0 or item["ahead"] < 950:
                result.append(f"{start}-{fee}")
        delta = rows[start]["paired"]["mean"]
        if delta is None or delta <= 0:
            result.append(f"{start}-paired")
    return result


def study(root: Path) -> dict:
    """只输出脱敏统计，不保存个股行情、随机委托或账户明细。"""
    tape, pools, picks, outcomes = prepare(root)
    # 行情来自只读冻结输入，按日期和代码缓存，账户资金独立撮合。
    tape.get = lru_cache(maxsize=150000)(tape.get)
    draws = draw(pools)
    ledger = frozen(root, PARENT_LEDGER)
    reference = {(r["start"][:4], r["stress"]): runs[0]
                 for r, runs in zip(ledger["results"], ledger["records"], strict=True) if r["key"] == "flow"}
    annual = frozen(root, COMPARISON)["records"]["flow"][END[:4]]
    rows = {}
    for start, stop in (*PERIODS, (END[:4], "2027")):
        days = [day for day in tape.raw["days"].tolist() if start <= day < stop]
        subset = {d: pools[d] for d in days if d in pools}
        record = rows[start] = {"paired": paired(subset, picks, outcomes, tape.days[days[-1]])}
        for fee, high in (("standard", False), ("stress", True)):
            ref = annual[int(high)] if start == END[:4] else reference[start, high]
            base = account(days, tape, picks, high, ref)
            controls = [account(days, tape, {d: draws[d][i] for d in subset}, high) for i in range(TRIALS)]
            record[fee] = comparison(base, controls)
    return dict(revision="rank-audit-51", end=END, seed=SEED, trials=TRIALS,
                segments=rows, failed=failures(rows))


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
