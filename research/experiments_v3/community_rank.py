"""实验 45。冻结原上游和账户，只训练一个新增八项社区因子的逐季同日排序器。"""
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
from statistics import median

import lightgbm as lgb
import numpy as np

from anticipate import Tape
from flow_comparison import FULL_YEARS, sources
from leader_features import FLOW, pressure
from leader_train import OUTPUT, quarterly_regression, relative_targets
from personal_audit import frozen
from regime_study import PERIODS
from short_flow import PARENT_LEDGER
from speed_train import COLUMNS, DATA, END, FILE, dataset, inputs
from weak_rank import changes
from weak_sector import DIGESTS, QUARTERS, checks, failures, infer, orders, path
from youzi_quant.services.community_factors import FACTORS, community_factors

BASE = COLUMNS + FLOW
FIELDS = BASE + FACTORS


def extra(raw: dict, t: np.ndarray, c: np.ndarray, base: np.ndarray) -> np.ndarray:
    """截至收盘的连续可比日线，价格单位为分。缺报或风险时中止。"""
    if np.any(t < 14):
        raise ValueError("不足十五根日线")
    idx = t[:, None] - np.arange(14, -1, -1), c[:, None]
    price = raw["close"][idx]
    if np.any(raw["status"][idx] != 1) or np.any(raw["prev"][idx][:, 1:] != price[:, :-1]):
        raise ValueError("形态窗口不连续")
    return community_factors(raw["high"][idx], raw["low"][idx], price,
                             base[:, BASE.index("multiple")], base[:, BASE.index("dry")])


def explain(dates: np.ndarray, matrix: np.ndarray, output: np.ndarray,
            models: list[str]) -> dict:
    """每一项只用预测当季的树。绝对贡献总和不含基值。"""
    if len(models) != len(QUARTERS) or np.any(dates[1:] < dates[:-1]):
        raise ValueError("解释所需季度或样本顺序异常")
    boundaries = np.searchsorted(dates, [*QUARTERS, "2027-01-01"])
    if boundaries[0] != 0 or boundaries[-1] != len(dates):
        raise ValueError("存在未登记季度")
    magnitude = np.zeros(matrix.shape)
    for i, saved in enumerate(models):
        if boundaries[i] == boundaries[i+1]:
            continue
        block = slice(boundaries[i], boundaries[i+1])
        model = lgb.Booster(model_str=saved)
        if tuple(model.feature_name()) != FIELDS:
            raise ValueError("模型因子名称或顺序不一致")
        parts = model.predict(matrix[block], num_threads=4, pred_contrib=True)
        np.testing.assert_allclose(parts.sum(axis=1), output[block], atol=1e-10, rtol=0)
        magnitude[block] = np.abs(parts[:, :-1])
    report = {}
    for start, stop in PERIODS:
        relevant = magnitude[(dates >= start) & (dates < stop)]
        average = relevant.mean(axis=0)
        if not np.isfinite(average).all() or average.sum() <= 0:
            raise ValueError("模型贡献缺失")
        new = average[len(BASE):]
        top = int(average[:len(BASE)].argmax())
        report[start] = dict(n=len(relevant), share=float(new.sum()/average.sum()),
                             added=dict(zip(FACTORS, new.tolist(), strict=True)),
                             top_base=BASE[top], top_mean_abs=float(average[top]))
    return report


def fit(days: np.ndarray, t: np.ndarray, matrix: np.ndarray, labels: dict, expected: list[dict]) -> tuple:
    """按实验 29 原参数和同日标签训练，仅对新增输入拟合一组季度模型。"""
    if matrix.shape != (len(t), len(FIELDS)) or len(set(FIELDS)) != len(FIELDS) or np.isinf(matrix).any():
        raise ValueError("特征数量、名称或取值异常")
    with redirect_stdout(io.StringIO()):
        scores, folds, models = quarterly_regression(days, t, matrix, labels, (FIELDS,), relative_targets)
    checks(folds)
    if folds != expected or len(models) != len(QUARTERS):
        raise ValueError("训练季度、标签结算日或样本数与实验 29 不一致")
    digest = hashlib.sha256()
    for saved in models:
        digest.update(saved.encode("utf-8"))
    summary = dict(quarters=len(folds), pool=len(t), fields=len(FIELDS), first=folds[0], last=folds[-1],
                   model_sha256=digest.hexdigest(), missing=dict(zip(
                       FACTORS, np.isnan(matrix[:, len(BASE):]).sum(axis=0).tolist(), strict=True)))
    return scores[:, 0], models, summary


