"""实验 29 原量价。只接受已核验的收盘日，季度外暂停，未满足条件时返回空仓。"""
import base64
from datetime import date
import hashlib
import io
import json
from pathlib import Path
import sqlite3

import lightgbm as lgb
import numpy as np

from youzi_quant.repositories.flow_bars import read
from youzi_quant.screening.universe import board_reason, normalized, risk_name
from youzi_quant.services import flow_strength
from youzi_quant.services.community_patterns import readings
from youzi_quant.services.flow_explanation import candidate_attributions
from youzi_quant.services.flow_features import CORE, FLOW, extend, features, trend_checks

# 文件须由本地冻结研究包导出并经逐日首名复核。没有新季度核验包时不得复用旧包。
DIGESTS = {"2026Q4": "adf98a31eacdca3826c9921e34c82f69c5ac41fd229ea286beb6884ddaa525b8"}


def load_package(root: Path, day: str) -> tuple[dict, dict]:
    """先核对 SHA-256 与结算日期，再解析技术指标初值。"""
    target = date.fromisoformat(day)
    quarter = f"{target.year}Q{(target.month - 1) // 3 + 1}"
    if target.isoformat() != day or quarter not in DIGESTS:
        raise ValueError("当季原量价模型尚未核验，暂停选股")
    path = root / f"flow-{quarter}.json"
    if not path.is_file():
        raise ValueError("缺少当季原量价模型包，暂停选股")
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != DIGESTS[quarter]:
        raise ValueError("当季原量价模型包校验失败")
    model = json.loads(payload)
    if (model["quarter"] != quarter or model["start"] != f"{target.year}-{1 + (target.month-1)//3*3:02}-01"
            or not model["anchor"] <= model["trained_through"] < model["start"] <= day):
        raise ValueError("原量价模型训练日期异常")
    with np.load(io.BytesIO(base64.b64decode(model.pop("warmup"))), allow_pickle=False) as initial:
        warm = {key: initial[key] for key in initial.files}
    return model, warm


def predictions(models: list[str], matrix: np.ndarray) -> np.ndarray:
    """按实验顺序重建加速、净增长、亏损与同日量价排名四项分数。"""
    if len(models) != 4 or matrix.shape[1] != len(CORE + FLOW):
        raise ValueError("原量价模型字段不足")
    outputs = []
    for content, columns in zip(models, (CORE, CORE, CORE, CORE + FLOW), strict=True):
        model = lgb.Booster(model_str=content)
        if model.feature_name() != list(columns):
            raise ValueError("原量价模型字段错位")
        outputs.append(model.predict(matrix[:, :len(columns)], num_threads=2))
    scores = np.column_stack(outputs)
    if not np.isfinite(scores).all():
        raise ValueError("原量价模型分数缺失")
    return scores


def rank(codes: np.ndarray, matrix: np.ndarray, scores: np.ndarray) -> np.ndarray:
    """只在净增长为正的同行业及趋势合格池中排序，不用后续可买性递补。"""
    speed, growth, risk, flow = scores.T
    pool = np.flatnonzero(growth > 0)
    adjusted = speed - .5 * risk
    amount = matrix[:, CORE.index("amount")]
    order = np.lexsort((codes[pool], -amount[pool], -adjusted[pool], -flow[pool]))
    return pool[order]


