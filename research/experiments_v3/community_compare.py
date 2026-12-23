"""实验 44。按社区短线形态独立重排同日量价正式入围股，保留完整信号日。"""
import hashlib
import json
from pathlib import Path
from statistics import median

import numpy as np

from anticipate import Tape
from flow_comparison import FULL_YEARS, sources
from leader_features import pressure
from personal_audit import frozen
from regime_study import PERIODS
from short_flow import PARENT_LEDGER
from speed_train import COLUMNS, DATA, END, dataset, inputs
from weak_sector import DIGESTS, failures, infer, path, sample
from winner_exit import simulate
from youzi_quant.services.community_patterns import evaluate_patterns
from youzi_quant.services.flow_score import rank

PATTERNS = ("nr7", "contraction", "pullback")
GROUPS = ("flow", *PATTERNS)
PRIMARY = "contraction"


def signals(raw: dict, t: np.ndarray, c: np.ndarray, matrix: np.ndarray) -> dict[str, np.ndarray]:
    """向前截取连续 15 根有效日线。量能比直接来自原初筛特征，不能使用未来成交量。"""
    if np.any(t < 14):
        raise ValueError("形态窗口缺失")
    idx = t[:, None] - np.arange(14, -1, -1), c[:, None]
    close = raw["close"][idx]
    if np.any(raw["status"][idx] != 1) or np.any(raw["prev"][idx][:, 1:] != close[:, :-1]):
        raise ValueError("形态窗口有停牌、风险或不连续昨收")
    return evaluate_patterns(raw["high"][idx], raw["low"][idx], close,
                             matrix[:, COLUMNS.index("multiple")], matrix[:, COLUMNS.index("dry")])


def rerank(dates: np.ndarray, codes: np.ndarray, matrix: np.ndarray,
           scores: np.ndarray, flags: dict[str, np.ndarray]) -> tuple[dict, dict]:
    """保持原同分顺序。形态未命中时仍选择原首名，不允许递补或多买。"""
    if not np.isfinite(scores).all() or np.any(scores[:, 1] <= 0) or np.any(dates[1:] < dates[:-1]):
        raise ValueError("要求按日排列的正式入围正净增长股票")
    if set(flags) != set(PATTERNS) or any(v.shape != dates.shape or v.dtype != bool for v in flags.values()):
        raise ValueError("形态与入围行不一致")
    plans = {key: {} for key in GROUPS}
    hits = {key: {} for key in PATTERNS}
    days, first, sizes = np.unique(dates, return_index=True, return_counts=True)
    for day, offset, size in zip(days.tolist(), first.tolist(), sizes.tolist(), strict=True):
        block = slice(offset, offset + size)
        if len(np.unique(codes[block])) != size:
            raise ValueError("同一股票日重复")
        ranked = offset + rank(codes[block], matrix[block], scores[block])
        chosen = {"flow": ranked[0]}
        for key in PATTERNS:
            matches = ranked[flags[key][ranked]]
            hits[key][day] = len(matches)
            chosen[key] = matches[0] if matches.size else ranked[0]
        for key, i in chosen.items():
            plans[key][day] = [dict(day=day, code=str(codes[i]), risk=3, size=size,
                                     price=round(float(matrix[i, COLUMNS.index("price")]), 2),
                                     score=float(scores[i, 3]))]
    return plans, hits


def prepare(root: Path) -> tuple[Tape, dict, dict]:
    """按实验 42 复核季前时界和历史得分，进一步限于原强市和正增长候选。"""
    for name, digest in DIGESTS.items():
        with (root / name).open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                raise ValueError(f"{name} 与原冻结版本不符")
    raw = dataset(root)
    ids, base = inputs(raw)
    rows = sample(raw, ids, base)
    rows = rows[base[rows, COLUMNS.index("breadth")] > .5]
    t, c = raw["t"][ids[rows]], raw["c"][ids[rows]]
    matrix = np.column_stack((base[rows], pressure(raw, t, c)))
    scores = infer(root, raw, ids, rows, matrix)
    eligible = scores[:, 1] > 0
    if len(rows) != 57385 or int(eligible.sum()) != 17889:
        raise ValueError("原趋势池或正式入围总数未复现")
    t, c, matrix = t[eligible], c[eligible], matrix[eligible]
    flags = signals(raw, t, c, matrix)
    plans, hits = rerank(raw["days"][t], raw["codes"][c], matrix, scores[eligible], flags)
    if plans["flow"] != frozen(root, PARENT_LEDGER)["plans"]["flow"]:
        raise ValueError("未复现原量价逐日首名")
    return Tape(raw), plans, hits


def impact(days: list[str], tape: Tape, picks: dict, hits: dict, changed: set[str]) -> dict:
    """分开统计形态命中、能改变首名与改选股实际获模拟成交。"""
    current = {d: picks[d] for d in days if d in picks}
    _, entries = simulate(days, current, tape, False, "base", horizons=dict.fromkeys(current, 5))
    return dict(hit_rows=sum(hits[d] for d in current), hit_days=sum(hits[d] > 0 for d in current),
                changed=len(changed.intersection(current)),
                changed_bought=sum(e["signal"] in changed for e in entries))


def study(root: Path) -> dict:
    """全部账户用同一交易日历和执行参数。结果仅包含脱敏统计。"""
    tape, plans, hits = prepare(root)
    _, _, refs = sources(root)
    base = plans["flow"]
    changed = {key: {d for d in base if base[d][0]["code"] != picks[d][0]["code"]}
               for key, picks in plans.items()}
    days = tape.raw["days"].tolist()
    segments, annual, failed = {}, {}, {}
    for start, stop in PERIODS:
        window = [d for d in days if start <= d < stop]
        segments[start] = segment = {}
        failed[start] = {}
        for key, picks in plans.items():
            reference = refs[start, "flow"][0] if key == "flow" else None
            row = path(window, tape, picks, changed[key], reference)
            row["candidates"] = sum(base[d][0]["size"] for d in window if d in base)
            row["multiple"] = sum(base[d][0]["size"] > 1 for d in window if d in base)
            if key in PATTERNS:
                row.update(impact(window, tape, picks, hits[key], changed[key]))
                failed[start][key] = ["改选平仓数" if s == "例外平仓数" else s
                                      for s in failures(segment["flow"], row)]
            row["changed_closed"] = row.pop("added_closed")
            segment[key] = row
    for year in (*FULL_YEARS, END[:4]):
        window = [d for d in days if d.startswith(year)]
        annual[year] = {k: path(window, tape, picks, changed[k], None)["total"] for k, picks in plans.items()}
    medians = {key: median(annual[y][key] for y in FULL_YEARS) for key in GROUPS}
    failed["median"] = {key: medians[key] < medians["flow"] for key in PATTERNS}
    return dict(revision="community-44", end=END, primary=PRIMARY, segments=segments, annual=annual,
                median=medians, failed=failed)


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