def prepare(root: Path) -> tuple[Tape, dict, dict, dict]:
    """按冻结索引对齐旧输入、旧输出和原始标签。新增特征不读标签。"""
    for name, digest in DIGESTS.items():
        with (root / name).open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                raise ValueError(f"{name} 与冻结版本不同")
    raw = dataset(root)
    ids, core = inputs(raw)
    with np.load(root / OUTPUT, allow_pickle=False) as original, np.load(root / FILE, allow_pickle=False) as speed:
        rows = original["rows"]
        times, stocks = raw["t"][ids[rows]], raw["c"][ids[rows]]
        labels = {k: speed[k][rows] for k in ("known", "growth")}
        before = json.loads(str(original["folds"]))
        base = np.column_stack((core[rows], pressure(raw, times, stocks)))
        np.testing.assert_array_equal(original["columns"][:len(BASE)], BASE)
        np.testing.assert_array_equal(original["evidence"][:, :len(FLOW)], base[:, len(COLUMNS):])
    days = raw["days"]
    tested = days[times] >= QUARTERS[0]
    old = infer(root, raw, ids, rows[tested], base[tested])
    eligible = old[:, 1] > 0
    if len(rows) != 79501 or int(tested.sum()) != 57385 or int(eligible.sum()) != 17889:
        raise ValueError("原版候选数量不符")
    dates = days[times[tested]]
    codes = raw["codes"][stocks[tested]]
    base_plans, _ = orders(dates, codes, base[tested], old)
    frozen_plan = frozen(root, PARENT_LEDGER)["plans"]["flow"]
    if base_plans["flow"] != frozen_plan:
        raise ValueError("原版每日首名不一致")
    matrix = np.column_stack((base, extra(raw, times, stocks, base)))
    scores, models, training = fit(days, times, matrix, labels, before)
    training["tested"] = len(dates)
    ranking = scores[tested]
    if not np.isfinite(ranking).all():
        raise ValueError("季度评分缺失")
    updated = np.column_stack((old[:, :3], ranking))
    ranked, _ = orders(dates, codes, matrix[tested], updated)
    new = ranked["flow"]
    if new.keys() != frozen_plan.keys() or any(new[d][0]["size"] != v[0]["size"] for d, v in frozen_plan.items()):
        raise ValueError("增强后正式入围日期或个数变化")
    explanation = explain(dates[eligible], matrix[tested][eligible], ranking[eligible], models)
    return Tape(raw), {"flow": frozen_plan, "enhanced": new}, training, explanation


def study(root: Path) -> dict:
    """两段和逐年账户重启。无权重和单笔数据写入共享目录。"""
    tape, plans, training, explanation = prepare(root)
    _, _, refs = sources(root)
    days = tape.raw["days"].tolist()
    base, enhanced = plans["flow"], plans["enhanced"]
    changed = {d for d in base if base[d][0]["code"] != enhanced[d][0]["code"]}
    segments, annual, failed, switches = {}, {}, {}, {}
    for start, stop in PERIODS:
        window = [d for d in days if start <= d < stop]
        segments[start] = segment = {}
        for key, picks in plans.items():
            old = key == "flow"
            segment[key] = path(window, tape, picks, set() if old else changed,
                                refs[start, "flow"][0] if old else None)
        switches[start] = changes(window, tape, enhanced, base, enhanced)
        switches[start]["signals"] = switches[start].pop("extra")
        failed[start] = ["改选平仓数" if s == "例外平仓数" else s
                         for s in failures(segment["flow"], segment["enhanced"])]
        for row in segment.values():
            row["changed_closed"] = row.pop("added_closed")
    for year in (*FULL_YEARS, END[:4]):
        window = [d for d in days if d.startswith(year)]
        annual[year] = {k: path(window, tape, picks, set(), None)["total"] for k, picks in plans.items()}
    medians = {key: median(annual[y][key] for y in FULL_YEARS) for key in plans}
    failed["median"] = medians["enhanced"] < medians["flow"]
    return dict(revision="community-45", end=END, training=training, shap=explanation, segments=segments,
                switches=switches, annual=annual, median=medians, failed=failed)


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
