"""实验 31。量价特征与原候选不变，改用买后三日退出的实际收益训练。"""
import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from anticipate import Tape
from entry_exit import save
from exit_check import acceleration
from leader_study import RISK_FILE, RISK_HASH, decisions
from leader_train import FLOW, OUTPUT, prepare, train
from loss_audit import verify_trade
from net_growth_study import metrics
from regime_audit import explain, monthly
from regime_study import PERIODS
from slot_study import FAST
from speed_study import verify
from speed_train import COLUMNS, DATA, END, FILE, RULES, labels
from youzi_quant.services.short_portfolio import replay

PARENT_LEDGER = "2706206e944248e45a66e6825beb4dfdc25a8f543b34cbfa5de3b911a469da3a"
SHORT_FILE = f"short-flow-31-{END}.npz"


def fit(root: Path) -> tuple:
    """仅更换训练标签，逐项比对特征和原样本编号，重现原量价首名。"""
    source = gzip.decompress((root / "training-history" / f"{END}-{PARENT_LEDGER}.json.gz").read_bytes())
    if hashlib.sha256(source).hexdigest() != PARENT_LEDGER:
        raise ValueError("量价原账本未通过核对")
    prior = json.loads(source)
    for name, digest in ((OUTPUT, prior["model"]), (RISK_FILE, RISK_HASH)):
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError("原模型摘要不匹配")
    raw, selected, matrix, _, _ = prepare(root)
    with np.load(root / FILE, allow_pickle=False) as speed, np.load(root / RISK_FILE, allow_pickle=False) as risk:
        ids = speed["ids"][selected]
        original, loss = speed["scores"][selected], risk["scores"][selected]
    with np.load(root / OUTPUT, allow_pickle=False) as old:
        np.testing.assert_array_equal(old["rows"], selected)
        np.testing.assert_array_equal(old["evidence"], matrix[:, len(COLUMNS):])
        baseline = old["scores"][:, old["names"].tolist().index("flow")]
    target = labels(raw, ids, hold=3, account=FAST)
    times = raw["t"][ids]
    scores, folds, models = train(raw["days"], times, matrix, target, names=("flow",))
    plans, lookup, _ = decisions(raw, ids, matrix[:, COLUMNS.index("amount")], original, loss,
                                 np.column_stack((baseline, scores)), prior["plans"], ("flow", "short"))
    if plans["flow"] != prior["plans"]["flow"]:
        raise ValueError("原量价首名不一致")
    dest = root / SHORT_FILE
    with TemporaryDirectory(dir=root) as temp:
        file = Path(temp) / SHORT_FILE
        np.savez_compressed(file, parent=PARENT_LEDGER, columns=np.array(COLUMNS + FLOW), rows=selected,
                            scores=scores, models=np.array(models), folds=json.dumps(folds), **target)
        if dest.exists():
            with np.load(file, allow_pickle=False) as a, np.load(dest, allow_pickle=False) as b:
                for k in a.files:
                    np.testing.assert_equal(a[k], b[k])
        else:
            file.replace(dest)
    info = dict(first=folds[0], last=folds[-1], count=len(folds), scored=int(np.isfinite(scores).sum()),
                unresolved=int((target["stage"] < 0).sum()), missed=int((target["stage"] == 0).sum()),
                closed=int((target["stage"] > 0).sum()), model=hashlib.sha256(dest.read_bytes()).hexdigest())
    return prior, Tape(raw), target, lookup, {k: plans[k] for k in ("flow", "short")}, info


def compare(rows: list[dict]) -> list[str]:
    """新训练与新卖法必须同时超过两个事先登记的对照。"""
    by_name = {r["key"]: r for r in rows}
    main, base, short = (by_name[k] for k in ("short3", "flow5", "flow3"))
    tests = {
        "净收益": main["total"] > max(0, base["total"], short["total"]),
        "压力收益": main["stress"] > max(0, base["stress"], short["stress"]),
        "胜率": main["win"] >= base["win"],
        "三日加速盈利比例": main["accelerated"] * base["closed"] >= base["accelerated"] * main["closed"],
        "交易数量": main["closed"] >= 40,
        "最大回撤": main["drawdown"] >= -30,
        "剔除三笔": main["omit"] > 0,
    }
    if main["start"].startswith("2024"):
        tests["2026 年"] = main["years"]["2026"] > 0
    return [key for key, ok in tests.items() if not ok]


def study(root: Path) -> dict:
    """四种组合分别从空仓运行，持有规则与标签一致时按笔核对。"""
    prior, tape, target, lookup, plans, info = fit(root)
    original = {(r["start"], r["stress"]): records[0]
                for r, records in zip(prior["results"], prior["records"], strict=True) if r["key"] == "flow"}
    records, results, failed, changed = [], [], {}, {}
    for start, stop in PERIODS:
        days = [str(d) for d in tape.raw["days"] if start <= d < stop]
        changed[start] = sum(plans["flow"][d][0]["code"] != plans["short"][d][0]["code"]
                             for d in days if d in plans["flow"])
        group = []
        for name, picks in plans.items():
            for hold, account in ((5, RULES), (3, FAST)):
                key = f"{name}{hold}"
                runs = [replay(picks, stress, days, tape, hold, account=account) for stress in (False, True)]
                standard, high = runs
                if key == "flow5" and runs != [original[days[0], s] for s in (False, True)]:
                    raise ValueError("原模型旧账户未复现")
                if hold == 3:
                    verify(standard, tape, lookup, target)
                trades = standard["trades"]
                cash = 40000.
                for trade in trades:
                    cash = verify_trade(tape, picks, trade, cash)
                row = metrics(standard)
                if abs(cash + standard["floating"] - row["balance"]) > 0.01:
                    raise ValueError("持仓或净值未对平")
                top = sorted((t for t in trades if t["profit"] > 0), key=lambda t: -t["profit"])[:3]
                omit = {t["signal"] for t in top}
                remaining = {d: orders for d, orders in picks.items() if d not in omit}
                run = replay(remaining, False, days, tape, hold, account=account)
                months = monthly(standard["ledger"])
                months.pop("returns")
                row.update(key=key, stress=metrics(high)["total"], omit=metrics(run)["total"],
                           accelerated=acceleration(tape, trades)["won"], months=months,
                           orders=explain(days, picks, standard, tape))
                group.append(row)
                records.append(runs)
        results.extend(group)
        failed[start] = compare(group)
    return dict(revision="short-flow-31", source=PARENT_LEDGER, end=END, training=info, changed=changed,
                plans=plans, records=records, results=results, failed=failed, qualified=not any(failed.values()))


if __name__ == "__main__":
    save(study(DATA), DATA)
