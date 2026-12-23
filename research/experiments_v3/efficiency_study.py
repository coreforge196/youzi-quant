"""实验 32。分离资金效率排序、空仓和同日换股对单仓账户的影响。"""
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from efficiency_train import BASE, FIELDS, NAMES, OUT, PARENT_MODEL, VARIANTS, WEIGHTED, options, prepare
from entry_exit import save
from leader_study import RISK_FILE, RISK_HASH, decisions, explain_scores
from regime_audit import explain, monthly
from regime_study import PERIODS, audit
from short_flow import PARENT_LEDGER
from speed_study import evaluate
from speed_train import COLUMNS, DATA, END, FILE


def schedule(ranked: dict, flow: dict) -> dict:
    """过滤条件只检查当日第一名，不补位。同日对照也只交易通过的日期。"""
    plans = {"wide": ranked["wide"], "growth": ranked["growth"], "flow": flow}
    for name in NAMES:
        if ranked[name].keys() != flow.keys():
            raise ValueError("排序未覆盖原交易日期")
        plans[name] = {d: orders for d, orders in ranked[name].items() if orders[0]["score"] > 0}
    plans["all_turn"] = ranked["turn"]
    plans["matched"] = {d: flow[d] for d in plans["turn"]}
    return plans


def errors(days: np.ndarray, times: np.ndarray, labels: dict, scores: np.ndarray) -> dict:
    """在评估段内结果已知的股票日上比较均方误差，不读取下一段结局。"""
    known, growth = labels["known"], labels["growth"]
    stats = {}
    for start, stop in PERIODS:
        first, end = np.searchsorted(days, [start, stop])
        mask = (times >= first) & (times < end) & (known < end)
        if not mask.any() or np.any(known[mask] <= times[mask]) or not np.isfinite(growth[mask]).all():
            raise ValueError("评估样本越界或缺失")
        y = growth[mask] / (known[mask] - times[mask])
        mse = ((scores[mask] - y[:, None]) ** 2).mean(axis=0)
        stats[start] = dict(count=len(y), zero=float((y ** 2).mean()),
                            values=dict(zip(NAMES, mse.tolist(), strict=True)))
    return stats


def verdict(results: list[dict], sensitivity: dict) -> dict:
    """两段都须达到登记条件，所有失败原因保留。"""
    failures = {}
    for start, _ in PERIODS:
        group = {(r["key"], r["stress"]): r for r in results if r["start"].startswith(start)}
        row, old = group["turn", False], group["flow", False]
        checks = {
            "笔数": row["closed"] >= 40,
            "净收益": row["total"] > 0,
            "回撤": row["drawdown"] >= -30,
            "胜率": bool(row["closed"] and old["closed"] and row["win"] >= old["win"]),
            "加速盈利占比": row["closed"] > 0 and old["closed"] > 0 and
                        row["acceleration"]["won"] * old["closed"] >= old["acceleration"]["won"] * row["closed"],
            "高费路径": min(group["turn", True]["paths"]) > 0,
            "去三笔": sensitivity[start]["turn"][1] > 0,
        }
        for key, name in (("flow", "原量价"), ("growth", "原净增长"), ("matched", "同日量价"),
                          ("efficiency", "基础"), ("coil", "蓄势")):
            checks["超过" + name] = row["total"] > group[key, False]["total"]
        if start == "2024":
            checks["2026 年"] = row["years"]["2026"] > 0
        failures[start] = [name for name, ok in checks.items() if not ok]
    return failures


ORIGINAL = "71abd1a587aa07affe1c1e5ec2c44a6873b0066c974cbdaff243074080cf9b5c"


