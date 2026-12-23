"""启动排序持仓的单次卖点调整。模型仅学习已结算两条路径的收益差。"""

import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np
from anticipate import Tape
from desk_replay import buy_order, quarter, settle
from fill_factor_inputs import FILENAME
from fill_factors import START, activity
from holding_train import FIELDS, features
from regime_train import environment
from speed_train import DATA, dataset
from strength_timing import rolling
from weak_sector import DIGESTS
from youzi_quant.services.short_portfolio import CASH

ACTIONS = ("protect", "extend", "weak")
NAMES = {"protect": "动态止盈", "weak": "弱势退出", "extend": "强势续持"}
COLUMNS = FIELDS + START + ACTIONS
REFERENCE = "62b79eae1401a7f0034ee4067f3f68c8e4bf283f75c999babefd735fbdc7c9ed"
TRAINING = "start-exit-scores-v1.json"


def frozen(root: Path) -> tuple[dict, Tape]:
    """只读基线快照与上轮完整信号，后续各组不得自行挑选股票。"""
    blob = (root / "fill-factors-v1.json").read_bytes()
    if hashlib.sha256(blob).hexdigest() != REFERENCE:
        raise ValueError("启动排序研究信号已变化")
    with (root / "anticipate-19.npz").open("rb") as stream:
        if (
            hashlib.file_digest(stream, "sha256").hexdigest()
            != DIGESTS["anticipate-19.npz"]
        ):
            raise ValueError("原始研究行情版本不符")
    ref = json.loads(blob)
    if ref["daily"]["start_rank"].keys() != ref["daily"]["official"].keys():
        raise ValueError("信号日和正式策略未对齐")
    return ref, Tape(dataset(root))


def decision(tape: Tape, day: str, pos: dict, i: int) -> str | None:
    """第 i 日收盘后决策，i 为回放内日序，报价按交易日键取值。"""
    if (
        pos.get("trigger")
        or pos["deferred"]
        or pos.get("adjustment")
        or i >= pos["due"]
    ):
        return None
    raw = tape.raw
    idx = tape.days[day], tape.codes[pos["code"]]
    if raw["status"][idx] != 1:
        return None
    price, prev, high, low = (
        int(raw[k][idx]) for k in ("close", "prev", "high", "low")
    )
    if not 0 < low <= price <= high or prev <= 0:
        raise ValueError("收盘区间异常")
    location = (price - low) / (high - low) if high > low else 0.5
    age = i - pos["entered"]
    gain = pos["value"] / pos["entry_value"] - 1
    peak = pos["peak"] - 1
    eps = 1e-10
    if 0.03 - eps <= peak < 0.06 - eps and gain <= 0.5 * peak + eps:
        return "protect"
    if peak >= 0.06 - eps and 1 + gain <= 0.98 * pos["peak"] + eps and location <= 0.5:
        return "protect"
    if age >= 1 and gain <= -0.01 + eps and price < prev and location <= 1 / 3:
        return "weak"
    strong = (age == 4 and gain >= 0.02 - eps) or (age == 7 and gain >= 0.08 - eps)
    if strong and i + 1 == pos["due"] and price > prev and location >= 0.75:
        return "extend"
    return None


def adjust(pos: dict, day: str, action: str) -> None:
    """不覆盖已锁定的卖单。续持不放宽止损。"""
    if (
        action not in ACTIONS
        or pos.get("trigger")
        or pos["deferred"]
        or pos.get("adjustment")
    ):
        raise ValueError("不允许重复调整持仓")
    if action == "extend":
        pos["due"] = pos["entered"] + {5: 8, 8: 10}[pos["due"] - pos["entered"]]
    else:
        pos.update(trigger=day, reason=NAMES[action])
    pos["adjustment"] = action


def finish(
    tape: Tape, days: list[str], i: int, position: dict
) -> tuple[int, dict | None]:
    """复制当晚持仓，从次日继续沿用原撮合。只用于离线结算。"""
    pos = position.copy()
    for j in range(i + 1, len(days)):
        bar = tape.get((days[j], pos["code"]))
        if bar is None:
            break
        trade = settle(pos, days[j], j, bar, False, None)
        if trade:
            return j, trade
    return len(days), None


