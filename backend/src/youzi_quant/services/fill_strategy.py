"""实验 82 的末季选股。强市用季初锁定的强中择优，弱市只开放行业补位。"""

import hashlib
import json
from datetime import date
from pathlib import Path

import lightgbm as lgb
import numpy as np

from youzi_quant.services import flow_score, strength_preview
from youzi_quant.services.flow_explanation import explain_ranking
from youzi_quant.services.flow_features import CORE, FLOW

DIGESTS = {"2026Q4": "140013b2786d4fc681af137f9854a1d4ac0a9c127485700d3ac0839a62661e32"}
FIELDS = CORE + FLOW + ("weekday", "calendar_day")
START = "2026-12-18"


def load(root: Path, version: str) -> dict:
    """组合指纹同时绑定上一季选定的排序来源和两份既有模型。"""
    digest = DIGESTS.get(version)
    if not digest:
        raise ValueError("缺少当季逆势补位模型，不沿用上一季度")
    try:
        payload = (root / f"fill-{version}.json").read_bytes()
        strength = (root / f"strength-{version}.json").read_bytes()
    except OSError as error:
        raise ValueError("逆势补位模型包不完整，暂停选股") from error
    if hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError("逆势补位模型指纹不符，暂停选股")
    pack = json.loads(payload)
    if (
        pack["revision"] != "period-sector-82"
        or pack["quarter"] != version
        or pack["source"] != "learned"
        or pack["through"] != "2026-09-30"
        or pack["trained_through"] > pack["through"]
        or pack["flow"] != flow_score.DIGESTS.get(version)
        or pack["strength"] != strength_preview.PACKAGES.get(version)
        or hashlib.sha256(strength).hexdigest() != pack["strength"]
    ):
        raise ValueError("季度来源或强势模型指纹不符，暂停选股")
    return pack


def resilient(matrix: np.ndarray) -> np.ndarray:
    """在趋势合格池中识别逆势收强的量价组合，只供观察复核。"""
    return (
        (matrix[:, CORE.index("industry")] > .50)
        & (matrix[:, CORE.index("change")] > 0)
        & (matrix[:, CORE.index("location")] > .50)
        & (matrix[:, CORE.index("up_amount_share")] > .50)
    )


def observation_order(codes: np.ndarray, amount: np.ndarray, scores: np.ndarray) -> np.ndarray:
    """同日观察先看周月较低分，同分时按成交额降序、代码升序。"""
    return np.lexsort((codes, -amount, -scores))


def paused(breadth: float) -> bool:
    """按正式模型边界判断主板是否暂停补位。"""
    return bool(np.float32(breadth) < np.float32(0.30))


def industry_floor(breadth: float) -> float:
    """弱市的行业相对强度下限，沿用训练矩阵的单精度边界。"""
    return max(0.65, round(float(np.float32(breadth)), 7) + 0.20)


def allowed(breadth: float, industry: float) -> bool:
    """按原训练矩阵的单精度边界判断，恰好相差二十个百分点也允许。"""
    market = np.float32(breadth)
    threshold = np.float32(industry_floor(breadth))
    return bool(
        np.float32(0.30) <= market <= 0.50 and np.isfinite(industry) and np.float32(industry) >= threshold
    )


def weak_scores(pack: dict, day: str, x: np.ndarray) -> tuple[np.ndarray, list]:
    """取周月预测中的较小值，用该行实际限制排名的模型解释分数。"""
    stamp = date.fromisoformat(day)
    matrix = np.column_stack((x, np.full(len(x), stamp.weekday()), np.full(len(x), stamp.day)))
    predicted = []
    for key in ("week", "month"):
        booster = lgb.Booster(model_str=pack[key])
        if booster.feature_name() != list(FIELDS):
            raise ValueError("逆势补位输入字段不符")
        predicted.append(booster.predict(matrix, num_threads=2))
    values = np.column_stack(predicted)
    if not np.isfinite(values).all():
        raise ValueError("逆势补位评分缺失")
    chosen = values.argmin(axis=1)
    attrs = [None] * len(matrix)
    for j, key in enumerate(("week", "month")):
        indices = np.flatnonzero(chosen == j)
        if indices.size:
            details = explain_ranking(pack[key], matrix[indices], values[indices, j], fields=FIELDS)
            for i, detail in zip(indices, details, strict=True):
                attrs[i] = detail
    return values.min(axis=1), attrs


