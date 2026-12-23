"""实验 27～28。以原先首名为对照，区分市场过滤、盈利过滤与同日重排。"""
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from entry_exit import END, save
from loss_audit import SOURCE, verify_trade
from loss_train import RISK_FILE
from net_growth_study import metrics
from regime_train import INPUT_HASH, MODEL_FILE, SPEED_HASH, candidates, environment
from speed_study import evaluate
from speed_train import COLUMNS, DATA, FILE, RULES, dataset, inputs
from youzi_quant.services.short_portfolio import replay

CONTROLS = ("wide", "adjusted", "growth")
PERIODS = (("2017", "2024"), ("2024", "9999"))


def filters(market: np.ndarray, score: float, rate: float) -> dict[str, bool]:
    """延续样本不足时不允许通过延续条件。边界值不放行。"""
    trend = bool(market[0] > 0.5)
    follow = bool(market[1] > 0)
    gate = bool(score > rate)
    return dict(trend_only=trend, follow_only=follow, market=trend and follow,
                gate=gate, both=trend and follow and gate)


def leaders(old: np.ndarray, loss: np.ndarray, profit: np.ndarray,
            amount: np.ndarray, stock: np.ndarray) -> tuple[int, int] | None:
    """同一正增长池内复现原首名，并按新盈利分排序。"""
    pool = np.flatnonzero(old[:, 1] > 0)
    if not pool.size:
        return None
    adjusted = old[pool, 0] - 0.5 * loss[pool]
    tie = stock[pool], -amount[pool]
    base = np.lexsort((*tie, -old[pool, 1], -adjusted))
    new = np.lexsort((*tie, -adjusted, -profit[pool]))
    return int(pool[base[0]]), int(pool[new[0]])


def decisions(raw: dict, prior: dict, ids: np.ndarray, x: np.ndarray,
              old: np.ndarray, loss: np.ndarray, market: np.ndarray,
              scores: np.ndarray, rates: np.ndarray) -> tuple[dict, dict]:
    """输入只有当日特征、旧名单与滚动预测，不传入实际成交或收益。"""
    plans = {k: prior[k] for k in CONTROLS}
    plans.update({key: {} for key in ("trend_only", "follow_only", "market", "gate", "both", "rerank")})
    times, stocks = raw["t"][ids], raw["c"][ids]
    codes = raw["codes"][stocks]
    lookup = {(str(raw["days"][t]), str(codes[j])): j for j, t in enumerate(times)}
    if len(lookup) != len(ids):
        raise ValueError("同日代码重复")
    amount = x[:, COLUMNS.index("amount")]
    for t in np.unique(times):
        day = str(raw["days"][t])
        if day < "2017":
            continue
        left, right = np.searchsorted(times, [t, t + 1])
        s = slice(left, right)
        pair = leaders(old[s], loss[s], scores[s], amount[s], codes[s])
        if pair is None:
            continue
        first, other = (left + pos for pos in pair)
        if day not in prior["wide"] or prior["wide"][day][0]["code"] != codes[first]:
            raise ValueError(f"{day} 首名未复现")
        for key, passed in filters(market[t], scores[first], rates[first]).items():
            if passed:
                plans[key][day] = prior["wide"][day]
        plans["rerank"][day] = [dict(day=day, code=str(codes[other]), risk=3,
                                      price=int(raw["close"][t, stocks[other]]) / 100,
                                      score=float(scores[other]), growth=float(old[other, 1]))]
    if plans["rerank"].keys() != prior["wide"].keys():
        raise ValueError("重排改变了信号日期")
    return plans, lookup


def diagnostics(raw: dict, times: np.ndarray, labels: dict, scores: np.ndarray,
                rates: np.ndarray, market: np.ndarray, picks: dict, lookup: dict) -> dict:
    """按结局实际可见日截断。独立事件均值包含未买入的零收益。"""
    output = {}
    for start, end in PERIODS:
        begin, stop = np.searchsorted(raw["days"], [start, end])
        valid = (times >= begin) & (times < stop) & (labels["known"] < stop)
        target = labels["growth"][valid] > 0
        if not valid.any() or not np.isfinite(labels["growth"][valid]).all():
            raise ValueError("诊断标签缺失")
        bins = {}
        for day, orders in picks.items():
            if not start <= day < end:
                continue
            j = lookup[day, orders[0]["code"]]
            above, follow = market[times[j], :2]
            tag = "".join("?" if not np.isfinite(a) else str(int(a > b))
                          for a, b in ((above, 0.5), (follow, 0)))
            bins.setdefault(tag, []).append(j)
        groups = {}
        for tag, rows in sorted(bins.items()):
            mask = np.asarray(rows)[valid[rows]]
            stages = labels["stage"][mask]
            growth = labels["growth"][mask]
            if np.any(growth <= -100):
                raise ValueError("收益曾截断，需从原始账本单独回放")
            groups[tag] = dict(signals=len(rows), known=len(mask), filled=int((stages > 0).sum()),
                               kept=int((stages == 3).sum()),
                               mean=float(np.expm1(growth / 100).mean() * 100) if len(mask) else None)
        output[start] = dict(n=len(target), groups=groups,
                             brier=float(np.mean((scores[valid] - target) ** 2)),
                             base=float(np.mean((rates[valid] - target) ** 2)))
    return output


