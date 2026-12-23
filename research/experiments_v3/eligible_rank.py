"""实验 54。只让原净增长模型在各历史季度真正放行的候选参与二层排序训练。"""
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from balanced_rank import FIELDS, ranking_sample
from flow_comparison import sources
from flow_drawdown import COMPARISON
from leader_train import fit_regression, relative_targets
from personal_audit import frozen
from speed_train import DATA, END
from style_study import account
from weak_sector import QUARTERS, orders

TEST_QUARTERS = tuple(start for start in QUARTERS if start >= "2019")
WINDOWS = (("2019", "2024"), ("2024", "9999"), ("2026", "9999"))


def admitted(dates: np.ndarray, original: np.ndarray) -> np.ndarray:
    """原预测数组只覆盖 2017 年起的样本外行，先对齐日期再过滤。"""
    if np.any(dates[1:] < dates[:-1]):
        raise ValueError("候选日期乱序")
    history = np.flatnonzero(dates >= QUARTERS[0])
    if original.shape != (len(history), 4) or not np.isfinite(original).all():
        raise ValueError("逐季样本外打分未对齐")
    return history[original[:, 1] > 0]


def train(days: np.ndarray, times: np.ndarray, matrix: np.ndarray,
          known: np.ndarray, growth: np.ndarray, *, fields: tuple[str, ...] = FIELDS) -> tuple[np.ndarray, dict]:
    """预热期不打分，每季只传入当前季前信号的结局，沿用原整日成熟门槛。"""
    if np.any(times[1:] < times[:-1]) or days[times[0]] < QUARTERS[0]:
        raise ValueError("入围候选时间不符")
    scores = np.full(len(times), np.nan)
    folds = []
    digest = hashlib.sha256()
    for start, stop in zip(TEST_QUARTERS, (*TEST_QUARTERS[1:], "2027-01-01"), strict=True):
        begin, end = np.searchsorted(days, [start, stop])
        left, right = np.searchsorted(times, [begin, end])
        rows, target, weights = relative_targets(times[:left], known[:left], growth[:left], begin)
        last = str(days[known[rows].max()])
        if last >= start or left == right:
            raise ValueError("训练标签越界或预测季度缺失")
        scores[left:right], model = fit_regression(
            matrix[:left], rows, target, weights, fields, matrix[left:right]
        )
        digest.update(model.encode())
        folds.append(dict(start=start, last=last, count=len(rows), dates=len(np.unique(times[rows])),
                          test=int(right - left)))
    test = days[times] >= TEST_QUARTERS[0]
    if not np.isfinite(scores[test]).all() or not np.isnan(scores[~test]).all():
        raise ValueError("预热期与预测期未分开")
    return scores, dict(quarters=len(folds), fields=len(fields), admitted=len(times),
                        tested=int(test.sum()), folds=folds, model_sha256=digest.hexdigest(),
                        scores_sha256=hashlib.sha256(scores[test].tobytes()).hexdigest())


def prepare(root: Path) -> tuple[Tape, dict, dict]:
    """只替换正式入围股的末级排名分，入围名单不根据未来结局增删。"""
    raw, ids, matrix, labels, _, original, old = ranking_sample(root)
    days, times = raw["days"], raw["t"][ids]
    selected = admitted(days[times], original)
    scores, training = train(days, times[selected], matrix[selected],
                             labels["known"][selected], labels["growth"][selected])
    test = days[times[selected]] >= TEST_QUARTERS[0]
    index = selected[test]
    updated = original[original[:, 1] > 0][test].copy()
    updated[:, 3] = scores[test]
    dates = days[times[index]]
    codes = raw["codes"][raw["c"][ids[index]]]
    new = orders(dates, codes, matrix[index], updated)[0]["flow"]
    base = {d: pick for d, pick in old.items() if d >= TEST_QUARTERS[0]}
    if base.keys() != new.keys() or any(base[d][0]["size"] != new[d][0]["size"] for d in base):
        raise ValueError("入围日期或候选数量改变")
    return Tape(raw), dict(flow=base, eligible=new), training


def verdict(base: dict, trial: dict) -> list[str]:
    """两组分别按实际平仓数折算加速盈利占比，避免先四舍五入。"""
    checks = {
        "标准净收益": trial["total"] > max(0., base["total"]),
        "压力净收益": trial["stress"] > max(0., base["stress"]),
        "去三笔净收益": trial["trimmed"] > max(0., base["trimmed"]),
        "胜率未达60%": trial["win"] is not None and trial["win"] >= 60.,
        "胜率下降": trial["win"] is not None and base["win"] is not None and trial["win"] >= base["win"],
        "回撤扩大": trial["drawdown"] >= base["drawdown"],
        "加速盈利占比下降": min(trial["closed"], base["closed"]) > 0 and
                          trial["accelerated"] * base["closed"] >= base["accelerated"] * trial["closed"],
    }
    return [name for name, ok in checks.items() if not ok]


def summary(days: list[str], tape: Tape, plan: dict, reference: list | None) -> dict:
    """原单仓双档费用撮合和去三笔重放，完整月含空仓月。"""
    picks = {day: plan[day] for day in days if day in plan}
    row, _ = account(days, tape, picks, dict.fromkeys(picks, 5), reference)
    result = {key: row[key] for key in ("total", "stress", "trimmed", "win", "drawdown",
                                        "closed", "remaining", "accelerated")}
    month = row["month"]
    return dict(result, **row["orders"], signals=len(picks), months=month["periods"],
                hits=month["hits"], month_rate=100 * month["hits"] / month["periods"],
                accelerated_rate=100 * row["accelerated"] / row["closed"] if row["closed"] else None)


def study(root: Path) -> dict:
    """两段主比较和 2026 年独立重启。后者不纳入通过条件。"""
    tape, plans, training = prepare(root)
    _, _, refs = sources(root)
    annual = frozen(root, COMPARISON)["records"]["flow"]["2026"]
    references = {"2019": None, "2024": refs["2024", "flow"][0], "2026": annual}
    segments, failed = {}, {}
    for start, stop in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < stop]
        base = summary(days, tape, plans["flow"], references[start])
        trial = summary(days, tape, plans["eligible"], None)
        changes = sum(plans["flow"][d][0]["code"] != plans["eligible"][d][0]["code"]
                      for d in days if d in plans["flow"])
        segments[start] = dict(flow=base, eligible=trial, changes=changes)
        if start != "2026":
            failed[start] = verdict(base, trial)
    return dict(revision="eligible-54", end=END, training=training, segments=segments,
                failed=failed, passed=not any(failed.values()))


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
