"""实验 29。冻结同日交易池，独立核验首名、模型解释和完整单仓账户。"""
import gzip
import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np

from anticipate import Tape
from entry_exit import save
from forward_speed import RISK_HASH
from leader_features import FLOW
from leader_train import FEATURES, NAMES, OUTPUT, PARENT
from loss_train import RISK_FILE
from regime_audit import SOURCE, explain, monthly
from regime_study import PERIODS, audit
from regime_train import INPUT_HASH, MODEL_FILE, SPEED_HASH
from speed_study import evaluate
from speed_train import COLUMNS, DATA, END, FILE, RULES, dataset, inputs
from youzi_quant.services.short_portfolio import replay


def decisions(raw: dict, ids: np.ndarray, amount: np.ndarray, old: np.ndarray, loss: np.ndarray,
              scores: np.ndarray, prior: dict, names: tuple[str, ...] = NAMES) -> tuple[dict, dict, dict]:
    """只接受观察日截面及已冻结预测，复现两组原首名和全部交易日。"""
    times, codes = raw["t"][ids], raw["codes"][raw["c"][ids]]
    lookup = {(str(raw["days"][t]), str(codes[j])): j for j, t in enumerate(times)}
    if len(lookup) != len(ids) or np.any(np.diff(times) < 0):
        raise ValueError("样本重复或乱序")
    plans = {name: prior[name] for name in ("wide", "growth")}
    plans.update({name: {} for name in names})
    sizes = {}
    for t in np.unique(times):
        day = str(raw["days"][t])
        if day < "2017":
            continue
        left, right = np.searchsorted(times, [t, t + 1])
        section = slice(left, right)
        if not all(np.isfinite(z[section]).all() for z in (old, loss, scores)):
            raise ValueError("当季模型分数缺失")
        pool = left + np.flatnonzero(old[section, 1] > 0)
        if not pool.size:
            continue
        sizes[day] = len(pool)
        adjusted = old[pool, 0] - loss[pool] * 0.5
        tie = codes[pool], -amount[pool]
        order = np.lexsort((*tie, -old[pool, 1], -adjusted))
        best = np.lexsort((*tie, -old[pool, 1]))
        for key, pos in (("wide", order[0]), ("growth", best[0])):
            if day not in prior[key] or codes[pool[pos]] != prior[key][day][0]["code"]:
                raise ValueError(f"{day} 原首名未复现")
        for col, name in enumerate(names):
            rank = np.lexsort((*tie, -adjusted, -scores[pool, col]))
            j = pool[rank[0]]
            price = int(raw["close"][t, raw["c"][ids[j]]]) / 100
            plans[name][day] = [dict(day=day, code=str(codes[j]), price=price, risk=3,
                                      score=float(scores[j, col]), size=len(pool))]
    if any(plan.keys() != sizes.keys() for plan in plans.values()):
        raise ValueError("候选日不一致")
    return plans, lookup, sizes


def paired(days: list[str], tape: Tape, plans: dict, sizes: dict, lookup: dict, labels: dict) -> dict:
    """只纳入真正能选择的日期，两边均有可见结局。独立账户未买到记零。"""
    eligible = [d for d in days if sizes.get(d, 0) >= 2]
    changed = 0
    values = []
    for day in eligible:
        choices = [plans[key][day][0] for key in ("wide", "lead")]
        first, other = choices
        changed += int(first["code"] != other["code"])
        index = [lookup[day, pick["code"]] for pick in choices]
        if max(labels["known"][index]) > tape.days[days[-1]]:
            continue
        gains = []
        for pick, j in zip(choices, index, strict=True):
            end = int(labels["known"][j])
            dates = tape.raw["days"][tape.days[day]:end + 1].tolist()
            result = replay({day: [pick]}, False, dates, tape, 5, account=RULES)
            if result["remaining"] or bool(result["trades"]) != bool(labels["stage"][j]):
                raise ValueError("独立配对结局有误")
            gains.append(100 * (result["ledger"][-1]["nav"] / 40000 - 1))
        values.append(gains)
    if not values:
        raise ValueError("没有可配对的成熟样本")
    baseline, candidate = np.array(values).T
    diff = candidate - baseline
    return dict(eligible=len(eligible), changed=changed, compared=len(diff),
                means=np.mean(values, axis=0).tolist(), delta=float(diff.mean()),
                wins=int((diff > 0).sum()), losses=int((diff < 0).sum()), ties=int((diff == 0).sum()))


