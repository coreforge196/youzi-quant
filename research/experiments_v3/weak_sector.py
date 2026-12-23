"""实验 42。只读冻结的逐季模型与行情，比较弱市行业例外。输出只含聚合数字。"""
import hashlib
import json
from pathlib import Path
from statistics import median

import numpy as np

from anticipate import Tape
from efficiency_train import PARENT_MODEL
from flow_comparison import FULL_YEARS, sources
from forward_speed import RISK_FILE, RISK_HASH
from leader_features import FLOW, pressure
from leader_train import OUTPUT
from personal_audit import frozen
from regime_study import PERIODS
from regime_train import INPUT_HASH, SPEED_HASH
from short_flow import PARENT_LEDGER
from speed_train import COLUMNS, DATA, END, FILE, dataset, inputs
from stock_methods import trend
from style_study import account
from winner_exit import simulate
from youzi_quant.services.flow_score import predictions, rank

GROUPS = ("flow", "sector", "open", "only")
QUARTERS = tuple(f"{year}-{month:02d}-01" for year in range(2017, 2027) for month in (1, 4, 7, 10))
DIGESTS = {"anticipate-19.npz": INPUT_HASH, FILE: SPEED_HASH, RISK_FILE: RISK_HASH, OUTPUT: PARENT_MODEL}


def exception(breadth: float, industry: np.ndarray) -> np.ndarray:
    """输入为原始 float32 占比。比较边界时避免相减后末位误差导致恰好 20 个百分点被排除。"""
    floor = np.float32(max(.65, round(float(breadth), 7) + .20))
    return (np.float32(.30) <= breadth <= .50) & (industry >= floor) & np.isfinite(industry)


def checks(folds: list[dict]) -> None:
    """每个模型必须恰有 40 个连续季度，最后已知结局早于当季。"""
    if tuple(f["start"] for f in folds) != QUARTERS or any(f["last"] >= f["start"] for f in folds):
        raise ValueError("预测季缺失或训练标签越界")


def sample(raw: dict, ids: np.ndarray, x: np.ndarray, first: str = QUARTERS[0]) -> np.ndarray:
    """先按当日行业和趋势筛选，主板条件留给四组对照。"""
    days = raw["t"][ids]
    keep = (days >= np.searchsorted(raw["days"], first)) & (x[:, COLUMNS.index("industry")] > .50)
    selected = np.flatnonzero(keep)
    times = days[selected]
    for t in np.unique(times):
        start, end = np.searchsorted(times, [t, t + 1])
        section = selected[start:end]
        keep[section] = trend(raw, int(t), raw["c"][ids[section]])
    return np.flatnonzero(keep)


