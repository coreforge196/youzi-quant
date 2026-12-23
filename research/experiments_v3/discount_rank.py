"""实验 50。用严格低于昨收的预设限价重新训练同日排序，复用实验 49 核账。"""
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
from statistics import median

import numpy as np

from anticipate import Tape
from balanced_rank import FIELDS, compare_pairs, ranking_sample
from broad_discount import DISCOUNT, account
from flow_comparison import FULL_YEARS
from leader_train import quarterly_regression, relative_targets
from regime_study import PERIODS
from speed_train import DATA, END, RULES, labels
from weak_sector import QUARTERS, checks, orders


def prepare(root: Path) -> tuple[Tape, dict, dict, dict]:
    """重新撮合每个训练样本，入围条件和次日可买性保持分离。"""
    raw, ids, matrix, _, _, original, base = ranking_sample(root)
    days, times = raw["days"], raw["t"][ids]
    target = labels(raw, ids, hold=5, account=DISCOUNT)
    with redirect_stdout(io.StringIO()):
        scores, folds, models = quarterly_regression(days, times, matrix, target, (FIELDS,), relative_targets)
    checks(folds)
    test = days[times] >= QUARTERS[0]
    dates, codes = days[times[test]], raw["codes"][raw["c"][ids[test]]]
    revised = np.column_stack((original[:, :3], scores[test, 0]))
    new = orders(dates, codes, matrix[test], revised)[0]["flow"]
    if new.keys() != base.keys() or any(new[d][0]["size"] != base[d][0]["size"] for d in base):
        raise ValueError("重训改变正式入围数量或日期")
    info = dict(quarters=len(folds), first=folds[0], last=folds[-1], fields=len(FIELDS), pool=len(ids),
                settled=int((target["stage"] > 0).sum()), unfilled=int((target["stage"] == 0).sum()),
                unresolved=int((target["stage"] < 0).sum()), tested=len(dates), signals=len(base),
                model_sha256=hashlib.sha256("".join(models).encode()).hexdigest())
    outcomes = dict(zip(zip(dates, codes, strict=True),
                        zip(target["known"][test], target["growth"][test], strict=True), strict=True))
    if len(outcomes) != len(dates):
        raise ValueError("股票日重复")
    return Tape(raw), {"flow": base, "discount": base, "trained": new}, info, outcomes


def assess(rows: dict, pair: dict) -> list[str]:
    """同时对照原量价和单改买价，零平仓不报胜率。"""
    controls = [rows["flow"], rows["discount"]]
    trial = rows["trained"]
    rules = {
        "标准净收益": trial["total"] > max(0., *(r["total"] for r in controls)),
        "高费净收益": trial["stress"] > max(0., *(r["stress"] for r in controls)),
        "回撤": trial["drawdown"] >= max(-30., *(r["drawdown"] for r in controls)),
        "胜率": trial["win"] is not None and all(r["win"] is not None for r in controls)
                and trial["win"] >= max(60., *(r["win"] for r in controls)),
        "平仓数": trial["closed"] >= 40,
        "去三笔": trial["trimmed"] > 0,
        "改选收益": pair["mean_delta"] is not None and pair["mean_delta"] > 0,
    }
    return [name for name, passed in rules.items() if not passed]


def replay_all(window: list[str], tape: Tape, plans: dict, ref: dict) -> dict:
    """两组对照的订单计数、净收益、回撤、费用压力和盈利敏感性均复核一致。"""
    result = {}
    for key, orders_by_day in plans.items():
        rules = RULES if key == "flow" else DISCOUNT
        summary = account(window, orders_by_day, tape, rules)
        if key != "trained" and summary != ref[key]:
            raise ValueError("原版或低吸对照与实验 49 不同")
        result[key] = summary
    return result


def study(root: Path) -> dict:
    """只读独立摘要，不写模型和逐笔记录。"""
    prior = json.loads(Path(__file__).with_name("discount_49.json").read_bytes())
    if prior["revision"] != "discount-49" or prior["end"] != END:
        raise ValueError("限价对照版本不符")
    tape, plans, training, outcomes = prepare(root)
    days = tape.raw["days"].tolist()
    segments, annual, pairs, failed = {}, {}, {}, {}
    for start, stop in PERIODS:
        window = [d for d in days if start <= d < stop]
        segments[start] = replay_all(window, tape, plans, prior["segments"][start])
        compared = {"flow": plans["discount"], "balanced": plans["trained"]}
        pairs[start] = compare_pairs(outcomes, compared, window, tape.days[window[-1]])
        failed[start] = assess(segments[start], pairs[start])
    for year in (*FULL_YEARS, END[:4]):
        window = [d for d in days if d.startswith(year)]
        annual[year] = replay_all(window, tape, plans, prior["annual"][year])
    medians = {key: {f: median(annual[y][key][f] for y in FULL_YEARS) for f in ("total", "stress")}
               for key in plans}
    failed["annual"] = []
    if medians["trained"]["total"] < max(medians[key]["total"] for key in ("flow", "discount")):
        failed["annual"].append("完整年中位数下降")
    if medians["trained"]["stress"] <= 0:
        failed["annual"].append("高费完整年中位数非正")
    return dict(revision="discount-rank-50", end=END, training=training, segments=segments, pairs=pairs,
                annual=annual, median=medians, failed=failed, passed=not any(failed.values()))


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
