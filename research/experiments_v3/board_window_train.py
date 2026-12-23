"""三日首板的可买性、持有状态和共同成熟样本训练。"""

import hashlib
import json
from pathlib import Path

import numpy as np
from anticipate import Tape
from desk_replay import buy_order, quarter, settle
from fill_factor_inputs import FILENAME
from fill_factor_study import admitted, select
from fill_factors import LEADER, MONEY, START, activity, leadership
from leader_features import load_snapshots
from period_rank import INPUTS
from speed_train import DATA, END
from start_exit_train import REFERENCE, frozen, save
from strength_timing import rolling
from youzi_quant.services.short_portfolio import CASH

OUTPUT = "board-window-scores-v1.json"
METHODS = ("matched", "bonus", "money", "leader", "event")
CONTROLS = ("official", "start_rank", "matched")


def first_board(raw: dict, t: int, c: int) -> int:
    """返回首次涨停的相对交易日。0 表示完整未中，−1 表示未知。"""
    prev = int(raw["close"][t, c])
    if (
        prev <= 0
        or raw["status"][t, c] != 1
        or prev >= (int(raw["prev"][t, c]) * 11 + 5) // 10
    ):
        raise ValueError("信号日不是正常未封板状态")
    for offset in range(1, 4):
        j = t + offset
        if (
            j >= len(raw["days"])
            or raw["status"][j, c] != 1
            or raw["prev"][j, c] != prev
        ):
            return -1
        close = int(raw["close"][j, c])
        limit = (prev * 11 + 5) // 10
        if not (prev * 9 + 5) // 10 <= close <= limit:
            return -1
        if close == limit:
            return offset
        prev = close
    return 0


def event(tape: Tape, t: int, c: int) -> tuple[int, bool, bool]:
    """用原撮合逐日推进至首板收盘，检查中途触发并实际执行的卖单。"""
    raw = tape.raw
    days = raw["days"]
    offset = first_board(raw, t, c)
    if t + 1 >= len(days) or quarter(days[t]) != quarter(days[t + 1]):
        return offset, False, False
    code = str(raw["codes"][c])
    order = {"day": str(days[t]), "code": code, "price": int(raw["close"][t, c]) / 100}
    pos = buy_order(
        order,
        tape.get((days[t + 1], code)),
        days[t + 1],
        t + 1,
        round(CASH * 100),
        False,
    )
    if not pos or offset <= 0:
        return offset, bool(pos), False
    for j in range(t + 1, t + offset + 1):
        bar = tape.get((days[j], code))
        if settle(pos, days[j], j, bar, False, None):
            return offset, True, False
    return offset, True, True


def labels(
    t: np.ndarray, end: np.ndarray, target: np.ndarray, events: np.ndarray, n: int
) -> tuple:
    """按共同已知日切断所有研究组，不让未知或跨季结局参与当季训练。"""
    offset, bought, caught = events.T
    if np.any((caught > 0) & ((offset <= 0) | (bought == 0))):
        raise ValueError("捕捉标记不一致")
    if not np.array_equal(np.isfinite(target), end < n):
        raise ValueError("原始标签成熟状态异常")
    if np.any((end < n) & ((end > t + 1) != (bought > 0))):
        raise ValueError("独立开盘买入与原训练结算不一致")
    known = np.minimum(n, np.maximum(t + 3, end))
    known[offset < 0] = n
    gain = np.where(known < n, target, np.nan)
    bonus = gain + ((gain > 0) & (caught > 0))
    return known, gain, bonus, np.where(known < n, caught, np.nan)


def train(root: Path) -> dict:
    """复现既有信号和行业输入后再比较新目标，不更改股票池。"""
    ref, tape = frozen(root)
    raw = tape.raw
    path = root / FILENAME
    if hashlib.sha256(path.read_bytes()).hexdigest() != ref["digest"]:
        raise ValueError("冻结输入异常")
    with np.load(path, allow_pickle=False) as archive:
        data = dict(archive)
    t, c, x = data["times"], data["stocks"], data["matrix"]
    snaps, mapping = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    pools = admitted(raw, data, json.loads(str(data["fill"])), snaps, mapping)
    money, launch = activity(raw, t, c)
    leader = leadership(raw, t, c, snaps, mapping)
    matrix = np.column_stack((x, launch, money, leader))
    fields = INPUTS + START + MONEY + LEADER
    # 原组合训练的特征顺序不同，用既有顺序验证同一批行情、行业和首名。
    for name, features, columns in (
        ("start", np.column_stack((x, launch)), INPUTS + START),
        (
            "combined",
            np.column_stack((x, money, leader, launch)),
            INPUTS + MONEY + LEADER + START,
        ),
    ):
        scores, meta = rolling(
            raw["days"], t, features, data["known"], data["target"], columns
        )
        picks, _ = select(pools, raw["codes"][c], x[:, 0], scores)
        if (
            meta["scores_sha256"] != ref["training"][name]["scores_sha256"]
            or {d: r[0]["code"] for d, r in picks.items()}
            != ref["daily"][name + "_rank"]
        ):
            raise ValueError("原始排序或输入未复现")
        print(name, "原评分复核通过", flush=True)

    events = np.array(
        [event(tape, i, j) for i, j in zip(t.tolist(), c.tolist(), strict=True)],
        dtype=int,
    )
    known, gain, bonus, hit = labels(
        t, data["known"], data["target"], events, len(raw["days"])
    )
    stats = {
        "samples": len(t),
        "pending": int((known == len(raw["days"])).sum()),
        "captured": int(np.nansum(hit)),
        "bonus": int((bonus == 2).sum()),
    }
    print(stats, flush=True)
    daily = {name: ref["daily"][name] for name in CONTROLS[:2]}
    training = {}
    for name, size, y in zip(
        METHODS, (40, 40, 44, 48, 48), (gain, bonus, bonus, bonus, hit), strict=True
    ):
        models = []
        scores, meta = rolling(
            raw["days"],
            t,
            matrix[:, :size],
            known,
            y,
            fields[:size],
            last_models=models,
        )
        if len(meta["folds"]) != 32 or (
            training and meta["folds"] != training["matched"]["folds"]
        ):
            raise ValueError("训练日期或数量不一致")
        picks, _ = select(pools, raw["codes"][c], x[:, 0], scores)
        daily[name] = {d: r[0]["code"] for d, r in picks.items()}
        if name == "leader":
            model = models[0].encode()
            save(root / "research-board-window-2026Q4.txt", model)
            meta["last_model"] = hashlib.sha256(model).hexdigest()
        training[name] = meta
        print(name, meta["tested"], len(picks), flush=True)
    observations = {}
    for d, rows in pools.items():
        observations[d] = {}
        for i in rows:
            sector = float(leader[i, 1])
            observations[d][str(raw["codes"][c[i]])] = {
                "offset": int(events[i, 0]),
                "bought": bool(events[i, 1]),
                "caught": bool(events[i, 2]),
                "expansion": bool(launch[i, 2] > 1),
                "rising": bool(money[i, 1] > 0.5),
                "leading": bool(sector >= 0.75) if np.isfinite(sector) else None,
            }
    return {
        "source": REFERENCE,
        "stats": stats,
        "training": training,
        "daily": daily,
        "observations": observations,
    }


if __name__ == "__main__":
    result = train(DATA)
    save(
        DATA / OUTPUT,
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