def decisions(
    tape: Tape, days: list[str], context: np.ndarray, t: int, c: int, launch: np.ndarray
) -> list:
    """只观察未改变的原仓位。备选卖法未来盈亏不影响当日是否生成样本。"""
    if t + 1 >= len(days) or quarter(days[t]) != quarter(days[t + 1]):
        return []
    code = str(tape.raw["codes"][c])
    order = {"code": code, "day": days[t], "price": int(tape.raw["close"][t, c]) / 100}
    budget = round(CASH * 100)
    pos = buy_order(
        order, tape.get((days[t + 1], code)), days[t + 1], t + 1, budget, False
    )
    if not pos:
        return []
    pending = []
    end, baseline = len(days), math.nan
    for i in range(t + 1, len(days)):
        day = days[i]
        bar = tape.get((day, code))
        if bar is None:
            break
        trade = settle(pos, day, i, bar, False, None)
        if trade:
            end, baseline = i, budget + round(trade["profit"] * 100)
            break
        action = decision(tape, day, pos, i)
        if action is None:
            continue
        x = (
            features(tape, context, i, c, pos)
            + launch.tolist()
            + [int(k == action) for k in ACTIONS]
        )
        alternative = pos.copy()
        adjust(alternative, day, action)
        last, changed = finish(tape, days, i, alternative)
        amount = budget + round(changed["profit"] * 100) if changed else math.nan
        pending.append((i, (days[t], code, day, action), x, last, amount))
    return [
        (i, key, x, max(last, end), 100 * math.log(amount / baseline))
        for i, key, x, last, amount in pending
    ]


def train(root: Path) -> tuple[dict, bytes]:
    """按决定卖出的交易日训练，整日成熟、每季回读预测。"""
    ref, tape = frozen(root)
    path = root / FILENAME
    if hashlib.sha256(path.read_bytes()).hexdigest() != ref["digest"]:
        raise ValueError("候选数据版本不一致")
    with np.load(path, allow_pickle=False) as data:
        times, stocks = data["times"], data["stocks"]
    raw = tape.raw
    _, launch = activity(raw, times, stocks)
    context = environment(raw)
    days = raw["days"].tolist()
    candidates = []
    for t, c, factors in zip(times.tolist(), stocks.tolist(), launch, strict=True):
        candidates.extend(decisions(tape, days, context, t, c, factors))
    candidates.sort(key=lambda r: r[0])
    when, keys, matrix, known, target = zip(*candidates, strict=True)
    if not np.array_equal(np.isfinite(target), np.asarray(known) < len(days)):
        raise ValueError("卖点结算时间异常")
    counts = Counter(k[3] for k in keys)
    print("三种卖点决策", counts, flush=True)
    models = []
    scores, meta = rolling(
        raw["days"],
        np.asarray(when),
        np.asarray(matrix),
        np.asarray(known),
        np.asarray(target),
        COLUMNS,
        last_models=models,
    )
    selected = ref["daily"]["start_rank"]
    predictions = [
        [*key, float(score)]
        for key, score in zip(keys, scores, strict=True)
        if selected.get(key[0]) == key[1] and math.isfinite(score)
    ]
    blob = models[0].encode()
    return {
        "source": REFERENCE,
        "counts": counts,
        "unknown": int(np.isnan(target).sum()),
        "training": meta,
        "model": hashlib.sha256(blob).hexdigest(),
        "predictions": predictions,
    }, blob


def save(path: Path, payload: bytes) -> None:
    """独立输出，已有不同结果时停止。"""
    if not path.exists():
        with path.open("xb") as out:
            out.write(payload)
    elif path.read_bytes() != payload:
        raise ValueError(f"{path.name} 已有不同内容，保留原件")


if __name__ == "__main__":
    result, model = train(DATA)
    save(DATA / "research-start-exit-2026Q4.txt", model)
    save(
        DATA / TRAINING,
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    print(result["training"]["tested"], len(result["predictions"]))
