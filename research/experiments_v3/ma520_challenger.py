"""仅在原首名有信号的收盘，学习同日替换首名的净胜负与增长差。"""

import io
import json
import math
from pathlib import Path

import numpy as np
from anticipate import Tape
from desk_replay import CloseReview, buy_order, quarter, settle
from golden_study import CASH, frozen, indicators
from leader_features import load_snapshots
from ma520_daily_hold import META as EXIT_META
from ma520_daily_hold_study import load_scores, reviewer
from ma520_review import FILE_OUT, INFO
from ma520_review_study import RESULT, START
from ma520_train import DATA, digest, rolling, save
from ma520_views import EXTRA, factors, history
from regime_train import CONTEXT, environment

META = "ma520-challenger-v1.json"
PANEL = "ma520-challenger-v1.npz"
PRICE = ("price", "change", "amount_ratio", "ma_gap", "change5")
TECH = PRICE + ("macd", "delta", "kd_gap", "j", "rsi14")
FULL = TECH + EXTRA[:6]
GROUPS = {"price": PRICE, "tech": TECH, "full": FULL}


def technical(raw: dict, t: np.ndarray, c: np.ndarray) -> np.ndarray:
    """每列是一只候选截至信号日的独立窗口。行情断开时不跨断点计算。"""
    if np.any(t < 59):
        raise ValueError("信号日前日历不足")
    ix = t[None, :] + np.arange(-59, 1)[:, None]
    bars = {
        k: raw[k][ix, c] for k in ("close", "prev", "high", "low", "status", "amount")
    }
    p, prev, amt = bars["close"].astype(float), bars["prev"], bars["amount"]
    bars["valid"] = (bars["status"] == 1) & (p > 0) & (prev > 0) & (amt > 0)
    state = indicators(bars)
    length = state["length"]
    change = np.diff(p[-15:], axis=0)
    total = np.abs(change).sum(axis=0)
    rsi = np.divide(
        100 * np.maximum(change, 0).sum(axis=0),
        total,
        out=np.full(len(c), 50.0),
        where=total > 0,
    )
    out = np.column_stack(
        (
            p[-1] / 100,
            p[-1] / prev[-1] - 1,
            amt[-1] / np.maximum(amt[-6:-1].mean(axis=0), 1),
            p[-5:].mean(axis=0) / np.maximum(p[-20:].mean(axis=0), 1) - 1,
            p[-1] / np.maximum(p[-6], 1) - 1,
            state["macd"] / p[-1],
            (state["macd"] - state["prior"]) / p[-1],
            state["k"] - state["d"],
            3 * state["k"] - 2 * state["d"],
            rsi,
        )
    )
    out[length < 6, 2:5] = np.nan
    out[length < 20, 3] = np.nan
    out[length < 60, 5:9] = np.nan
    out[length < 15, 9] = np.nan
    return out


def inputs(root: Path, tape: Tape, t: np.ndarray, c: np.ndarray) -> np.ndarray:
    """使用当日之前的行业分类和扣除自身的同行数据。"""
    raw = tape.raw
    snaps, table = load_snapshots(
        root / "ashare_pit.duckdb", raw["codes"], str(raw["days"][-1])
    )
    environment_data = history(raw, snaps, table)
    price = technical(raw, t, c)
    extra = np.full((len(t), 6), np.nan)
    valid = np.isfinite(price[:, TECH.index("macd")])
    extra[valid] = factors(raw, t[valid], c[valid], *environment_data)[:, :6]
    return np.column_stack((price, extra))


def outcome(
    tape: Tape, days: list[str], t: int, c: int, exit_fn: CloseReview
) -> tuple[int, float]:
    """独立投入四万元。未成交零增长，尾部未结和缺报不标为亏损。"""
    unknown = (len(days), np.nan)
    entry = t + 1
    if entry >= len(days):
        return unknown
    if quarter(days[t]) != quarter(days[entry]):
        return entry, 0.0
    code = str(tape.raw["codes"][c])
    order = {"day": days[t], "code": code, "price": tape[days[t], code][1]}
    pos = buy_order(
        order, tape[days[entry], code], days[entry], entry, round(CASH * 100), False
    )
    if not pos:
        return entry, 0.0
    for i in range(entry, len(days)):
        day = days[i]
        bar = tape[day, code]
        if not bar:
            return unknown
        trade = settle(pos, day, i, bar, False, None)
        if trade:
            return i, 100 * math.log1p(trade["profit"] / CASH)
        if (
            day >= START
            and bar[3]
            and not bar[4]
            and not pos["deferred"]
            and not pos.get("trigger")
        ):
            exit_fn(pos, day, i)
    return unknown


