"""每日到期前用当晚的信号复核，隔离后续成交和当前决策。"""

import json
from pathlib import Path
from statistics import median
from typing import NamedTuple

import numpy as np
from anticipate import Tape
from desk_replay import CloseReview, summarize
from golden_study import frozen, orders
from holding_rotation import account, replay_scenarios
from ma520_daily_hold import AGES, FIELDS, META, MODELS, PANEL
from ma520_goal import OUTPUT
from ma520_hold import profitable
from ma520_hold_study import annual, paired, verdict
from ma520_review_study import CONTROLS, PERIODS, RESULT, START
from ma520_train import DATA, digest, save

REPORT = "ma520-daily-hold-study-v2.json"
MODES = ("always", "ma", "gain", "both")
EXTRA = ("shorten", "lengthen")


class Signal(NamedTuple):
    """仅含已知收盘特征和当季前推分数。"""

    above: bool
    gain: float
    sign: float


Scores = dict[tuple[str, str, int], Signal]


def load_scores(root: Path, tape: Tape) -> Scores:
    """按交易日、股票和持仓天数定位决策，不向撮合器传入标签。"""
    meta = json.loads((root / META).read_bytes())
    if digest(root / PANEL) != meta["panel"] or digest(root / RESULT) != meta["source"]:
        raise ValueError("训练输入不一致")
    for name in MODELS:
        if (
            digest(root / f"ma520-daily-hold-{name}-2026Q4.txt")
            != meta["models"][name]["model"]
        ):
            raise ValueError("模型文件不一致")
    with np.load(root / PANEL, allow_pickle=False) as p:
        for key in ("days", "codes"):
            np.testing.assert_array_equal(p[key], tape.raw[key])
        days = p["days"][p["t"]]
        mask = days >= START
        codes = p["codes"][p["c"][mask]]
        keys = zip(
            days[mask].tolist(), codes.tolist(), p["age"][mask].tolist(), strict=True
        )
        x = p["x"][mask]
        above = (x[:, FIELDS.index("distance_ma5")] > 0) & (
            x[:, FIELDS.index("latest")] > 0
        )
        gain, sign = p["gain"][mask], p["sign"][mask]
        values = map(Signal, above.tolist(), gain.tolist(), sign.tolist())
        scores = dict(zip(keys, values, strict=True))
    if len(scores) != len(gain) or not np.isfinite([gain, sign]).all():
        raise ValueError("逐日持仓评分重复或缺失")
    return scores


def reviewer(scores: Scores, mode: str) -> CloseReview:
    """只允许延后一天。第四天覆盖撮合器原有的三日延期。"""
    if mode not in MODES + EXTRA:
        raise ValueError("未知复核方式")

    def review(pos: dict, day: str, i: int) -> None:
        age = i - pos["entered"]
        if age not in AGES or pos.get("trigger") or pos["deferred"]:
            return
        if age != 4 and pos["due"] != i + 1:
            return
        if not profitable(pos):
            return
        if mode == "lengthen" and pos["due"] != i + 1:
            return
        if mode == "shorten" and (age != 4 or pos["due"] <= i + 1):
            return
        signal = scores[(day, pos["code"], age)]
        confirmed = signal.gain > 0 and signal.sign > 0
        if mode == "shorten":
            if not confirmed:
                pos["due"] = i + 1
            return
        extend = (
            mode == "always"
            or (mode == "ma" and signal.above)
            or (mode == "gain" and signal.gain > 0)
            or (mode in ("both", "lengthen") and confirmed)
        )
        pos["due"] = i + (2 if extend else 1)

    return review


def sensitivity(
    tape: Tape,
    calendar: list[str],
    plan: dict,
    methods: dict,
    years: dict,
    *,
    names: tuple[str, ...] | None = None,
) -> dict:
    """按各路径自己的盈利排名删信号，不能用原账户的赢家替代。"""
    if names is None:
        names = ("official", *(f"official.{k}" for k in ("gain", "both", *EXTRA)))
    windows = {}
    for start, group in [*years["windows"].items(), ("recent", years["recent"])]:
        ref = group["official"]
        days = calendar[tape.days[ref["start"]] : tape.days[ref["end"]] + 1]
        rows = {}
        for name in names:
            fn = methods[name][1]
            run, stress, trimmed = replay_scenarios(
                tape, days, plan, set(), False, on_close=fn
            )
            stats = summarize(run)
            final = run["ledger"][-1]["nav"]
            if final != group[name]["final"] or stats["total"] != group[name]["total"]:
                raise ValueError("一年压力测试基准不符")
            rows[name] = {
                "final": final,
                "floating": run["floating"],
                "stress": stress["ledger"][-1]["nav"],
                "trimmed": trimmed["ledger"][-1]["nav"],
            }
        windows[start] = rows
    recent = windows.pop("recent")
    summary = {}
    for name in names:
        rows = [g[name] for g in windows.values()]
        summary[name] = {
            key: median(r[key] for r in rows)
            for key in ("stress", "trimmed", "floating")
        }
        summary[name]["doubled"] = sum(r["final"] >= 80000 for r in rows)
        summary[name]["higher"] = sum(
            g[name]["final"] > g["official"]["final"] for g in windows.values()
        )
    return {"windows": windows, "recent": recent, "summary": summary}


def study(root: Path) -> dict:
    """每次独立重算交易与持仓冲突，并和历次对照逐一核对。"""
    _, tape = frozen(root)
    original = json.loads((root / RESULT).read_bytes())
    reference = json.loads((root / OUTPUT).read_bytes())
    if reference["source"] != digest(root / RESULT):
        raise ValueError("年度首名版本不符")
    scores = load_scores(root, tape)
    plans = {k: orders(tape, original["plans"][k]) for k in CONTROLS}
    methods = {k: (k, None) for k in plans}
    for source in plans:
        for mode in MODES:
            methods[source + "." + mode] = (source, reviewer(scores, mode))
    for mode in EXTRA:
        methods["official." + mode] = ("official", reviewer(scores, mode))
    calendar = tape.raw["days"].tolist()
    windows = {}
    differences = {}
    for period, start, end in PERIODS:
        days = [d for d in calendar if start <= d < end]
        group = {}
        differences[period] = {}
        for name, (source, fn) in methods.items():
            row = account(tape, days, plans[source], set(), False, on_close=fn)
            row["flat"] = row["actions"]["flat"] + row["actions"]["sell"]
            if fn is None:
                if any(
                    original["windows"][period][source][k] != v for k, v in row.items()
                ):
                    raise ValueError("原分段账户未复现")
                differences[period][source] = paired(
                    tape, days, plans[source], extra_days=1
                )
            group[name] = row
        windows[period] = group
    years = annual(tape, calendar, plans, reference, methods)
    checks = {}
    passed = []
    for name, (source, fn) in methods.items():
        if fn is None:
            continue
        checks[name] = {
            k: verdict(windows, years, name, k)
            for k in dict.fromkeys((source, "joint", "official"))
        }
        if checks[name][source]["passed"]:
            passed.append(name)
    promote = [
        name for name in passed if all(v["passed"] for v in checks[name].values())
    ]
    stress = sensitivity(tape, calendar, plans["official"], methods, years)
    return {
        "sensitivity": stress,
        "windows": windows,
        "differences": differences,
        "years": years,
        "checks": checks,
        "passed": passed,
        "promote": promote,
        "training": digest(root / META),
        "annual_reference": digest(root / OUTPUT),
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / REPORT,
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    print(result["passed"], result["promote"])
