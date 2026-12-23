"""强中择优只读观察。主板广度不合格时允许核对分数，绝不生成买入指令。"""
from datetime import date
import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
from pydantic import BaseModel, ConfigDict

from youzi_quant.services import flow_score
from youzi_quant.services.flow_explanation import Attribution, STRONG_LABELS, explain_ranking
from youzi_quant.services.flow_features import CORE, FLOW

FIELDS = CORE + FLOW + tuple(STRONG_LABELS)
PACKAGES = {"2026Q4": "b32bb3a82771c9575eece85166b9c7beec94bdee5cd03fac6dd9463007079cc5"}


class RankedStock(BaseModel):
    """名次只在当日可比池中有效，原量价名次用于对照。"""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    code: str
    name: str
    price: float
    change: float
    rank: int
    flow_rank: int
    score: float
    industry_rank: int
    industry_size: int
    burst_days: int
    attribution: Attribution


class Preview(BaseModel):
    """与模拟账户无关联的末季评分结果。"""

    ready: bool
    day: str | None
    reason: str
    quarter: str | None = None
    trained_through: str | None = None
    samples: int = 0
    fields: int = len(FIELDS)
    strong: int = 0
    breadth: float | None = None
    items: list[RankedStock] = []


def load(root: Path, day: str) -> dict:
    """仅接受当前自然季度已核验的本地包，不能跨季复用。"""
    target = date.fromisoformat(day)
    offset = (target.month - 1) // 3
    quarter = f"{target.year}Q{offset + 1}"
    start = target.replace(month=1 + offset * 3, day=1).isoformat()
    if quarter not in PACKAGES:
        raise ValueError(f"{quarter} 暂无已核验的强中择优模型")
    try:
        blob = (root / f"strength-{quarter}.json").read_bytes()
    except OSError as error:
        raise ValueError(f"缺少 {quarter} 强中择优模型包，请按项目说明导出") from error
    if hashlib.sha256(blob).hexdigest() != PACKAGES[quarter]:
        raise ValueError("强中择优模型包校验失败，暂停显示评分")
    pack = json.loads(blob)
    if (pack["revision"] != "strength-rank-60" or pack["quarter"] != quarter
            or pack["start"] != start or pack["trained_through"] >= start):
        raise ValueError("强中择优模型版本或时界不符")
    return pack


def rank_pool(pack: dict, items: list[dict], codes: np.ndarray, x: np.ndarray,
              scores: dict) -> list[RankedStock]:
    """复用原入围和同分顺序。观察股与正式股不会混在同一个信号日。"""
    booster = lgb.Booster(model_str=pack["model"])
    if booster.feature_name() != list(FIELDS):
        raise ValueError("强中择优模型特征不符")
    pool = [row for row in items if row["strength"]["matched"] and row["state"] in ("eligible", "watch")]
    if not pool:
        return []
    idx = np.searchsorted(codes, [row["code"] for row in pool])
    if (np.any(idx >= len(codes)) or len({row["state"] for row in pool}) != 1
            or any(codes[i] != row["code"] or i not in scores or scores[i][1] <= 0 or not row["rank"]
                   for row, i in zip(pool, idx, strict=True))):
        raise ValueError("强势与原量价候选未对齐")
    evidence = [row["strength"] for row in pool]
    extra = [(r["burst_days"], r["amount5"], r["distance"], r["industry_rank"] / r["industry_size"])
             for r in evidence]
    matrix = np.column_stack((x[idx], extra))
    values = np.array([scores[i] for i in idx], dtype=float)
    values[:, 3] = booster.predict(matrix, num_threads=2)
    details = explain_ranking(pack["model"], matrix, values[:, 3], fields=FIELDS)
    sequence = flow_score.rank(codes[idx], x[idx], values)
    results = []
    for position, j in enumerate(sequence, 1):
        row, info = pool[j], evidence[j]
        results.append(RankedStock(code=row["code"], name=row["name"], price=row["price"], change=row["change"],
                                   rank=position, flow_rank=row["rank"], score=float(values[j, 3]),
                                   industry_rank=info["industry_rank"], industry_size=info["industry_size"],
                                   burst_days=info["burst_days"], attribution=details[j]))
    return results


def preview(root: Path, day: str, listed: set[str]) -> tuple[dict, Preview]:
    """用当前可见股票重算，只展示研究分数。"""
    pack = load(root, day)
    original, items, codes, matrix, scores = flow_score.candidate_inputs(root, day, listed)
    ranked = rank_pool(pack, items, codes, matrix, scores)
    return original, Preview(
        ready=True, day=day, quarter=pack["quarter"], trained_through=pack["trained_through"],
        samples=pack["samples"], strong=sum(row["strength"]["matched"] for row in items),
        breadth=original["breadth"], items=ranked,
        reason=original["reason"] if not original["pick"] else "",
    )