def candidates(root: Path, tape: Tape) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """原股置于同日首行，后接去掉原股的前十。保留原排序。"""
    ref = json.loads((root / RESULT).read_bytes())
    meta = json.loads((root / INFO).read_bytes())
    if ref["training"] != digest(root / INFO) or meta["scores"] != digest(
        root / FILE_OUT
    ):
        raise ValueError("候选首名版本不符")
    with np.load(root / FILE_OUT, allow_pickle=False) as b:
        for key in ("days", "codes"):
            np.testing.assert_array_equal(tape.raw[key], b[key])
        t, c = b["t"], b["c"]
    pairs = []
    for day, code in sorted(ref["plans"]["official"].items()):
        i = tape.days[day]
        j = tape.codes[code]
        lo, hi = np.searchsorted(t, [i, i + 1])
        pool = c[lo:hi].tolist()
        if (
            len(pool) != 10
            or len(set(pool)) != 10
            or tape.raw["codes"][pool[0]] != ref["plans"]["direction_skip"][day]
        ):
            raise ValueError("当日候选不可复现")
        base = len(pairs)
        pairs.append((i, j, base))
        pairs.extend((i, k, base) for k in pool if k != j)
    return tuple(np.asarray(v) for v in zip(*pairs, strict=True))


def train(root: Path) -> dict:
    """同日所有配对均已平仓或确定未成交后才参与下一季度训练。"""
    _, tape = frozen(root)
    days = tape.raw["days"]
    calendar = days.tolist()
    exit_fn = reviewer(load_scores(root, tape), "shorten")
    t, c, base = candidates(root, tape)
    x = inputs(root, tape, t, c)
    context = environment(tape.raw)
    known, y = map(
        np.asarray,
        zip(
            *(
                outcome(tape, calendar, i, j, exit_fn)
                for i, j in zip(t, c, strict=True)
            ),
            strict=True,
        ),
    )
    ix = np.flatnonzero(base != np.arange(len(t)))
    left = base[ix]
    dates = t[ix]
    bound = np.maximum(known[left], known[ix])
    growth = np.clip(y, -10, 10)
    labels = {
        "win": np.sign(y[ix]) - np.sign(y[left]),
        "gain": growth[ix] - growth[left],
    }
    meta = {
        "sources": {k: digest(root / k) for k in (INFO, RESULT, EXIT_META)},
        "dates": len(np.unique(t)),
        "pairs": len(ix),
        "models": {},
    }
    outputs = {}
    for group, fields in GROUPS.items():
        matrix = np.column_stack(
            (x[left, : len(fields)], x[ix, : len(fields)] - x[left, : len(fields)])
        )
        names = tuple("base_" + k for k in fields) + tuple("diff_" + k for k in fields)
        if group == "full":
            matrix = np.column_stack((matrix, context[dates]))
            names += CONTEXT
        for key, target in labels.items():
            np.testing.assert_array_equal(bound < len(days), np.isfinite(target))
            name = group + "_" + key
            files = []
            outputs[name], info = rolling(
                days,
                dates,
                matrix,
                bound,
                target,
                names,
                last_models=files,
                first_quarter=START,
            )
            if len(info["folds"]) != 28:
                raise ValueError("季度不完整")
            path = root / f"ma520-challenger-{name}-2026Q4.txt"
            save(path, files[0].encode())
            meta["models"][name] = {"training": info, "model": digest(path)}
            print(name, len(ix), info["tested"], info["folds"][-1], flush=True)
    buf = io.BytesIO()
    np.savez(
        buf,
        days=days,
        codes=tape.raw["codes"],
        t=t,
        c=c,
        base=base,
        ix=ix,
        x=x,
        context=context[dates],
        known=known,
        y=y,
        **outputs,
    )
    save(root / PANEL, buf.getvalue())
    meta["panel"] = digest(root / PANEL)
    return meta


if __name__ == "__main__":
    save(DATA / META, json.dumps(train(DATA), indent=2, allow_nan=False).encode())
