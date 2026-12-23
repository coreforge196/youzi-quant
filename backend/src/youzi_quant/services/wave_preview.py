"""只读短线研究列表，与正式模型首名和模拟委托隔离。"""
import hashlib
import json
from pathlib import Path
from typing import NamedTuple

import lightgbm as lgb
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from youzi_quant.repositories.flow_bars import read
from youzi_quant.services import coil, flow_score, wave
from youzi_quant.services.flow_features import extend, features

DIGEST = "d5d171a372118b66319862ca6bab9c54b87b7c79852523c730cdad22096567d2"


class Match(BaseModel):
    """同一股票只占一行，可命中多个形态。"""
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    code: str
    name: str
    price: float
    change: float
    rank: int
    models: list[str]
    reason: str


class CoilWatch(BaseModel):
    """当日独立回踩观察，不生成模型排名。"""
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    code: str
    name: str
    price: float
    change: float
    amount: float
    ratio: float
    draw: float
    active: int


class Preview(BaseModel):
    """未核验时保留明确错误，不得使用上次列表。"""
    ready: bool
    reason: str = ""
    trained_through: str | None = None
    coils: list[CoilWatch] | None = None
    items: list[Match] = Field(default_factory=list)


class Snapshot(NamedTuple):
    """两种观察共用一批日线，防止跨日混用。"""
    bars: dict
    codes: np.ndarray
    sector: np.ndarray
    names: dict[str, str]
    trace: list[np.ndarray]
    selected: np.ndarray
    x: np.ndarray
    breadth: float


def snapshot(root: Path, day: str) -> Snapshot:
    """在原主板上放开低量比约束。"""
    base, warm = flow_score.load_package(root, day)
    rows, names = read(root, base["anchor"], day)
    trace = []
    bars, state, codes, sector = extend(warm, rows, trace=trace)
    if len(trace) < 21:
        raise ValueError("收盘指标历史不足 21 日")
    selected, x, _, breadth = features(bars, state, codes, sector, [], research_pool=True)
    return Snapshot(bars, codes, sector, names, trace, selected, x, breadth)


def candidates(root: Path, day: str, source: Snapshot | None = None) -> tuple[np.ndarray, dict, np.ndarray]:
    """以完整研究池计算三种形态。"""
    bars, codes, _, names, trace, selected, x, _ = source or snapshot(root, day)
    j = np.searchsorted(codes, selected)
    values = [bars[k][-21:, j].T for k in ("close", "prev", "amount")]
    tags, matrix = wave.inputs(x, *values, np.stack(trace[-21:])[:, j].T)
    keep = tags.any(axis=1)
    return selected[keep], names, matrix[keep]


def coil_watches(source: Snapshot, listed: set[str]) -> list[CoilWatch]:
    """用相同日线和在市名单独立观察，只按当日成交额和代码排序。"""
    j = np.searchsorted(source.codes, source.selected)
    values = [source.bars[k][-11:, j].T for k in ("close", "prev", "amount")]
    match, matrix = coil.identify(source.x[:, :22], *values)
    result = []
    for index in np.flatnonzero(match):
        code = str(source.selected[index])
        name = source.names.get(code, "")
        if not flow_score._visible(code, name, listed):
            continue
        row = matrix[index]
        result.append(CoilWatch(
            code=code, name=name, price=round(float(row[0]), 2), change=float(row[1]),
            amount=float(values[2][index, -1])/1e8, ratio=float(row[5]),
            draw=float(row[-1]), active=int(row[-2]),
        ))
    return sorted(result, key=lambda item: (-item.amount, item.code))


def describe(x: np.ndarray) -> str:
    """列明触发项，数据均为信号日已知值。"""
    reasons = []
    if x[-3]:
        reasons.append(f"绿柱双缩，量比 {x[5]:.2f}，均线靠拢，近 20 日强势 {int(x[22])} 次")
    if x[-2]:
        reasons.append(f"回踩后站上五日线，MACD 再次金叉，行业上涨 {x[21]:.1%}")
    if x[-1]:
        reasons.append(f"突破前 20 日最高收盘，量比 {x[5]:.2f}，行业上涨 {x[21]:.1%}，近 20 日涨停 {int(x[13])} 次、强势 {int(x[22])} 次")
    return "。".join(reasons)


def preview(root: Path, day: str, listed: set[str], source: Snapshot | None = None) -> Preview:
    """校验模型后展示全部在市命中，无最低分、数量或自动下单限制。"""
    if not "2026-10-01" <= day < "2027-01-01":
        return Preview(ready=False, reason="本季度研究排序尚未核验")
    path = root / "wave-2026Q4.json"
    blob = path.read_bytes() if path.is_file() else b""
    if hashlib.sha256(blob).hexdigest() != DIGEST:
        return Preview(ready=False, reason="本地短线研究包缺失或校验失败")
    pack = json.loads(blob)
    if pack["quarter"] != "2026Q4" or pack["trained_through"] >= "2026-10-01":
        raise ValueError("短线模型训练时界异常")
    codes, names, x = candidates(root, day, source)
    result = Preview(ready=True, trained_through=pack["trained_through"])
    if not len(codes):
        return result
    model = lgb.Booster(model_str=pack["model"])
    if model.feature_name() != list(wave.FIELDS):
        raise ValueError("短线模型特征不一致")
    scores = model.predict(x, num_threads=2)
    if not np.isfinite(scores).all():
        raise ValueError("短线模型评分无效")
    for j in wave.order(codes, x, scores):
        code = str(codes[j])
        if not flow_score._visible(code, names.get(code, ""), listed):
            continue
        models = [name for name, hit in zip(wave.NAMES, x[j, -3:], strict=True) if hit]
        result.items.append(Match(code=code, name=names[code], price=round(float(x[j, 0]), 2),
                                  change=float(x[j, 1]), rank=len(result.items)+1,
                                  models=models, reason=describe(x[j])))
    return result