def infer(root: Path, raw: dict, ids: np.ndarray, rows: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    """复算原池已有预测，对弱市只使用各自季度的历史模型，不读未来收益标签。"""
    dates = raw["days"][raw["t"][ids]]
    observed = dates[rows]
    with (np.load(root / FILE, allow_pickle=False) as speed,
          np.load(root / RISK_FILE, allow_pickle=False) as risk,
          np.load(root / OUTPUT, allow_pickle=False) as leader):
        for archive in (speed, risk, leader):
            checks(json.loads(str(archive["folds"])))
        np.testing.assert_array_equal(speed["ids"], ids)
        np.testing.assert_array_equal(speed["days"], dates)
        np.testing.assert_array_equal(speed["codes"], raw["codes"][raw["c"][ids]])
        names = leader["names"].tolist()
        pos = names.index("flow")
        fast, loss, relative = speed["models"], risk["models"], leader["models"]
        if (len(fast), len(loss), len(relative)) != (80, 40, 40 * len(names)):
            raise ValueError("模型分组与季度个数不符")
        scores = np.full((len(rows), 4), np.nan)
        limits = np.searchsorted(observed, (*QUARTERS, "2027-01-01"))
        for i in range(len(QUARTERS)):
            block = slice(limits[i], limits[i+1])
            if limits[i] < limits[i+1]:
                models = [fast[2*i], fast[2*i+1], loss[i], relative[len(names)*i+pos]]
                scores[block] = predictions(models, matrix[block])
        if not np.isfinite(scores).all():
            raise ValueError("样本外评分缺失")
        original = np.column_stack((speed["scores"][rows], risk["scores"][rows]))
        np.testing.assert_allclose(scores[:, :3], original, rtol=0, atol=1e-12)
        old = leader["rows"]
        valid = dates[old] >= QUARTERS[0]
        strong = matrix[:, COLUMNS.index("breadth")] > .50
        np.testing.assert_array_equal(rows[strong], old[valid])
        np.testing.assert_allclose(scores[strong, 3], leader["scores"][valid, pos], rtol=0, atol=1e-12)
    return scores


def orders(dates: np.ndarray, codes: np.ndarray, matrix: np.ndarray, scores: np.ndarray) -> tuple[dict, dict]:
    """只对净增长为正者排名。强市完全共用原量价，例外日只取行业达标者中的第一。"""
    plans = {key: {} for key in GROUPS}
    sizes = {key: 0 for key in GROUPS}
    for day in np.unique(dates):
        start = np.searchsorted(dates, day, side="left")
        end = np.searchsorted(dates, day, side="right")
        block = slice(start, end)
        x = matrix[block]
        market = x[:, COLUMNS.index("breadth")]
        if not np.isfinite(market).all() or np.any(market != market[0]):
            raise ValueError("主板上涨占比缺失或不一致")
        selected = rank(codes[block], x, scores[block])
        if not selected.size:
            continue
        allowed = exception(market[0], x[:, COLUMNS.index("industry")])
        groups = {"open": selected}
        if market[0] > .50:
            groups.update(flow=selected, sector=selected)
        else:
            passed = selected[allowed[selected]]
            if passed.size:
                groups.update(sector=passed, only=passed)
        for key, choices in groups.items():
            i = int(start + choices[0])
            sizes[key] += len(choices)
            plans[key][str(day)] = [dict(day=str(day), code=str(codes[i]), risk=3,
                                        price=round(float(matrix[i, COLUMNS.index("price")]), 2),
                                        score=float(scores[i, 3]), size=len(choices))]
    return plans, sizes


def prepare(root: Path) -> tuple[Tape, dict, dict]:
    """逐个核对只读本地档案。特征和报价都沿用旧行情时界。"""
    for filename, expected in DIGESTS.items():
        with (root / filename).open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                raise ValueError(f"{filename} 和冻结版本不同")
    raw = dataset(root)
    ids, base = inputs(raw)
    rows = sample(raw, ids, base)
    t, c = raw["t"][ids[rows]], raw["c"][ids[rows]]
    matrix = np.column_stack((base[rows], pressure(raw, t, c)))
    if matrix.shape[1] != len(COLUMNS + FLOW):
        raise ValueError("量价输入列数不符")
    scores = infer(root, raw, ids, rows, matrix)
    plans, sizes = orders(raw["days"][t], raw["codes"][c], matrix, scores)
    sample_counts = dict(quarters=len(QUARTERS), confirmed=len(rows), positive=sizes,
                         strong=int(np.sum(matrix[:, COLUMNS.index("breadth")] > .5)))
    return Tape(raw), plans, sample_counts


def path(days: list[str], tape: Tape, orders: dict, added: set[str], ref: list | None) -> dict:
    """单仓回放并核对现有账本，检查每笔买入都严格在信号后首个交易日。"""
    picks = {d: orders[d] for d in days if d in orders}
    hold = dict.fromkeys(picks, 5)
    row, runs = account(days, tape, picks, hold, ref)
    repeated, entries = simulate(days, picks, tape, False, "base", horizons=hold)
    if repeated != runs[0] or any(tape.days[e["entry"]] != tape.days[e["signal"]] + 1 for e in entries):
        raise ValueError("交易日或账户无法复现")
    out = {k: row[k] for k in ("total", "stress", "drawdown", "win", "trimmed", "closed", "remaining")}
    out.update(row["orders"], signals=len(picks), first_signal=next(iter(picks), None),
               first_entry=entries[0]["entry"] if entries else None,
               added_closed=sum(t["signal"] in added for t in runs[0]["trades"]))
    return out


def failures(base: dict, main: dict) -> list[str]:
    """各段分别按预先登记条件判断，不能用增加的交易数量替代净收益。"""
    checks = {
        "标准净收益": main["total"] > max(0., base["total"]),
        "压力净收益": main["stress"] > max(0., base["stress"]),
        "最大回撤": main["drawdown"] >= base["drawdown"],
        "胜率": main["win"] is not None and main["win"] >= base["win"],
        "平仓数": main["closed"] >= 40,
        "例外平仓数": main["added_closed"] >= 10,
        "剔除三笔": main["trimmed"] > 0,
    }
    return [name for name, passed in checks.items() if not passed]


def study(root: Path) -> dict:
    """复核原完整信号与两段账户，输出只含脱敏汇总。"""
    tape, plans, counts = prepare(root)
    # 实验 39 的账本在同一信号上附加了风格分组。首名直接对照实验 29 的原始记录。
    _, _, references = sources(root)
    if plans["flow"] != frozen(root, PARENT_LEDGER)["plans"]["flow"]:
        raise ValueError("未复现原量价全部首名")
    days = tape.raw["days"].tolist()
    segments, annual, failed = {}, {}, {}
    added = {key: plans[key].keys() - plans["flow"].keys() for key in GROUPS}
    for start, stop in PERIODS:
        window = [d for d in days if start <= d < stop]
        segments[start] = segment = {}
        for key in GROUPS:
            ref = references[start, "flow"][0] if key == "flow" else None
            segment[key] = path(window, tape, plans[key], added[key], ref)
        failed[start] = failures(segment["flow"], segment["sector"])
    for year in (*FULL_YEARS, END[:4]):
        window = [d for d in days if d.startswith(year)]
        annual[year] = {}
        for key in GROUPS:
            row = path(window, tape, plans[key], added[key], None)
            annual[year][key] = row["total"]
    medians = {key: median(annual[y][key] for y in FULL_YEARS) for key in GROUPS}
    failed["median"] = medians["sector"] < medians["flow"]
    return dict(revision="weak-sector-42", end=END, counts=counts, segments=segments,
                annual=annual, median=medians, failed=failed)


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
