"""实验 67～69。弱收后次日卖出，或收强确认后才产生次日买入信号。"""

import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from anticipate import Tape
from desk_replay import replay_desk
from desk_study import Sample, account, event
from eligible_rank import TEST_QUARTERS
from leader_train import fit_regression, relative_targets
from regime_train import environment
from speed_train import DATA, END
from strength_goals import periods
from strength_rank import STRONG_FIELDS
from strength_timing import (
    EXIT,
    attribution,
    compare_paths,
    coverage_end,
    empty_windows,
    exit_features,
    failures,
    opening,
    prepare_controls,
)
from weak_sector import orders

FACTORS = STRONG_FIELDS + tuple("confirm_" + name for name in EXIT)


@dataclass
class Confirmed:
    """确认日样本，仅保留已收强且没有超过旧限价的股票。"""

    indices: np.ndarray
    times: np.ndarray
    stocks: np.ndarray
    matrix: np.ndarray
    known: np.ndarray
    growth: np.ndarray


def positive_close(ref: int, op: int, close: int) -> bool:
    """所有价格用分，确认日不能越过原观察限价。"""
    return op < close <= min(1000, ref * 101 // 100 - 1) and op >= 100


def confirmed(sample: Sample, rows: np.ndarray, x: np.ndarray) -> Confirmed:
    tape = sample.tape
    raw = tape.raw
    days = raw["days"].tolist()
    context = environment(raw)
    features, indices = [], []
    for j, r in enumerate(rows):
        if not opening(sample, r, days):
            continue
        t, c = int(sample.times[r]), int(sample.stocks[r])
        if not positive_close(
            int(raw["close"][t, c]), int(raw["opening"][t + 1, c]), int(raw["close"][t + 1, c])
        ):
            continue
        indices.append(r)
        features.append([*x[j], *exit_features(raw, t, c, context, sample.scores[r])])
    subset = np.asarray(indices)
    times = sample.times[subset] + 1
    stocks = sample.stocks[subset]
    # 重新取得 D+2 入场的退出结局，原 D+1 收益绝不进入新标签。
    labels = [event(tape, days, int(t), int(c))[:2] for t, c in zip(times, stocks, strict=True)]
    known, growth = map(np.asarray, zip(*labels, strict=True))
    return Confirmed(subset, times, stocks, np.asarray(features), known, growth)


def fit(days: np.ndarray, confirmed_rows: Confirmed) -> tuple[np.ndarray, dict]:
    """无确认的季度保持空仓。单只候选可选，但没有同日对手，不用于训练。"""
    data = confirmed_rows
    predicted = np.full(len(data.times), np.nan)
    digest = hashlib.sha256()
    folds = []
    for start, stop in zip(TEST_QUARTERS, (*TEST_QUARTERS[1:], "2027-01-01"), strict=True):
        begin, end = np.searchsorted(days, [start, stop])
        left, right = np.searchsorted(data.times, [begin, end])
        rows, target, weights = relative_targets(
            data.times[:left], data.known[:left], data.growth[:left], begin
        )
        last = str(days[data.known[rows].max()])
        if last >= start:
            raise ValueError("确认模型退出时界错误")
        folds.append({"start": start, "last": last, "count": len(rows), "test": int(right - left)})
        if right > left:
            predicted[left:right], model = fit_regression(
                data.matrix[:left], rows, target, weights, FACTORS, data.matrix[left:right]
            )
            digest.update(model.encode())
    test = days[data.times] >= TEST_QUARTERS[0]
    if not np.isfinite(predicted[test]).all() or not np.isnan(predicted[~test]).all():
        raise ValueError("确认日打分范围不符")
    return predicted, {
        "fields": FACTORS,
        "folds": folds,
        "tested": int(test.sum()),
        "samples": len(test),
        "model_sha256": digest.hexdigest(),
        "scores_sha256": hashlib.sha256(predicted[test].tobytes()).hexdigest(),
    }


def plans_for(sample: Sample, data: Confirmed, predicted: np.ndarray, learned: dict) -> tuple[dict, dict]:
    """同分处理沿用原信号日信息，只有新信号日和限价参考更新至确认日。"""
    raw = sample.tape.raw
    days = raw["days"]
    selected = np.isfinite(predicted)
    t, c = data.times[selected], data.stocks[selected]
    original = data.indices[selected]
    matrix = sample.matrix[original].copy()
    matrix[:, 0] = raw["close"][t, c] / 100
    scores = sample.scores[original].copy()
    scores[:, 3] = predicted[selected]
    codes = raw["codes"][c]
    ranked = orders(days[t], codes, matrix, scores)[0]["flow"]
    single = {}
    for i, j, code in zip(t, c, codes, strict=True):
        prior = learned[str(days[i - 1])][0]
        if code == prior["code"]:
            day = str(days[i])
            single[day] = [{"day": day, "code": str(code), "price": int(raw["close"][i, j]) / 100, "risk": 3}]
    return single, ranked


def weak_close(tape: Tape, signal: str, code: str, day: str) -> bool:
    """仅在实际买入日收盘检查，不提前使用收盘价。"""
    if tape.days[day] != tape.days[signal] + 1:
        return False
    op, close = tape.get((day, code))[:2]
    return close <= op


def signal_mask(tape: Tape, plan: dict, days: list[str]) -> np.ndarray:
    """逐一检查确认组已发出的首名，不利用后续能否买入修改排名。"""
    from youzi_quant.services.short_portfolio import CASH

    from desk_replay import buy_order, quarter

    first = tape.days[days[0]]
    all_days = tape.raw["days"].tolist()
    mask = np.zeros(len(all_days), dtype=bool)
    for d in days[:-1]:
        if d not in plan:
            continue
        (order,) = plan[d]
        i = tape.days[d] + 1
        code = order["code"]
        if quarter(d) != quarter(all_days[i]):
            continue
        bar = tape.get((all_days[i], code))
        if buy_order(order, bar, all_days[i], i, round(CASH * 100), False):
            mask[i : coverage_end(tape, all_days, i, code) + 1] = True
    return mask[first : first + len(days)]


def study(root: Path) -> dict:
    """原账户与实验 66 的双对照对账，新增三组独立评估。"""
    source = json.loads(Path(__file__).with_name("strength_timing_66.json").read_bytes())
    sample, rows, x, learned, _, _ = prepare_controls(root)
    tape = sample.tape
    days = tape.raw["days"]
    data = confirmed(sample, rows, x)
    predicted, training = fit(days, data)
    single, ranked = plans_for(sample, data, predicted, learned)

    def cut(signal: str, code: str, day: str) -> bool:
        return weak_close(tape, signal, code, day)

    plans = {"weak": (learned, cut), "single": (single, None), "ranked": (ranked, None)}
    windows, constraints = {}, {}
    for key, start, stop in (("full", "2019", "9999"), ("early", "2019", "2024"), ("recent", "2024", "9999")):
        cal = days[(days >= start) & (days < stop)].tolist()
        controls = [source["windows"][key][m] for m in ("base", "learned")]
        for plan, control in zip((sample.plan, learned), controls, strict=True):
            if account(cal, tape, plan) != control["summary"]:
                raise ValueError("账户对照未复现")
        windows[key] = {}
        for method, (plan, callback) in plans.items():
            run = replay_desk(cal, plan, tape, exit_signal=callback)
            summary = account(cal, tape, plan, callback)
            if stop == "9999":
                mask = signal_mask(tape, plan, cal)
                if any(not ok and d["nav"] != d["before"] for ok, d in zip(mask, run["ledger"], strict=True)):
                    raise ValueError("首名持仓覆盖不足")
                constraints.setdefault(key, {})[method] = empty_windows(cal, mask)
            calendar = periods(run["ledger"])
            for unit in ("weeks", "months", "years"):
                calendar.pop(unit)
            record = dict(summary=summary, **calendar, attribution=attribution(run, tape))
            record["failed"] = failures(record, True) if key == "full" else compare_paths(record, controls)
            windows[key][method] = record
    passed = {k: all(not window[k]["failed"] for window in windows.values()) for k in plans}
    return {
        "revision": "strength-confirm-69",
        "end": END,
        "training": training,
        "windows": windows,
        "constraints": constraints,
        "passed": passed,
    }


if __name__ == "__main__":
    report = study(DATA)
    with Path(sys.argv[1]).open("xb") as output:
        output.write(
            (json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
        )
    print(report["passed"])