def explain_scores(matrix: np.ndarray, dates: np.ndarray, scores: np.ndarray, models: np.ndarray,
                   folds: list, plans: dict, lookup: dict, *,
                   variants: tuple[tuple[str, ...], ...] = (COLUMNS, COLUMNS + FLOW, FEATURES),
                   primary: str = "lead") -> dict:
    """复核各季预测，对有多个选择的主组首名核算最后一个模型的贡献。"""
    if len(models) != len(folds) * len(variants):
        raise ValueError("季度模型数量错误")
    chosen = np.zeros(len(dates), dtype=bool)
    for d, picks in plans[primary].items():
        if picks[0]["size"] >= 2:
            chosen[lookup[d, picks[0]["code"]]] = True
    parts = np.zeros((len(dates), len(variants[-1])))
    covered = np.zeros(len(dates), dtype=int)
    for i, fold in enumerate(folds):
        if fold["last"] >= fold["start"]:
            raise ValueError("标签跨季")
        left = int(np.searchsorted(dates, fold["start"]))
        block = slice(left, left + fold["test"])
        covered[block] += 1
        for col, fields in enumerate(variants):
            width = len(fields)
            model = lgb.Booster(model_str=str(models[i * len(variants) + col]))
            if model.feature_name() != list(fields):
                raise ValueError("模型字段顺序不一致")
            predicted = model.predict(matrix[block, :width], num_threads=4)
            np.testing.assert_allclose(predicted, scores[block, col], atol=1e-12, rtol=0)
            if col == len(variants) - 1:
                pos = left + np.flatnonzero(chosen[block])
                if pos.size:
                    values = model.predict(matrix[pos], pred_contrib=True, num_threads=4)
                    np.testing.assert_allclose(values.sum(axis=1), scores[pos, col], atol=1e-10, rtol=0)
                    parts[pos] = values[:, :-1]
    np.testing.assert_array_equal(covered, dates >= "2017")
    out = {}
    for first, stop in PERIODS:
        sample = parts[(dates >= first) & (dates < stop) & chosen]
        magnitude = np.abs(sample).mean(axis=0) if len(sample) else None
        values = dict(zip(variants[-1], magnitude.tolist(), strict=True)) if magnitude is not None else {}
        out[first] = dict(n=len(sample), values=values)
    return out


def failures(results: list, sensitivity: dict, pairs: dict) -> dict:
    """报告所有失败项目，不更换主组。"""
    failures_by_period = {}
    for start, _ in PERIODS:
        group = {(r["key"], r["stress"]): r for r in results if r["start"].startswith(start)}
        row, ref = group["lead", False], group["wide", False]
        checks = dict(trades=row["closed"] >= 40, profit=row["total"] > 0, drawdown=row["drawdown"] >= -30,
                      acceleration=row["closed"] > 0 and ref["closed"] > 0
                      and row["acceleration"]["won"] * ref["closed"] >= ref["acceleration"]["won"] * row["closed"],
                      stress=min(group["lead", True]["paths"]) > 0, paired=pairs[start]["delta"] > 0,
                      top3=sensitivity[start]["lead"][1] > 0)
        for key in ("wide", "growth", "core"):
            checks[key] = row["total"] > group[key, False]["total"]
        if start == "2024":
            checks["latest"] = row["years"]["2026"] > 0
        failures_by_period[start] = [k for k, passed in checks.items() if not passed]
    return failures_by_period


def study(root: Path) -> dict:
    """先核对原模型、候选和全部预测，再回放账户并保存审核结果。"""
    payload = gzip.decompress((root / "training-history" / f"{END}-{SOURCE}.json.gz").read_bytes())
    if hashlib.sha256(payload).hexdigest() != SOURCE:
        raise ValueError("原账本被修改")
    prior = json.loads(payload)
    for name, digest in (("anticipate-19.npz", INPUT_HASH), (FILE, SPEED_HASH),
                         (RISK_FILE, RISK_HASH), (MODEL_FILE, PARENT)):
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError("冻结文件不匹配")
    raw = dataset(root)
    ids, base = inputs(raw)
    with np.load(root / OUTPUT, allow_pickle=False) as new, np.load(root / MODEL_FILE, allow_pickle=False) as prev:
        selected = prev["rows"]
        np.testing.assert_array_equal(new["rows"], selected)
        if str(new["source"]) != PARENT or tuple(new["names"]) != NAMES or tuple(new["columns"]) != FEATURES:
            raise ValueError("模型来源、排列或特征不一致")
        scores, models = new["scores"], new["models"]
        matrix = np.column_stack((base[selected], new["evidence"]))
        info, folds = json.loads(str(new["industry"])), json.loads(str(new["folds"]))
    with np.load(root / FILE, allow_pickle=False) as old, np.load(root / RISK_FILE, allow_pickle=False) as loss:
        np.testing.assert_array_equal(ids, old["ids"])
        original, risk = old["scores"][selected], loss["scores"][selected]
        labels = {key: old[key][selected] for key in ("stage", "known")}
    ids = ids[selected]
    amount = matrix[:, COLUMNS.index("amount")]
    plans, lookup, sizes = decisions(raw, ids, amount, original, risk, scores, prior["plans"])
    dates = raw["days"][raw["t"][ids]]
    contributions = explain_scores(matrix, dates, scores, models, folds, plans, lookup)
    tape = Tape(raw)
    rows, records = evaluate(plans, lookup, tape, labels, prior)
    checked, sensitivity = audit(tape, prior, plans, rows, records)
    for row, runs in zip(rows, records, strict=True):
        if not row["stress"]:
            ledger = runs[0]["ledger"]
            month = monthly(ledger)
            month.pop("returns")
            days = [r["day"] for r in ledger]
            counts = explain(days, plans[row["key"]], runs[0], tape)
            if sum(counts.values()) != row["signals"]:
                raise ValueError("信号计数不一致")
            row.update(month=month, orders=counts)
    pairs = {}
    for start, stop in PERIODS:
        days = [str(day) for day in raw["days"] if start <= day < stop]
        pairs[start] = paired(days, tape, plans, sizes, lookup, labels)
    failed = failures(rows, sensitivity, pairs)
    return dict(revision="leader-29", end=END, source=SOURCE, checked=checked, pairs=pairs, industry=info,
                model=hashlib.sha256((root / OUTPUT).read_bytes()).hexdigest(), folds=folds,
                contributions=contributions, sensitivity=sensitivity, failed=failed, qualified=not any(failed.values()),
                results=rows, plans=plans, records=records)


if __name__ == "__main__":
    save(study(DATA), DATA)
