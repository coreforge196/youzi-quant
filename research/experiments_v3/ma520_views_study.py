"""比较量价、同行、弱市三路候选在相同交易约束下的表现。"""

import json
from pathlib import Path

import numpy as np
from anticipate import Tape
from golden_study import frozen, orders
from holding_rotation import account
from ma520_goal import OUTPUT
from ma520_hold_study import annual, verdict
from ma520_regime import ranks
from ma520_review import FILE_OUT, INFO, START
from ma520_review_study import BASE, CONTROLS, PERIODS, RESULT
from ma520_study import independent
from ma520_views import SOURCES
from ma520_views_train import DATA, MANIFEST, PANEL, PREDICTIONS, digest, save

REPORT = "ma520-views-study-v1.json"
MODELS = ("plain", "growth", "win", "tail")
METHODS = (*MODELS, "blend", *SOURCES, "market")


def leaders(
    codes: np.ndarray,
    amount: np.ndarray,
    flags: np.ndarray,
    scores: dict,
    retreat: bool,
) -> dict:
    """先限制来源再重排名次。缺某来源只跳过该路径，不以上一日股票代替。"""

    def pick(indices: np.ndarray, *keys: str) -> str:
        rank = sum(ranks(scores[k][indices]) for k in keys)
        first = np.lexsort((codes[indices], -amount[indices], rank))[0]
        return str(codes[indices[first]])

    pool = np.arange(len(codes))
    choices = {n: pick(pool, n) for n in MODELS}
    choices["blend"] = pick(pool, "growth", "win")
    choices["market"] = choices["win"] if retreat else pick(pool, "growth", "tail")
    for j, n in enumerate(SOURCES):
        idx = np.flatnonzero(flags[:, j])
        if len(idx):
            choices[n] = pick(idx, "growth", "win")
    return choices


def selections(root: Path, tape: Tape) -> tuple[dict, dict, set]:
    """加载信号期预测并校验文件。不载入收益标签或未来成交状态。"""
    meta = json.loads((root / MANIFEST).read_bytes())
    for path, key in ((PANEL, "panel"), (PREDICTIONS, "predictions")):
        if digest(root / path) != meta[key]:
            raise ValueError("多角度模型输入已变化")
    for name in MODELS:
        if (
            digest(root / f"ma520-views-{name}-2026Q4.txt")
            != meta["models"][name]["model"]
        ):
            raise ValueError("末季模型版本不符")
    with np.load(root / PANEL, allow_pickle=False) as b:
        for key in ("days", "codes"):
            np.testing.assert_array_equal(tape.raw[key], b[key])
        t, c, flags = b["t"], b["c"], b["flags"]
        weak = b["x"][:, b["fields"].tolist().index("retreat")]
    with np.load(root / PREDICTIONS, allow_pickle=False) as b:
        predictions = {n: b[n] for n in MODELS}
    if digest(root / FILE_OUT) != json.loads((root / INFO).read_bytes())["scores"]:
        raise ValueError("原前十版本异常")
    with np.load(root / FILE_OUT, allow_pickle=False) as b:
        original = set(
            zip(b["days"][b["t"]].tolist(), b["codes"][b["c"]].tolist(), strict=True)
        )
    plans = {n: {} for n in METHODS}
    regime = {}
    for i, day in enumerate(tape.raw["days"].tolist()):
        if day < START:
            continue
        lo, hi = np.searchsorted(t, [i, i + 1])
        if lo == hi or not np.all(weak[lo:hi] == weak[lo]):
            raise ValueError("缺少信号日或市场状态不一致")
        regime[day] = bool(weak[lo])
        cols = c[lo:hi]
        first = leaders(
            tape.raw["codes"][cols],
            tape.raw["amount"][i, cols],
            flags[lo:hi],
            {k: v[lo:hi] for k, v in predictions.items()},
            regime[day],
        )
        for k, code in first.items():
            plans[k][day] = code
    return plans, regime, original


def evaluate(
    tape: Tape, days: list[str], plan: dict, retreat: dict, original: set
) -> dict:
    """按信号日拆解市场状态，退出仍用完整交易日历。"""
    current = {d: plan[d] for d in days if d in plan}
    row = account(tape, days, current, set(), False)
    row["signals"] = len(current)
    row["flat"] = row["actions"]["flat"] + row["actions"]["sell"]
    row["outside"] = sum((d, v[0]["code"]) not in original for d, v in current.items())
    row["single"] = independent(tape, days, current, None)
    for name, state in (("retreat", True), ("other", False)):
        subset = {d: v for d, v in current.items() if retreat[d] == state}
        row[name] = independent(tape, days, subset, None, tails=True)
    for field in ("closed", "blocked", "pending", "missing"):
        if row["single"][field] != row["retreat"][field] + row["other"][field]:
            raise ValueError("市场分组未对平")
    return row


def assess(
    root: Path, tape: Tape, selected: dict, retreat: dict, original: set
) -> dict:
    """分别复核三份原账户，保留失败结果和所有起点。"""
    reference = json.loads((root / OUTPUT).read_bytes())
    if reference["source"] != digest(root / RESULT):
        raise ValueError("旧账户来源不匹配")
    parent = json.loads((root / RESULT).read_bytes())
    methods = tuple(selected)
    signals = {**{k: parent["plans"][k] for k in CONTROLS}, **selected}
    plans = {n: orders(tape, p) for n, p in signals.items()}
    windows = {}
    for period, start, end in PERIODS:
        days = [d for d in retreat if start <= d < end]
        group = {}
        for name, plan in plans.items():
            row = evaluate(tape, days, plan, retreat, original)
            if name in CONTROLS:
                expected = parent["windows"][period][name]
                if any(
                    row[k] != expected[k]
                    for k in ("summary", "flat", "signals", "single")
                ):
                    raise ValueError("原首名或原账户对账失败")
            group[name] = row
        windows[period] = group
    years = annual(
        tape,
        tape.raw["days"].tolist(),
        plans,
        reference,
        {k: (k, None) for k in plans},
        new_plans=methods,
    )
    checks = {}
    for name in methods:
        checks[name] = {}
        for base in CONTROLS:
            record = verdict(windows, years, name, base, allow_equal_median=True)
            for key, group in windows.items():
                if group[name]["single"]["missing"]:
                    record["failed"][key].append("持仓缺报")
                    record["passed"] = False
            checks[name][base] = record
    passed = [n for n in methods if checks[n][BASE]["passed"]]
    promote = [n for n in passed if all(r["passed"] for r in checks[n].values())]
    return {
        "windows": windows,
        "years": years,
        "checks": checks,
        "passed": passed,
        "promote": promote,
        "selected": selected,
        "retreat": retreat,
        "training": digest(root / MANIFEST),
        "annual_reference": digest(root / OUTPUT),
    }


def study(root: Path) -> dict:
    """从全池预测构造预先登记的九组新首名。"""
    _, tape = frozen(root)
    return assess(root, tape, *selections(root, tape))


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / REPORT,
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode(),
    )
    print(result["passed"], result["promote"])
