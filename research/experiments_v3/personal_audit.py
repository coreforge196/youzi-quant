"""实验 35 的独立账本复核。用原单股回放器在每次空仓时重建估值与交易路径。"""
from collections import defaultdict
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from entry_exit import save
from personal_exit import NAMES, PARENT_LEDGER
from regime_train import INPUT_HASH
from slot_study import FAST
from speed_train import DATA, END, RULES
from winner_exit import simulate
from youzi_quant.services.short_portfolio import CASH, replay

SOURCE = "9bea5d799cc858bb4aec157e67703bc4da10782e17349a6c39e037a44b3d873e"


def frozen(root: Path, sha: str) -> dict:
    """读取不允许被篡改的源证据。"""
    payload = gzip.decompress((root / "training-history" / f"{END}-{sha}.json.gz").read_bytes())
    if hashlib.sha256(payload).hexdigest() != sha:
        raise ValueError("冻结账本摘要不符")
    return json.loads(payload)


def reconcile(days: list[str], picks: dict, holds: dict, tape: Tape, high: bool, expected: dict) -> int:
    """用独立 4 万元账户的每股净值变化，按每次实际可用资金拆算股数后串接。"""
    nav = np.full(len(days), CASH)
    cursor = 0
    closed = []
    while cursor < len(days) - 1:
        d = days[cursor]
        if d not in picks:
            cursor += 1
            continue
        order, = picks[d]
        hold = holds[d]
        account = RULES if hold == 5 else FAST
        ceiling = round(order["price"] * 100) * account.limit // 100
        lot = ceiling * (1.0018 if high else 1.0008)
        units = int(nav[cursor] / lot)
        if not units:
            cursor += 1
            continue
        isolated = replay({d: [order]}, high, days[cursor:cursor + 10], tape, hold, account=account)
        if isolated["remaining"] and cursor + 10 < len(days):
            isolated = replay({d: [order]}, high, days[cursor:], tape, hold, account=account)
        if isolated["skipped"]:
            cursor += 1
            continue
        if isolated["remaining"]:
            end = len(days) - 1
        else:
            trade, = isolated["trades"]
            end = days.index(trade["exit"], cursor + 1)
            closed.append((d, trade["code"], trade["exit"], units * 100))
        pnl = np.array([r["nav"] - CASH for r in isolated["ledger"][1:end - cursor + 1]])
        nav[cursor + 1:end + 1] = nav[cursor] + pnl * units / int(CASH / lot)
        nav[end + 1:] = nav[end]
        cursor = end
    trades = [(t["signal"], t["code"], t["exit"], t["shares"]) for t in expected["trades"]]
    if trades != closed:
        raise ValueError("逐笔独立还原的交易日期或数量不一致")
    np.testing.assert_allclose(nav, [r["nav"] for r in expected["ledger"]], atol=.01, rtol=0)
    return len(closed)


def audit(root: Path) -> dict:
    """固定名单，量化少数交易与个股内部改选的影响。"""
    study, prior = frozen(root, SOURCE), frozen(root, PARENT_LEDGER)
    path = root / "anticipate-19.npz"
    if hashlib.sha256(path.read_bytes()).hexdigest() != INPUT_HASH:
        raise ValueError("行情摘要不符")
    with np.load(path, allow_pickle=False) as data:
        tape = Tape({k: data[k] for k in ("days", "codes", "opening", "close", "amount", "status", "prev")})
    results, checked = [], 0
    for group, runs in zip(study["results"], study["records"], strict=True):
        pool, start = group["key"], group["start"]
        days = [r["day"] for r in runs["original"][0]["ledger"]]
        picks = {d: prior["plans"][pool][d] for d in days if d in prior["plans"][pool]}
        for mode in NAMES:
            holds = {d: study["plans"][pool][d][mode] for d in picks}
            for high, run in enumerate(runs[mode]):
                checked += reconcile(days, picks, holds, tape, bool(high), run)
            base = runs[mode][0]
            top = sorted((t for t in base["trades"] if t["profit"] > 0), key=lambda r: -r["profit"])
            totals = []
            for n in (1, 3, 5):
                removed = {r["signal"] for r in top[:n]}
                rest = {d: p for d, p in picks.items() if d not in removed}
                copy, _ = simulate(days, rest, tape, False, "base", horizons={d: holds[d] for d in rest})
                totals.append(100 * (copy["ledger"][-1]["nav"] / CASH - 1))
            series = defaultdict(list)
            for d, orders in picks.items():
                series[orders[0]["code"]].append(holds[d])
            autumn = [r for r in base["ledger"] if "2024-09" <= r["day"] < "2024-11"]
            period = 100 * (autumn[-1]["nav"] / autumn[0]["before"] - 1) if autumn else None
            results.append(dict(key=pool, start=start, mode=mode, removed=totals, autumn=period,
                                stocks=len(series), repeated=sum(len(s) > 1 for s in series.values()),
                                changed=sum(len(set(s)) > 1 for s in series.values())))
    return dict(revision="personal-audit-35", source=SOURCE, end=END, checked=checked, results=results)


if __name__ == "__main__":
    save(audit(DATA), DATA)
