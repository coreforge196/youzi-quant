"""弱市逆势承接复核。只在主板不足三成时补候选，不替换任何原正式信号。"""
import json
from pathlib import Path

import numpy as np
from desk_replay import replay_desk, summarize
from fill_factor_inputs import FILENAME
from golden_study import frozen, orders
from ma520_daily_hold import FIELDS, PANEL
from ma520_daily_hold_study import Signal, load_scores, reviewer
from ma520_hold import features
from ma520_review_study import PERIODS, RESULT, START
from ma520_smart_exit_study import REPORT, SMART
from ma520_train import DATA, digest, save
from period_rank import INPUTS
from strength_timing import TEST_QUARTERS, day_weights, environment, fit_regression, mature
from youzi_quant.services.fill_strategy import CORE, observation_order, resilient

OUTPUT = "weak-rebound-study-v1.json"
SOURCE = "9a3f7812b504c0d8e428071e3e10568dacc401813ee851d9b9183b0cf9928f61"


def additional(raw: dict, sample: dict) -> dict:
    """仅接受冻结时点特征与前推预测，不读取事件标签。"""
    if tuple(INPUTS[:len(CORE)]) != CORE:
        raise ValueError("弱市特征顺序不符")
    x = sample["matrix"]
    dates = raw["days"][sample["times"]]
    codes = raw["codes"][sample["stocks"]]
    score = sample["weak"]
    market = x[:, CORE.index("breadth")].astype(np.float32)
    sector = x[:, CORE.index("industry")].astype(np.float32)
    amount = x[:, CORE.index("amount")]
    eligible = (dates >= START) & (market < np.float32(.30)) & (sector > .50)
    if not np.isfinite(score[eligible]).all():
        raise ValueError("缺少弱市前推评分")
    support = eligible & resilient(x)
    masks = {
        "base": np.zeros(len(x), dtype=bool),
        "loose": eligible & (sector >= np.float32(.65)) & (score > 0),
        "support": support & (score > 0),
        "observe": support,
    }
    result = {}
    for name, mask in masks.items():
        idx = np.flatnonzero(mask)
        order = observation_order(codes[idx], amount[idx], score[idx])
        first = {}
        for i in idx[order]:
            first.setdefault(str(dates[i]), str(codes[i]))
        result[name] = dict(sorted(first.items()))
    return result


def exit_review(root: Path, tape):
    """新增持仓不一定在原评分表中。按原季训练集复建并核对已存预测。"""
    scores = load_scores(root, tape)
    review = reviewer(scores, "shorten")
    market = environment(tape.raw)
    with np.load(root / PANEL, allow_pickle=False) as p:
        panel = dict(p)
    days, times, known, x = (panel[k] for k in ("days", "t", "known", "x"))
    folds = {}

    def predict(day, pos):
        t = tape.days[day]
        start = max(q for q in TEST_QUARTERS if q <= day)
        boundary = int(np.searchsorted(days, start))
        left = int(np.searchsorted(times, boundary))
        rows = mature(times[:left], known[:left], boundary)
        if not rows.size or known[rows].max() >= boundary:
            raise ValueError("复核模型训练时界错误")
        gain = panel["late"] - panel["early"]
        check = np.flatnonzero((times >= boundary) & (times <= t))
        # 使用买入日至当晚的价格路径，停牌维持上一日市值。
        value = float(pos["entry_value"])
        path = []
        for i in range(t - 4, t + 1):
            bar = tape[str(days[i]), pos["code"]]
            if bar[3]:
                if i == t - 4:
                    value = pos["qty"] * round(bar[1] * 100)
                else:
                    value *= bar[1] / bar[2]
            path.append(value / pos["entry_value"])
        np.testing.assert_allclose(value, pos["value"])
        row = (*features(tape, market, pos, t, path), 4)
        test = np.vstack((x[check], row))
        out = []
        for key, target in (("gain", np.clip(gain, -10, 10)), ("sign", np.sign(gain))):
            pred, _ = fit_regression(x[:left], rows, target[rows], day_weights(times[rows]), FIELDS, test)
            np.testing.assert_allclose(pred[:-1], panel[key][check], rtol=0, atol=1e-12)
            out.append(float(pred[-1]))
        folds[start] = str(days[known[rows].max()])
        return Signal(False, *out)

    def on_close(pos, day, i):
        if i - pos["entered"] == 4 and pos["due"] > i + 1:
            key = (day, pos["code"], 4)
            if key not in scores:
                scores[key] = predict(day, pos)
        review(pos, day, i)

    return on_close, folds


def evaluate(tape, days, original, extra, review):
    """保留原有信号并记录额外信号实际成交与空仓变化。"""
    if original.keys() & extra.keys():
        raise ValueError("禁止覆盖正式信号")
    plan = orders(tape, original | extra)
    run = replay_desk(days, plan, tape, on_close=review, record_actions=True)
    stress = replay_desk(days, plan, tape, True, on_close=review)
    trades = [trade for trade in run["trades"] if trade["signal"] in extra]
    return {
        **summarize(run),
        "extra_signals": len(set(days) & extra.keys()),
        "extra_entries": sum(i > 0 and days[i-1] in extra and row["bought"] for i, row in enumerate(run["ledger"])),
        "extra_closed": len(trades),
        "extra_wins": sum(trade["profit"] > 0 for trade in trades),
        "flat": sum(not row["holding"] for row in run["ledger"]),
        "final": run["ledger"][-1]["nav"],
        "stress": summarize(stress)["total"],
    }


def better(base, trial):
    """两段分别达到预先登记的最低要求。"""
    return (
        trial["extra_closed"] >= 10 and trial["flat"] < base["flat"]
        and trial["total"] > base["total"] and trial["stress"] > base["stress"]
        and trial["win"] >= base["win"] and trial["drawdown"] >= base["drawdown"]
    )


def study(root: Path) -> dict:
    """复现智能止盈后按相同口径检验三组弱市方案。"""
    if digest(root / FILENAME) != SOURCE:
        raise ValueError("弱市输入指纹异常")
    _, tape = frozen(root)
    original = json.loads((root / RESULT).read_bytes())["plans"]["official"]
    reference = json.loads((root / REPORT).read_bytes())
    with np.load(root / FILENAME, allow_pickle=False) as f:
        extras = additional(tape.raw, f)
    review, folds = exit_review(root, tape)
    windows = {}
    for key, start, stop in PERIODS:
        days = [day for day in tape.raw["days"].tolist() if start <= day < stop]
        groups = {}
        for name, extra in extras.items():
            row = evaluate(tape, days, original, extra, review)
            if name == "base":
                np.testing.assert_equal(row["final"], reference["windows"][key][SMART]["final"])
            groups[name] = row
            print(key, name, row["extra_entries"], row["final"], flush=True)
        windows[key] = groups
    passed = all(better(windows[k]["base"], windows[k]["support"]) for k in ("early", "recent"))
    return {"end": days[-1], "windows": windows, "rebuilt": folds, "passed": passed}


if __name__ == "__main__":
    save(DATA / OUTPUT, json.dumps(study(DATA), ensure_ascii=False, indent=2, allow_nan=False).encode())
