"""无正式入选时的每日候选。排序不修改交易信号。"""

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING

import lightgbm as lgb
import numpy as np

from youzi_quant.services.flow_features import CORE

if TYPE_CHECKING:
    from youzi_quant.services.flow_selection import FlowCandidate

MODEL = "daily-strength-2026Q4.txt"
DIGEST = "08d2b3c6f90cfbb9325b771b19647c3b018ebb4ae93f8509ae4228dd4a3838bd"


def rank(
    codes: np.ndarray, x: np.ndarray, scores: np.ndarray, *, prefer_active: bool = True
) -> tuple[np.ndarray, np.ndarray]:
    """强势组优先，分数与成交额相同时按代码稳定排序。"""
    if (
        x.shape != (len(codes), len(CORE))
        or scores.shape != codes.shape
        or not np.isfinite(scores).all()
    ):
        raise ValueError("每日排名输入异常")
    amount = x[:, CORE.index("amount")]
    active = (
        (x[:, CORE.index("active_days")] >= 2)
        & (x[:, CORE.index("r20")] >= 0)
        & (x[:, CORE.index("up_amount_share")] > 0.5)
        & (amount >= 1)
    )
    keys = (codes, -amount, -scores)
    return np.lexsort((*keys, ~active) if prefer_active else keys), active


def preview(root: Path, day: str, items: list["FlowCandidate"]) -> list[dict]:
    """只给已核验可见股票打分。独立模型严格限制在对应季度。"""
    if not "2026-10-01" <= day < "2027-01-01":
        raise ValueError("缺少当季每日排名模型")
    payload = (root / MODEL).read_bytes()
    if hashlib.sha256(payload).hexdigest() != DIGEST:
        raise ValueError("每日排名模型校验失败")
    model = lgb.Booster(model_str=payload.decode())
    if model.feature_name() != list(CORE):
        raise ValueError("每日排名因子不一致")
    visible = np.array([item.code for item in items])
    if len(set(visible)) != len(items) or any(
        item.state == "eligible" for item in items
    ):
        raise ValueError("每日候选重复或存在正式入选")
    x = np.asarray([item.daily_features for item in items], dtype=np.float32)
    if x.shape != (len(items), len(CORE)) or not len(items):
        raise ValueError("每日排名输入不完整")
    scores = model.predict(x, num_threads=2)
    order, active = rank(visible, x, scores)
    result = []
    for place, i in enumerate(order[:5], 1):
        fields = dict(zip(CORE, x[i], strict=True))
        group = "强势优先" if active[i] else "相对领先"
        reason = (
            f"{group} · 近20日放量强势 {int(fields['active_days'])} 天，"
            f"涨跌 {fields['r20']:+.2%}，上涨日成交额占比 {fields['up_amount_share']:.1%}，"
            f"当日成交 {fields['amount']:.2f} 亿"
        )
        row = items[i].model_dump(include={"code", "name", "price", "change", "closes"})
        result.append(dict(row, rank=place, score=float(scores[i]), reason=reason))
    return result
