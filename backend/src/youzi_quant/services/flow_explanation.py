"""只解释同日量价排序分，与入选条件、模拟成交分开。"""
import logging

import lightgbm as lgb
import numpy as np
from pydantic import BaseModel, ConfigDict

from youzi_quant.services.flow_features import CORE, FLOW


class Factor(BaseModel):
    """特征值使用展示单位，贡献保留量价分的原始单位。"""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    name: str
    value: float | None
    unit: str
    contribution: float


class Attribution(BaseModel):
    """同一股票的所有特征贡献加模型基准分，应还原当日量价分。"""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    base: float
    factors: list[Factor]


# 使用模型字段名关联展示含义，禁止只凭列号猜测指标。
LABELS = {
    "price": ("收盘价", "元"),
    "change": ("当日涨跌", "%"),
    "r5": ("近五日涨跌", "%"),
    "r20": ("近二十日涨跌", "%"),
    "amount": ("当日成交额", "亿元"),
    "multiple": ("当日量 / 前五日均量", "倍"),
    "dry": ("近五日量 / 此前五日量", "倍"),
    "spread": ("当日振幅", "%"),
    "location": ("日内收盘位置", "%"),
    "gap": ("开盘跳空", "%"),
    "ma5": ("五日线乖离", "%"),
    "ma20": ("二十日线乖离", "%"),
    "peak": ("距此前二十日最高收盘价", "%"),
    "caps": ("近二十日涨停次数", "次"),
    "k": ("KDJ · K", ""),
    "d": ("KDJ · D", ""),
    "j": ("KDJ · J", ""),
    "macd": ("MACD 柱 / 收盘价", "%"),
    "macd_delta": ("MACD 柱变化 / 收盘价", "%"),
    "breadth": ("主板上涨占比", "%"),
    "limits": ("主板当日涨停数", "只"),
    "industry": ("行业上涨占比", "%"),
    "active_days": ("近二十日涨幅≥3%且成交额≥1亿", "天"),
    "up_amount_share": ("近二十日上涨成交额占比", "%"),
    "range_ratio": ("近五日 / 此前五日平均振幅", "倍"),
    "active_age": ("距上次强涨天数（20 表示窗口内无）", "天"),
    "relative_industry": ("行业与主板上涨占比差", "百分点"),
    "body": ("当日实体涨跌 / 昨收", "%"),
    "close_pressure": ("五日成交额加权收盘位置", "%"),
    "up_share_change": ("五日上涨成交额占比变化", "百分点"),
    "amount_ratio": ("近三日 / 此前七日平均成交额", "倍"),
    "recent_range": ("近三日 / 此前七日平均振幅", "倍"),
    "lower_shadow": ("五日平均下影占比", "%"),
    "prior_surge": ("此前第 5 至 19 个交易日最大涨幅", "%"),
}


STRONG_LABELS = {
    "burst_days": ("近十五日放量强势日", "天"),
    "amount5_yi": ("五日平均成交额", "亿元"),
    "from_high20": ("距二十日最高收盘回落", "%"),
    "peer_fraction": ("同行名次占可比数量", "%"),
}


def _factor(key: str, raw: float, contribution: float) -> Factor:
    calendar = {"weekday":("星期（周一为 0）",""),"calendar_day":("月内日期","日")}
    if key in calendar:
        name, unit = calendar[key]
    else:
        name, unit = LABELS[key] if key in LABELS else STRONG_LABELS[key]
    scale = 100 if unit in ("%", "百分点") else 1
    value = float(raw) * scale if np.isfinite(raw) else None
    return Factor(name=name, value=value, unit=unit, contribution=float(contribution))


def explain_ranking(content: str, matrix: np.ndarray, scores: np.ndarray, *,
                    fields: tuple[str, ...] = CORE + FLOW) -> list[Attribution]:
    """用排序树的 TreeSHAP 还原实际分数，拒绝错列或不同评分版本的结果。"""
    booster = lgb.Booster(model_str=content)
    if booster.feature_name() != list(fields) or matrix.shape != (len(scores), len(fields)):
        raise ValueError("量价解释与特征列不匹配")
    phi = booster.predict(matrix, pred_contrib=True, num_threads=2)
    if (phi.shape != (len(scores), len(fields) + 1) or not np.isfinite(phi).all()
            or not np.allclose(phi.sum(axis=1), scores, atol=1e-8, rtol=1e-8)):
        raise ValueError("因子贡献无法还原量价分")
    result = []
    for values, parts in zip(matrix, phi, strict=True):
        factors = [_factor(key, value, weight)
                   for key, value, weight in zip(fields, values, parts[:-1], strict=True)]
        factors.sort(key=lambda item: -abs(item.contribution))
        result.append(Attribution(base=float(parts[-1]), factors=factors))
    return result


def candidate_attributions(models: list[str], indices: np.ndarray, matrix: np.ndarray,
                           scores: np.ndarray) -> dict[int, Attribution]:
    """展示层的解释失败时保留原始评分，不显示猜测的影响或权重。"""
    if len(models) != 4:
        return {}
    try:
        details = explain_ranking(models[3], matrix, scores)
    except (ValueError, lgb.basic.LightGBMError):
        logging.getLogger(__name__).warning("量价因子贡献校验失败，已隐藏本批解释")
        return {}
    return dict(zip(indices.tolist(), details, strict=True))