def verdict(rows: list, stats: dict, key: str) -> dict:
    """记录所有未达到的条件，不能根据最终收益事后更换主组。"""
    failed = {}
    for start, _ in PERIODS:
        group = {(r["key"], r["stress"]): r for r in rows if r["start"].startswith(start)}
        row, base = group[key, False], group["wide", False]
        tests = {
            "trades": row["closed"] >= 40,
            "net": row["total"] > 0,
            "excess": row["total"] > base["total"],
            "drawdown": row["drawdown"] >= -30,
            "stress": min(group[key, True]["paths"]) > 0,
            "acceleration": row["closed"] > 0 and base["closed"] > 0
            and row["acceleration"]["won"] * base["closed"] >= base["acceleration"]["won"] * row["closed"],
        }
        if start == "2024":
            tests["latest"] = row["years"]["2026"] > 0
        if key in ("gate", "both", "rerank"):
            tests["brier"] = stats[start]["brier"] < stats[start]["base"]
        failed[start] = [reason for reason, passed in tests.items() if not passed]
    return dict(qualified=not any(failed.values()), failed=failed)


def audit(tape: Tape, prior: dict, plans: dict, rows: list, records: list) -> tuple[int, dict]:
    """逐笔重算标准费用净值。剔除大额盈利信号后从空仓重新撮合。"""
    original = {(r["start"], r["key"], r["stress"]): runs
                for r, runs in zip(prior["results"], prior["records"], strict=True)}
    checked, sensitivity = 0, {}
    for row, runs in zip(rows, records, strict=True):
        key, start = row["key"], row["start"]
        if key in CONTROLS and runs != original[start, key, row["stress"]]:
            raise ValueError("原账户轨迹发生变化")
        if row["stress"]:
            continue
        trades = runs[0]["trades"]
        cash = 40000.
        last = ""
        for trade in trades:
            if trade["entry"] <= last:
                raise ValueError("账户重叠持仓")
            cash = verify_trade(tape, plans[key], trade, cash)
            last = trade["exit"]
            checked += 1
        if abs(cash + runs[0]["floating"] - row["balance"]) > 0.01:
            raise ValueError("资产核对失败")
        ordered = sorted((t for t in trades if t["profit"] > 0), key=lambda t: -t["profit"])
        days = [str(d) for d in tape.raw["days"] if start <= d <= row["end"]]
        totals = []
        for n in (1, 3):
            skip = {t["signal"] for t in ordered[:n]}
            picks = {d: orders for d, orders in plans[key].items() if d not in skip}
            run = replay(picks, False, days, tape, 5, account=RULES)
            totals.append(metrics(run)["total"])
        sensitivity.setdefault(start[:4], {})[key] = totals
    return checked, sensitivity


def study(root: Path) -> dict:
    """从冻结模型及旧账本生成新账本，无任何交易接口调用。"""
    payload = gzip.decompress((root / "training-history" / f"{END}-{SOURCE}.json.gz").read_bytes())
    if hashlib.sha256(payload).hexdigest() != SOURCE:
        raise ValueError("实验 26 账本摘要错误")
    prior = json.loads(payload)
    for name, digest in (("anticipate-19.npz", INPUT_HASH), (FILE, SPEED_HASH), (RISK_FILE, prior["model"])):
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"{name} 与冻结文件不匹配")
    raw = dataset(root)
    ids, x = inputs(raw)
    selected = candidates(raw, ids, x)
    market = environment(raw)
    with np.load(root / MODEL_FILE, allow_pickle=False) as model:
        np.testing.assert_equal(selected, model["rows"])
        np.testing.assert_equal(market, model["series"])
        folds = json.loads(str(model["folds"]))
        if str(model["source"]) != SPEED_HASH or any(f["last"] >= f["start"] for f in folds):
            raise ValueError("滚动模型或退出时间未通过核对")
        scores, rates = model["scores"], model["rates"]
    with np.load(root / FILE, allow_pickle=False) as speed, np.load(root / RISK_FILE, allow_pickle=False) as risk:
        np.testing.assert_equal(ids, speed["ids"])
        old, loss = speed["scores"][selected], risk["scores"][selected]
        labels = {key: speed[key][selected] for key in ("known", "stage", "growth")}
    ids = ids[selected]
    times = raw["t"][ids]
    for arr in (scores, rates, old, loss):
        if not np.isfinite(arr[raw["days"][times] >= "2017"]).all():
            raise ValueError("模型预测缺失")
    plans, lookup = decisions(raw, prior["plans"], ids, x[selected], old, loss, market, scores, rates)
    stats = diagnostics(raw, times, labels, scores, rates, market, plans["wide"], lookup)
    tape = Tape(raw)
    rows, records = evaluate(plans, lookup, tape, labels, prior)
    count, sensitivity = audit(tape, prior, plans, rows, records)
    tests = {key: verdict(rows, stats, key) for key in plans if key not in CONTROLS}
    return dict(revision="regime-27-28", end=END, source=SOURCE, checked=count, statistics=stats,
                model=hashlib.sha256((root / MODEL_FILE).read_bytes()).hexdigest(),
                qualified={key: tests[key]["qualified"] for key in ("market", "gate")},
                tests=tests, sensitivity=sensitivity, records=records, results=rows, plans=plans)


if __name__ == "__main__":
    save(study(DATA), DATA)