def select(model: dict, day: str, codes: np.ndarray, matrix: np.ndarray, strong: np.ndarray,
           breadth: float, names: dict[str, str]) -> dict:
    """原量价分是同日相对排序依据，不能解释成单股的预期收益或胜率。"""
    industry = matrix[:, CORE.index("industry")]
    active = (industry > .5) & (matrix[:, CORE.index("breadth")] > .5) & strong
    result = dict(day=day, model="flow", quarter=model["quarter"], trained_through=model["trained_through"],
                  industry_as_of=model["anchor"], candidates=len(codes), breadth=breadth,
                  trend=int(active.sum()), eligible=0, pick=None)
    if breadth <= .5:
        return dict(result, reason=f"主板上涨占比 {breadth:.2%}，未超过 50%，本轮空仓")
    if not active.any():
        return dict(result, reason="没有股票同时通过行业上涨过半与趋势确认，本轮空仓")
    chosen, x = codes[active], matrix[active]
    scores = predictions(model["models"], x)
    ranked = rank(chosen, x, scores)
    if not ranked.size:
        return dict(result, reason="趋势合格股的预测扣费净增长均未超过零，本轮空仓")
    i = ranked[0]
    code = str(chosen[i])
    if code not in names or "退" in names[code]:
        return dict(result, reason="首名已不在可选股票范围，本轮不递补")
    price = round(float(x[i, CORE.index("price")]), 2)
    sector = float(x[i, CORE.index("industry")])
    change = float(x[i, CORE.index("r5")])
    reason = (f"主板上涨占比 {breadth:.1%}，同行业上涨占比 {sector:.1%}，该股近五日 {change:+.2%}。"
              f"满足至少三项趋势条件，预测扣费净增长为正，量价排名第 1 / {len(ranked)}")
    pick = dict(code=code, name=names[code], price=price, score=float(scores[i, 3]),
                growth=float(scores[i, 1]), reason=reason)
    return dict(result, eligible=len(ranked), pick=pick, reason=reason)


def prepare(root: Path, day: str) -> tuple[dict, dict[str, str], tuple]:
    """首名与只读明细共用同一个模型包、交易日历和向前截断的指标窗口。"""
    model, warm = load_package(root, day)
    rows, names = read(root, model["anchor"], day)
    return model, names, extend(warm, rows)


# 五个留出案例仅用于历史复现，不构成日常禁选名单。
HOLDOUTS = frozenset({"002467", "002086", "002724", "600376", "600719"})
FROZEN_END = "2026-12-17"


def exclusions(model: dict, day: str) -> list[str]:
    """保留冻结回测与模型中的其他排除项，日常按同一套风控重新初筛。"""
    return [code for code in model["exclude"] if day <= FROZEN_END or code not in HOLDOUTS]


def score(root: Path, day: str) -> dict:
    """读取本地市场数据，严格按指定日收盘截断。仅供下一交易日模拟观察。"""
    try:
        model, names, raw = prepare(root, day)
        return select(model, day, *features(*raw, exclusions(model, day)), names)
    except (OSError, sqlite3.Error, IndexError, KeyError, TypeError, lgb.basic.LightGBMError) as error:
        raise ValueError("原量价模型或日线不完整，暂停选股") from error


def _visible(code: str, name: str, listed: set[str]) -> bool:
    """日线特征已排除停牌及风险警示，再核对当前在市范围和简称。"""
    if code not in listed or not name or board_reason(code) or risk_name(name):
        return False
    text = normalized(name)
    return not any(mark in text for mark in ("基金", "ETF", "LOF", "REIT"))


def candidates(root: Path, day: str, listed: set[str]) -> tuple[dict, list[dict]]:
    """独立展示初筛明细。主板未过半也按实际市场特征评分，只作观察。"""
    result, items, _, _, _ = candidate_inputs(root, day, listed)
    return result, items


