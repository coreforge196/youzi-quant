"""实验 39。固定首名交易池与退出，检验分组训练的净收益和同日改选效果。"""
import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np

from anticipate import Tape
from entry_exit import save
from leader_study import RISK_FILE, RISK_HASH, decisions
from personal_audit import frozen
from regime_study import PERIODS
from short_flow import PARENT_LEDGER
from specialist_train import BASE, FILE39, MODEL37, original, sufficient
from speed_train import COLUMNS, FILE, RULES
from style_study import account
from style_train import DATA, END, TYPES, sample
from youzi_quant.services.short_portfolio import CASH, replay

GROUPS = ("flow", "specialist", "blend")


def verify(scores: np.ndarray, models: np.ndarray, counts: list, dates: np.ndarray, matrix: np.ndarray,
           style: np.ndarray, flow: np.ndarray, folds: list) -> np.ndarray:
    """独立按季度和状态分配打分行，核对预测、回退与时界。"""
    if len(counts) != len(folds) * len(TYPES):
        raise ValueError("分组季度记录有缺漏")
    covered = np.zeros(len(flow), dtype=int)
    active = np.zeros(len(flow), dtype=bool)
    used = []
    for i, fold in enumerate(folds):
        stop = folds[i + 1]["start"] if i + 1 < len(folds) else "9999"
        quarter = (dates >= fold["start"]) & (dates < stop)
        for k, name in enumerate(TYPES):
            info = counts[i * len(TYPES) + k]
            test = np.flatnonzero(quarter & (style == k))
            covered[test] += 1
            if (info["style"] != name or info["start"] != fold["start"] or info["test"] != len(test)
                    or (info["count"] and (not info["last"] or info["last"] >= info["start"]))):
                raise ValueError("分组范围或训练时界不符")
            if not sufficient(info["count"], info["dates"], info["stocks"]):
                if info["model"] is not None:
                    raise ValueError("样本不足时不能调用分组模型")
                np.testing.assert_equal(scores[test], flow[test])
                continue
            used.append(info["model"])
            model = lgb.Booster(model_str=str(models[info["model"]]))
            if model.feature_name() != list(BASE):
                raise ValueError("分组模型字段不一致")
            active[test] = True
            if test.size:
                prediction = model.predict(matrix[test, :len(BASE)], num_threads=4)
                np.testing.assert_allclose(prediction, scores[test], rtol=0, atol=1e-12)
    np.testing.assert_equal(covered, (dates >= "2017").astype(int))
    np.testing.assert_equal(used, np.arange(len(models)))
    return active


def paired(days: list[str], tape: Tape, picks: dict, sizes: dict, lookup: dict, labels: dict) -> dict:
    """每个可比日分别独立开仓，仅在结局核验时使用退出日期。"""
    eligible = [d for d in days if sizes.get(d, 0) >= 2]
    values, classes, changes = [], [], []
    for d in eligible:
        orders = [picks[k][d][0] for k in GROUPS]
        index = [lookup[d, p["code"]] for p in orders]
        if max(labels["known"][index]) > tape.days[days[-1]]:
            continue
        gains = []
        for p, j in zip(orders, index, strict=True):
            end = int(labels["known"][j])
            dates = tape.raw["days"][tape.days[d]:end + 1].tolist()
            run = replay({d: [p]}, False, dates, tape, 5, account=RULES)
            if run["remaining"] or bool(run["trades"]) != bool(labels["stage"][j]):
                raise ValueError("信号结果与原标签不一致")
            gains.append(100 * (run["ledger"][-1]["nav"] / CASH - 1))
        values.append(gains)
        classes.append(orders[0]["style"])
        changes.append(orders[0]["code"] != orders[2]["code"])
    if not values:
        raise ValueError("无可比较的成熟交易日")
    results = np.array(values)
    delta = results[:, 2] - results[:, 0]
    by_type = {}
    for name in TYPES:
        mask = np.array(classes) == name
        by_type[name] = dict(n=int(mask.sum()), changed=int(np.array(changes)[mask].sum()),
                             delta=float(delta[mask].mean()) if mask.any() else None)
    return dict(eligible=len(eligible), compared=len(values), means=results.mean(axis=0).tolist(),
                changed=sum(changes), delta=float(delta.mean()), wins=int((delta > 0).sum()),
                losses=int((delta < 0).sum()), types=by_type)


