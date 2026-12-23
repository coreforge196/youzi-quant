"""逆势补位 · 智能止盈。仅处理本机模拟盘新建的首名持仓。"""

import hashlib
import logging
import sqlite3
from datetime import date
from pathlib import Path

import lightgbm as lgb
import numpy as np

from youzi_quant.services import flow_score
from youzi_quant.services.exit_features import FEATURES, environment, holding_features
from youzi_quant.services.short_portfolio import check_exit

logger = logging.getLogger(__name__)
VERSION = "official.shorten"
NAME = "逆势补位 · 智能止盈"
DIGESTS = {
    "2026Q4": {
        "gain": "b7ad9878c75029238063fccf99d96ecd7f96c01999add16036b85063ba8a9f8c",
        "sign": "d88801eb0dfa5e307f033078b5777859ef10c0102024a748d703d7681f28809a",
    }
}


def models(root: Path, day: str) -> dict[str, lgb.Booster]:
    """仅加载决策季冻结的文件，不允许跨季度沿用旧评分。"""
    stamp = date.fromisoformat(day)
    quarter = f"{stamp.year}Q{(stamp.month - 1) // 3 + 1}"
    if quarter not in DIGESTS:
        raise ValueError("缺少当季智能止盈模型")
    result = {}
    for name, expected in DIGESTS[quarter].items():
        content = (root / f"ma520-daily-hold-{name}-{quarter}.txt").read_bytes()
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError("智能止盈模型指纹异常")
        model = lgb.Booster(model_str=content.decode("utf-8"))
        if model.feature_name() != [*FEATURES, "age"]:
            raise ValueError("止盈特征与训练版本不一致")
        result[name] = model
    return result


def score(root: Path, day: str, code: str, state: dict) -> dict[str, float]:
    """买入日为零日。只从第 4 日及以前的已核验收盘和实际成交计算特征。"""
    pair = models(root, day)
    _, _, (raw, _, codes, _) = flow_score.prepare(root, day)
    j = int(np.searchsorted(codes, code))
    if j >= len(codes) or codes[j] != code or not raw["valid"][-1, j]:
        raise ValueError("持仓日线缺少延期资格")
    if raw["close"][-1, j] != state["close"] or len(state["path"]) != 5:
        raise ValueError("持仓与核验行情不一致")
    raw["status"] = raw["valid"]
    market = environment(raw)
    x = holding_features(raw, j, market, state["peak"], len(market) - 1, state["path"])
    values = np.array([[*x, 4]])
    scores = {
        key: float(model.predict(values, num_threads=2)[0])
        for key, model in pair.items()
    }
    if not np.isfinite(list(scores.values())).all():
        raise ValueError("智能止盈分数无效")
    return scores


def start(order: dict) -> dict:
    """保存买入时点的模拟计划，旧订单不补建。"""
    amount = order["price"] * order["shares"]
    return {
        "version": VERSION,
        "entry": order["settled"],
        "shares": order["shares"],
        "entry_value": amount,
        "value": amount,
        "risk": 3,
        "peak": 1.0,
        "due": 5,
        "age": -1,
        "path": [],
        "note": "买入当日，待收盘核验",
    }


def review(root: Path, code: str, state: dict, day: str, bar: dict) -> None:
    """先执行原止损与回撤判断，只在原本能延期的当晚使用双评分。"""
    if not bar["trading"]:
        state["path"].append(state["value"] / state["entry_value"])
        state["note"] = "停牌，保留原到期日"
        return
    if min(bar["close"], bar["pc"], bar["volume"]) <= 0:
        raise ValueError("持仓行情不完整，暂停模拟结算")
    if state["age"] < 4:
        state["note"] = "第 4 日收盘复核，止损与跟踪止盈优先"
    state["close"] = bar["close"]
    if state["age"] == 0:
        state["value"] = state["shares"] * bar["close"]
    else:
        state["value"] *= (bar["close"] / 100) / (bar["pc"] / 100)
    state["path"].append(state["value"] / state["entry_value"])
    check_exit(state, day)
    if state.get("trigger"):
        state["note"] = state["reason"] + "，等待下一可卖开盘"
        return
    if state["age"] != 4:
        return
    if state["value"] < 1.04 * state["entry_value"]:
        state["note"] = "第 4 日浮盈不足 4%，不延期"
        return
    if bar["st"]:
        state["note"] = "风险警示，不延期"
        return
    try:
        scores = score(root, day, code, state)
    except (OSError, ValueError, KeyError, sqlite3.Error, lgb.basic.LightGBMError):
        logger.warning(
            "智能止盈复核失败 %s %s，按第 5 日退出", day, code, exc_info=True
        )
        state["note"] = "当季模型或行情未通过核验，按第 5 日退出"
        return
    state["scores"] = scores
    if scores["gain"] > 0 and scores["sign"] > 0:
        state.update(due=8, note="增益与方向均为正，延至第 8 日")
    else:
        state["note"] = "增益与方向未同时为正，不延期"


def settle(root: Path, code: str, pos: dict, day: str, bar: dict) -> dict | None:
    """每日结算一次。已触发的卖出指令优先，受阻后仅在后续开盘重试。"""
    state = pos["exit_plan"]
    state["age"] += 1
    if (state["age"] == 0) != (state["entry"] == day) or day <= state.get("as_of", ""):
        raise ValueError("模拟止盈结算日不连续")
    state["as_of"] = day
    at_open = bool(state.get("trigger") or state.get("deferred"))
    if not at_open and state["age"] < state["due"]:
        review(root, code, state, day, bar)
        return None
    price = bar["opening"] if at_open else bar["close"]
    step = 5 if bar["st"] else 10
    floor = (bar["pc"] * (100 - step) + 50) // 100
    ceiling = (bar["pc"] * (100 + step) + 50) // 100
    if not bar["trading"] or not bar["volume"] or not floor < price < ceiling:
        state.update(deferred=True, note="停牌、无量或触及涨跌停，等待下一可卖开盘")
        return None
    reason = state.get("reason", f"第 {state['due']} 日到期")
    timing = "开盘" if at_open else "收盘"
    return {
        "code": code,
        "name": bar["name"],
        "side": "sell",
        "shares": pos["shares"],
        "limit": price,
        "source": "smart_exit",
        "day": day,
        "settled": day,
        "exit_plan": state.copy(),
        "reason": f"智能止盈 · {reason} · {timing}模拟成交",
    }