def evaluate(root: Path, day: str, listed: set[str]) -> tuple[dict, list[dict]]:
    """选股、候选明细和盘中模拟买入统一使用这一份正式排名。"""
    result, items, codes, matrix, scores = flow_score.candidate_inputs(root, day, listed)
    pack = load(root, result["quarter"])
    breadth = result["breadth"]
    by_code = {row["code"]: row for row in items}
    strong = breadth > 0.50
    result.update(
        strategy="fill",
        branch="strength" if strong else "sector",
        trained_through=max(result["trained_through"], pack["through"]),
        pick=None,
        eligible=0,
    )
    ranked = []
    if strong:
        board = strength_preview.rank_pool(strength_preview.load(root, day), items, codes, matrix, scores)
        for item in board:
            row = by_code[item.code]
            row.update(score=item.score, attribution=item.attribution)
            ranked.append(row)
        reason = "主板上涨过半，但没有同时通过强势蓄势与净增长筛选的股票"
    else:
        reason = (
            "主板上涨不足 30%，暂停补位"
            if paused(breadth)
            else "没有同时通过强行业、趋势和周月净增长筛选的股票"
        )
        # 原量价分只用于原策略，未进入周月模型的股票不能沿用其分数和淘汰原因。
        for row in items:
            row.update(rank=None, score=None, growth=None, attribution=None, state="filtered", sector_stage="outside")
            sector = row["sector"]
            if sector is None or not row["trend"]:
                continue
            if np.float32(sector) < np.float32(industry_floor(breadth)):
                row["reason"] = f"行业上涨占比 {sector:.2%}，低于补位要求 {industry_floor(breadth):.2%}"
            elif not allowed(breadth, sector):
                row.update(state="watch", sector_stage="paused", reason="行业和趋势达标，主板上涨不足 30%，暂停补位")
            else:
                row["sector_stage"] = "scored"
        idx = np.array([i for i in scores if allowed(breadth, matrix[i, CORE.index("industry")])], dtype=int)
        if idx.size:
            x = matrix[idx]
            growth, attrs = weak_scores(pack, day, x)
            values = np.asarray([scores[i] for i in idx], dtype=float)
            values[:, 1] = values[:, 3] = growth
            for j, i in enumerate(idx):
                row = by_code[codes[i]]
                row.update(growth=float(growth[j]), score=float(growth[j]), attribution=attrs[j])
                if growth[j] <= 0:
                    row.update(state="filtered", reason="周、月扣费净增长预测未同时为正")
            ranked = [by_code[codes[idx[j]]] for j in flow_score.rank(codes[idx], x, values)]
    selected = {r["code"] for r in ranked}
    for row in items:
        if row["code"] in selected:
            continue
        row["rank"] = None
        if strong and row["state"] in ("eligible", "watch"):
            row.update(state="watch", reason="未通过强势蓄势条件", score=None, attribution=None)
    for place, row in enumerate(ranked, 1):
        source = "强中择优" if strong else "行业补位"
        rule = (
            "强势蓄势达标，预测扣费净增长为正"
            if strong
            else "行业领先主板至少 20 个百分点，周月扣费净增长预测均为正"
        )
        message = (
            f"{source} · 主板上涨占比 {breadth:.2%}，行业上涨占比 {row['sector']:.2%}，"
            f"{rule}，排名第 {place} / {len(ranked)}"
        )
        row.update(rank=place, state="eligible", reason=message)
    if ranked:
        top = ranked[0]
        pick = {k: top[k] for k in ("code", "name", "price", "score", "growth", "sector", "reason")}
        result.update(pick=pick, eligible=len(ranked))
        reason = top["reason"]
    elif items:
        # 只保留同批次可见初筛股的特征，供展示接口使用，不写入冻结信号。
        positions = {code: i for i, code in enumerate(codes)}
        support = resilient(matrix) if paused(breadth) else None
        for row in items:
            values = matrix[positions[row["code"]], :len(CORE)]
            row["daily_features"] = [float(v) if np.isfinite(v) else None for v in values]
            index = positions[row["code"]]
            if support is not None and row["trend"] and support[index]:
                row["weak_watch"] = {
                    "location": float(values[CORE.index("location")]),
                    "up_amount_share": float(values[CORE.index("up_amount_share")]),
                }
            if row.get("sector_stage") == "paused" or "weak_watch" in row:
                # 独立复核仅在用户读取候选时执行，禁止进入首名快照和自动买入。
                row["review_features"] = [
                    float(v) if np.isfinite(v) else None for v in matrix[positions[row["code"]]]
                ]
    result["reason"] = reason
    items.sort(key=lambda r: (r["rank"] is None, r["rank"], r["code"]))
    return result, items