def candidate_inputs(root: Path, day: str, listed: set[str]) -> tuple[dict, list[dict], np.ndarray, np.ndarray, dict]:
    """保留同一次计算的特征与原预测供强势排序复用，不将中间矩阵发给前端。"""
    model, names, raw = prepare(root, day)
    codes, matrix, strong, breadth = features(*raw, exclusions(model, day))
    original = select(model, day, codes, matrix, strong, breadth, names)
    industry = matrix[:, CORE.index("industry")]
    visible = np.array([_visible(c, names.get(c, ""), listed) for c in codes], dtype=bool)
    active = np.flatnonzero(visible & strong & (industry > .5))
    scores, ranks, explanations = {}, {}, {}
    if active.size:
        x = matrix[active]
        values = predictions(model["models"], x)
        scores = dict(zip(active, values, strict=True))
        explanations = candidate_attributions(model["models"], active, x, values[:, 3])
        order = rank(codes[active], x, values)
        ranks = {active[i]: position for position, i in enumerate(order, 1)}

    # 连续满 21 日即可初筛，趋势确认另需 24 日，不能把缺数据解释为走弱。
    bars, state_data, universe, sectors = raw
    indices = np.searchsorted(universe, codes)
    lengths = state_data["length"][indices]
    checks = trend_checks(bars["close"], bars["high"])[:, indices]
    # 只对允许展示的初筛股计算附加形态，不改变原打分、冻结记录或自动买入信号。
    kept = np.flatnonzero(visible)
    strengths = flow_strength.measure(bars, sectors, indices[kept])
    high, low, close = (bars[key][-15:, indices[kept]].T for key in ("high", "low", "close"))
    dry = matrix[kept, CORE.index("dry")]
    patterns = readings(high, low, close, matrix[kept, CORE.index("multiple")], dry)
    items = []
    for position, i in enumerate(kept):
        code = str(codes[i])
        sector = float(industry[i]) if np.isfinite(industry[i]) else None
        growth = float(scores[i][1]) if i in scores else None
        score_value = float(scores[i][3]) if i in scores else None
        state = "filtered"
        failures = []
        change5 = float(matrix[i, CORE.index("r5")])
        multiple = float(matrix[i, CORE.index("multiple")])
        if sector is None:
            failures.append("缺少行业归属，无法核对行业涨跌")
        elif sector <= .5:
            failures.append("行业上涨占比未过半")
        if lengths[i] < 24:
            failures.append("连续行情不足 24 日，无法确认趋势")
        elif not strong[i]:
            failures.append("四项趋势条件未满足三项")
        if failures:
            reason = "，".join(failures)
        elif i not in ranks:
            reason = "预测扣费净增长未超过零"
        elif breadth > .5 and original["pick"] is None:
            reason = original["reason"]
        else:
            state = "watch" if breadth <= .5 else "eligible"
            reason = f"近五日 {change5:+.2%}，当日量为前五日均量的 {multiple:.2f} 倍"
        items.append(dict(
            code=code, name=names[code], price=round(float(matrix[i, CORE.index("price")]), 2),
            change=float(matrix[i, CORE.index("change")]), sector=sector, trend=bool(strong[i]),
            closes=(bars["close"][-21:, indices[i]] / 100).tolist() if lengths[i] >= 21 else [],
            change5=change5, multiple=multiple, ma20=float(matrix[i, CORE.index("ma20")]),
            peak=float(matrix[i, CORE.index("peak")]), checks=checks[:, i].tolist() if lengths[i] >= 24 else None,
            strength=strengths[position], attribution=explanations.get(i),
            patterns=dict(
                matched=[key for key, matches in patterns.flags.items() if matches[position]],
                width=float(patterns.width[position]) / 100,
                previous_min=float(patterns.previous_min[position]) / 100,
                ranges=patterns.ranges[position].tolist(),
                dry=float(dry[position]),
                ma10=float(patterns.ma10[position]) / 100,
                prior_ma10=float(patterns.prior_ma10[position]) / 100,
                low=float(low[position, -1]) / 100,
                prior_close=float(close[position, -2]) / 100,
            ),
            growth=growth, score=score_value, rank=ranks.get(i), state=state, reason=reason,
        ))
    items.sort(key=lambda row: (row["rank"] is None, row["rank"], row["code"]))
    if original["pick"] and (not items or items[0]["code"] != original["pick"]["code"]):
        raise ValueError("量价明细与首名不一致，暂停展示，不递补")
    return original, items, codes, matrix, scores