def weighting_checks(root: Path, results: list[dict], failed: dict, folds: list) -> None:
    """额外要求新主组在相同样本时界下提高实际收益与平仓数。"""
    payload = gzip.decompress((root / "training-history" / f"{END}-{ORIGINAL}.json.gz").read_bytes())
    if hashlib.sha256(payload).hexdigest() != ORIGINAL:
        raise ValueError("原等日权账本未通过核验")
    previous = json.loads(payload)
    if folds != previous["folds"]:
        raise ValueError("加权后训练时界或样本数量发生变化")
    for row in results:
        if row["key"] != "turn" or row["stress"]:
            continue
        base = next(r for r in previous["results"] if r["start"] == row["start"]
                    and r["key"] == "turn" and not r["stress"])
        if row["total"] <= base["total"]:
            failed[row["start"][:4]].append("超过原情绪净收益")
        if row["closed"] <= base["closed"]:
            failed[row["start"][:4]].append("超过原情绪平仓数")


def study(root: Path, *, weighted: bool = False) -> dict:
    """用冻结预测和原撮合引擎完整回放，复算标准交易与原账户。"""
    payload = gzip.decompress((root / "training-history" / f"{END}-{PARENT_LEDGER}.json.gz").read_bytes())
    if hashlib.sha256(payload).hexdigest() != PARENT_LEDGER:
        raise ValueError("实验 29 对照账本错误")
    prior = json.loads(payload)
    if prior["model"] != PARENT_MODEL or hashlib.sha256((root / RISK_FILE).read_bytes()).hexdigest() != RISK_HASH:
        raise ValueError("原对照模型摘要不匹配")
    raw, rows, ids, matrix, labels = prepare(root)
    times = raw["t"][ids]
    with np.load(root / FILE, allow_pickle=False) as speed, np.load(root / RISK_FILE, allow_pickle=False) as risk:
        old, loss = speed["scores"][rows], risk["scores"][rows]
    model_path = root / (WEIGHTED if weighted else OUT)
    with np.load(model_path, allow_pickle=False) as trained:
        if str(trained.get("weighting", "daily")) != ("duration" if weighted else "daily"):
            raise ValueError("模型权重口径不符")
        if str(trained["source"]) != PARENT_MODEL or tuple(trained["names"]) != NAMES:
            raise ValueError("新模型字段或来源发生变化")
        np.testing.assert_equal(trained["columns"], np.array(FIELDS))
        np.testing.assert_equal(trained["rows"], rows)
        np.testing.assert_equal(trained["features"], matrix[:, len(BASE):])
        scores, folds, models = trained["scores"], json.loads(str(trained["folds"])), trained["models"]
    amount = matrix[:, COLUMNS.index("amount")]
    ranked, lookup, _ = decisions(raw, ids, amount, old, loss, scores, prior["plans"], NAMES)
    plans = schedule(ranked, prior["plans"]["flow"])
    contributions = explain_scores(matrix, raw["days"][times], scores, models, folds, plans, lookup,
                                   variants=VARIANTS, primary="turn")
    tape = Tape(raw)
    results, records = evaluate(plans, lookup, tape, labels, prior)
    checked, sensitivity = audit(tape, prior, plans, results, records)
    original = {(r["start"], r["stress"]): runs
                for r, runs in zip(prior["results"], prior["records"], strict=True) if r["key"] == "flow"}
    for row, runs in zip(results, records, strict=True):
        if row["key"] == "flow" and original[row["start"], row["stress"]] != runs:
            raise ValueError("原量价组未复现")
        if row["stress"]:
            continue
        ledger = runs[0]["ledger"]
        month = monthly(ledger)
        month.pop("returns")
        counts = explain([d["day"] for d in ledger], plans[row["key"]], runs[0], tape)
        if sum(counts.values()) != row["signals"]:
            raise ValueError("账户信号计数有误")
        row.update(month=month, orders=counts)
    failed = verdict(results, sensitivity)
    if weighted:
        weighting_checks(root, results, failed, folds)
    revision = "duration-34" if weighted else "efficiency-32"
    return dict(revision=revision, source=PARENT_LEDGER, end=END, checked=checked,
                model=hashlib.sha256(model_path.read_bytes()).hexdigest(), folds=folds,
                results=results, records=records, sensitivity=sensitivity, plans=plans,
                errors=errors(raw["days"], times, labels, scores), contributions=contributions,
                failed=failed, qualified=not any(failed.values()))


if __name__ == "__main__":
    save(study(DATA, weighted=options()), DATA)