def failures(rows: dict, pairs: dict, recent: bool) -> list[str]:
    """主组需证明在两段分别有增益，不能事后在各组间切换。"""
    ref, alt, main = (rows[key] for key in GROUPS)
    checks = {
        "共同日改选": pairs["changed"] >= 30,
        "平仓数": main["closed"] >= 40,
        "标准净收益": main["total"] > max(0., ref["total"], alt["total"]),
        "高费净收益": main["stress"] > max(0., ref["stress"], alt["stress"]),
        "剔除三笔": main["trimmed"] > 0,
        "最大回撤": main["drawdown"] >= -30,
        "胜率": main["win"] >= ref["win"],
        "加速盈利占比": main["accelerated"] * ref["closed"] >= ref["accelerated"] * main["closed"],
        "独立收益差": pairs["delta"] > 0,
    }
    if recent:
        checks["2026 年"] = main["years"]["2026"] > 0
    return [key for key, ok in checks.items() if not ok]


def study(root: Path) -> dict:
    """按实际单仓资金回放，与同日独立空仓结果分开报告。"""
    prior = frozen(root, PARENT_LEDGER)
    raw, rows, ids, matrix, style, labels = sample(root)
    flow, folds, _ = original(root, rows, style)
    dates = raw["days"][raw["t"][ids]]
    path = root / FILE39
    with np.load(path, allow_pickle=False) as src:
        if str(src["parent"]) != MODEL37:
            raise ValueError("上游状态模型已变化")
        np.testing.assert_equal(src["columns"], BASE)
        np.testing.assert_equal(src["rows"], rows)
        np.testing.assert_equal(src["style"], style)
        scores = src["scores"]
        active = verify(scores, src["models"], json.loads(str(src["counts"])), dates, matrix, style, flow, folds)
    if hashlib.sha256((root / RISK_FILE).read_bytes()).hexdigest() != RISK_HASH:
        raise ValueError("原风险模型已变化")
    with np.load(root / FILE, allow_pickle=False) as speed, np.load(root / RISK_FILE, allow_pickle=False) as risk:
        old, loss = speed["scores"][rows], risk["scores"][rows]
    forecasts = np.column_stack((flow, scores, (flow + scores) / 2))
    plans, lookup, sizes = decisions(raw, ids, matrix[:, COLUMNS.index("amount")], old, loss,
                                     forecasts, prior["plans"], GROUPS)
    if plans["flow"] != prior["plans"]["flow"]:
        raise ValueError("原量价首名未复现")
    picks = {k: plans[k] for k in GROUPS}
    for orders in picks.values():
        for day, (order,) in orders.items():
            j = lookup[day, order["code"]]
            order.update(style=TYPES[style[j]], used=bool(active[j]), flow=float(flow[j]), group=float(scores[j]))
    refs = {(r["start"][:4], r["stress"]): runs[0]
            for r, runs in zip(prior["results"], prior["records"], strict=True) if r["key"] == "flow"}
    tape, results, records = Tape(raw), [], []
    for start, stop in PERIODS:
        days = [str(d) for d in raw["days"] if start <= d < stop]
        report, detail = {}, {}
        for name in GROUPS:
            reference = [refs[start, high] for high in (False, True)] if name == "flow" else None
            report[name], detail[name] = account(days, tape, picks[name], dict.fromkeys(sizes, 5), reference)
        matched = paired(days, tape, picks, sizes, lookup, labels[5])
        pool = (dates >= start) & (dates < stop) & (old[:, 1] > 0)
        results.append(dict(start=start, rows=report, paired=matched, pool=int(pool.sum()),
                            fallback=int((pool & ~active).sum()), failed=failures(report, matched, start == "2024")))
        records.append(detail)
    return dict(revision="specialist-39", source=PARENT_LEDGER, end=END, results=results,
                model=hashlib.sha256(path.read_bytes()).hexdigest(), qualified=all(not r["failed"] for r in results),
                plans=picks, records=records)


if __name__ == "__main__":
    save(study(DATA), DATA)
