"""实验 36。对比不同选股模型在单个代码和可比状态内的历史样本支持。"""
from collections import Counter, defaultdict
import hashlib
from pathlib import Path

import numpy as np

from entry_exit import save
from personal_audit import SOURCE, frozen
from personal_exit import POOLS, independent
from regime_study import PERIODS
from regime_train import INPUT_HASH, SPEED_HASH
from short_flow import PARENT_LEDGER
from speed_train import DATA, END, FILE


def coverage(events: list[dict], cutoff: str) -> list[dict]:
    """同股共识仅记一次，模型之间的比较使用各自单独入选的已退出记录。"""
    total = Counter()
    own = defaultdict(Counter)
    peers = defaultdict(Counter)
    for event in events:
        if not event["retained"] or event["exit"] is None or event["exit"] >= cutoff:
            continue
        code, bucket = event["code"], event["bucket"]
        total[code] += 1
        if len(event["models"]) == 1:
            model, = event["models"]
            own[code][model] += 1
            peers[bucket, model][code] += 1
    out = []
    for event in events:
        if event["quarter"] != cutoff:
            continue
        code, bucket = event["code"], event["bucket"]
        other = 0
        for model in POOLS:
            codes = peers[bucket, model]
            if len(codes) - int(code in codes) >= 30 and codes.total() - codes[code] >= 100:
                other += 1
        counts = sorted((own[code][m] for m in POOLS), reverse=True)
        out.append(dict(day=event["day"], code=code, quarter=cutoff, common=len(event["models"]) > 1,
                        events=total[code], second=counts[1], supported=other >= 2))
    return out


def study(root: Path) -> dict:
    """从原首名合并股票日，保留交易占位和当时可用记录的边界。"""
    plans = frozen(root, PARENT_LEDGER)["plans"]
    schedules = frozen(root, SOURCE)["plans"]
    if hashlib.sha256((root / FILE).read_bytes()).hexdigest() != SPEED_HASH:
        raise ValueError("原标签不匹配")
    dates, states = defaultdict(list), {}
    for key in POOLS:
        for d, orders in plans[key].items():
            pair = d, orders[0]["code"]
            bucket = schedules[key][d]["bucket"]
            if states.setdefault(pair, bucket) != bucket:
                raise ValueError("相同股票日出现不同状态")
            dates[pair].append(key)
    pairs = sorted(dates)
    with np.load(root / FILE, allow_pickle=False) as base:
        lookup = {(str(d), str(c)): i for i, (d, c) in enumerate(zip(base["days"], base["codes"], strict=True))
                  if (d, c) in dates}
        rows = np.array([lookup[pair] for pair in pairs])
        labels = base["stage"][rows]
        known = base["known"][rows]
        ids = base["ids"][rows]
    if hashlib.sha256((root / "anticipate-19.npz").read_bytes()).hexdigest() != INPUT_HASH:
        raise ValueError("冻结行情不匹配")
    with np.load(root / "anticipate-19.npz", allow_pickle=False) as source:
        days = source["days"]
        t, c = source["t"][ids], source["c"][ids]
        codes = source["codes"]
        np.testing.assert_equal(days[t], [d for d, _ in pairs])
        np.testing.assert_equal(codes[c], [code for _, code in pairs])
    retained = set(independent(t, c, known, labels != 0, len(codes)))
    events = []
    for j, (d, code) in enumerate(pairs):
        month = 1 + 3 * ((int(d[5:7]) - 1) // 3)
        events.append(dict(day=d, code=code, bucket=states[d, code], models=dates[d, code],
                           quarter=f"{d[:4]}-{month:02}-01", retained=j in retained,
                           exit=str(days[known[j]]) if labels[j] > 0 else None))
    decisions = []
    for start in sorted({e["quarter"] for e in events}):
        decisions.extend(coverage(events, start))
    if len(decisions) != len(pairs):
        raise ValueError("决策数与合并股票日不一致")
    results = {}
    for start, stop in PERIODS:
        rows = [r for r in decisions if start <= r["day"] < stop]
        results[start] = dict(days=len({r["day"] for r in rows}), codes=len({r["code"] for r in rows}),
                              signals=len(rows), consensus=sum(r["common"] for r in rows),
                              none=sum(r["events"] == 0 for r in rows),
                              median=float(np.median([r["events"] for r in rows])),
                              maximum=max(r["events"] for r in rows),
                              once=sum(r["second"] >= 1 for r in rows),
                              twelve=sum(r["second"] >= 12 for r in rows),
                              pooled=sum(r["supported"] for r in rows))
    return dict(revision="entry-coverage-36", source=SOURCE, end=END, results=results, records=decisions)


if __name__ == "__main__":
    save(study(DATA), DATA)
