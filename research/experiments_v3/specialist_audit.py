"""实验 39 事后核验。按实际持仓区间分解年度贡献，跨年持仓逐日拆分。"""
from collections import defaultdict
import hashlib
import math
from pathlib import Path

import numpy as np

from anticipate import Tape
from entry_exit import save
from personal_audit import frozen
from regime_train import INPUT_HASH
from specialist_study import DATA, END, GROUPS
from winner_exit import simulate

SOURCE = "adf1dbaf14f353b97634feac86b8019a2ac5ab4839f31f686448f0d2a5ee5aba"


def attribution(run: dict, entries: list[dict]) -> list[dict]:
    """按信号归属每日净值变化，同时核对逐笔盈利与每年资金。"""
    ledger = run["ledger"]
    dates = {row["day"]: j for j, row in enumerate(ledger)}
    owner = {}
    trades = {t["signal"]: t for t in run["trades"]}
    if len(entries) != len(trades) + run["remaining"]:
        raise ValueError("持有笔数不一致")
    for order in entries:
        key = order["signal"]
        trade = trades.get(key)
        start = dates[order["entry"]]
        end = dates[trade["exit"]] if trade else len(ledger) - 1
        expected = trade["profit"] if trade else run["floating"]
        if not math.isclose(ledger[end]["nav"] - ledger[start]["before"], expected, abs_tol=.01):
            raise ValueError("逐笔损益核验未通过")
        for i in range(start, end + 1):
            if i in owner:
                raise ValueError("出现持仓重叠")
            owner[i] = key
    initial, final = {}, {}
    pnl = defaultdict(lambda: defaultdict(float))
    for i, row in enumerate(ledger):
        year = row["day"][:4]
        initial.setdefault(year, row["before"])
        final[year] = row["nav"]
        change = row["nav"] - row["before"]
        if i in owner:
            pnl[year][owner[i]] += change
        elif abs(change) > .01:
            raise ValueError("空仓日余额异常")
    results = []
    for year, opening in initial.items():
        total = final[year] - opening
        if not math.isclose(sum(pnl[year].values()), total, abs_tol=.01):
            raise ValueError("年度归因与账本不一致")
        signal = max(pnl[year], key=pnl[year].get, default=None)
        best = pnl[year].get(signal, 0.)
        results.append(dict(year=year, opening=opening, total=100 * total / opening,
                            signal=signal, amount=best, contribution=100 * best / opening,
                            rest=100 * (total - best) / opening))
    return results


def audit(root: Path) -> dict:
    """从原始行情重新获取每次买入，包括期末未平仓头寸。"""
    study = frozen(root, SOURCE)
    path = root / "anticipate-19.npz"
    if hashlib.sha256(path.read_bytes()).hexdigest() != INPUT_HASH:
        raise ValueError("原始行情已变化")
    with np.load(path, allow_pickle=False) as src:
        tape = Tape({k: src[k] for k in ("days", "codes", "opening", "close", "amount", "status", "prev")})
    rows = []
    for group in study["records"]:
        for name in GROUPS:
            record = group[name][0]
            days = [r["day"] for r in record["ledger"]]
            picks = {d: study["plans"][name][d] for d in days if d in study["plans"][name]}
            run, entries = simulate(days, picks, tape, False, "base", horizons=dict.fromkeys(picks, 5))
            if run != record:
                raise ValueError("标准账户未复现")
            rows.extend(dict(key=name, **row) for row in attribution(run, entries))
    return dict(revision="specialist-audit-39", source=SOURCE, end=END, results=rows)


if __name__ == "__main__":
    save(audit(DATA), DATA)
