"""从当时已公布的首名和逐日参考账户学习增长与亏损风险。"""

import io
import json
from pathlib import Path

import numpy as np
from anticipate import Tape
from desk_replay import replay_desk
from golden_study import frozen, orders
from ma520_lead_lag import OUTPUT as LAG
from ma520_review_study import CONTROLS, RESULT, START
from ma520_sample import label
from ma520_train import DATA, digest, rolling, save
from ma520_views_study import REPORT as VIEWS
from regime_train import CONTEXT, environment

SOURCES = (*CONTROLS, "growth", "market", "lag_fill")
PANEL = "ma520-guard-v1.npz"
META = "ma520-guard-v1.json"
MARKET = (
    "price",
    "change",
    "gap",
    "range",
    "close_location",
    "amount",
    "amount_ratio",
    "trend5",
    "trend20",
    "volatility",
    *CONTEXT,
)
FIELDS = (
    *MARKET,
    "votes",
    "nav5",
    "nav20",
    "drawdown",
    "loss_streak",
    "recent_mean",
    "recent_win",
)
MODELS = ("simple", "growth", "loss")


def sources(root: Path) -> dict:
    """保留真实可用的来源日期，无正式首名的日期不补写。"""
    prior = json.loads((root / RESULT).read_bytes())
    views = json.loads((root / VIEWS).read_bytes())
    lag = json.loads((root / LAG).read_bytes())
    return {
        **{name: prior["plans"][name] for name in CONTROLS},
        **{name: views["selected"][name] for name in ("growth", "market")},
        "lag_fill": lag["selected"]["lag_fill"],
    }


def history(run: dict) -> dict:
    """按实际卖出日更新，持仓期间只看当日净值，不提前知道平仓结果。"""
    closed = {t["exit"]: t["net"] for t in run["trades"]}
    balances = [run["ledger"][0]["before"]]
    peak = balances[0]
    streak = 0
    recent = []
    states = {}
    for r in run["ledger"]:
        day, nav = r["day"], r["nav"]
        if day in closed:
            value = closed[day]
            streak = streak + 1 if value < 0 else 0
            recent = (recent + [value])[-5:]
        peak = max(peak, nav)
        states[day] = (
            nav / balances[-5] - 1 if len(balances) >= 5 else np.nan,
            nav / balances[-20] - 1 if len(balances) >= 20 else np.nan,
            nav / peak - 1,
            streak,
            np.mean(recent) if recent else np.nan,
            np.mean(np.array(recent) > 0) if recent else np.nan,
        )
        balances.append(nav)
    return states


def inputs(tape: Tape, context: np.ndarray, t: int, j: int, votes: int) -> tuple:
    """历史不可比时不跨停牌、风险状态或价格断点计算连续指标。"""
    raw = tape.raw
    high, low, op = (float(raw[k][t, j]) for k in ("high", "low", "opening"))
    close, prev, amt, state = (
        raw[k][t - 20 : t + 1, j] for k in ("close", "prev", "amount", "status")
    )

    def valid(n: int) -> bool:
        return (
            len(close) > n
            and np.all(state[-n - 1 :] == 1)
            and np.array_equal(close[-n - 1 : -1], prev[-n:])
        )

    p = close[-1]
    return (
        p / 100,
        p / prev[-1] - 1,
        op / prev[-1] - 1,
        (high - low) / prev[-1],
        (p - low) / (high - low) if high > low else 0.5,
        amt[-1] / 1e8,
        amt[-1] / amt[-6:-1].mean() if valid(5) and amt[-6:-1].mean() > 0 else np.nan,
        p / close[-6] - 1 if valid(5) else np.nan,
        p / close[0] - 1 if valid(20) else np.nan,
        np.std(close[1:] / prev[1:] - 1) if valid(20) else np.nan,
        *context[t],
        votes,
    )


def records(tape: Tape, plans: dict) -> dict:
    """各模型有各自的观察账户。按同一交易日合并训练并保留独立结果。"""
    days = tape.raw["days"].tolist()
    context = environment(tape.raw)
    states = {}
    for name, signals in plans.items():
        start = "2019" if name in CONTROLS else START
        calendar = [d for d in days if d >= start]
        states[name] = history(replay_desk(calendar, orders(tape, signals), tape))
    rows = []
    for i, day in enumerate(days):
        if day < "2019":
            continue
        active = {n: s[day] for n, s in plans.items() if day in s and day in states[n]}
        for code in sorted(set(active.values())):
            j = tape.codes[code]
            names = [n for n in active if active[n] == code]
            features = inputs(tape, context, i, j, len(names))
            known, growth, net = label(
                tape, days, i, code, float(tape.raw["close"][i, j]) / 100
            )
            for n in names:
                rows.append((i, j, n, known, growth, net, (*features, *states[n][day])))
    return {
        k: np.asarray(v)
        for k, v in zip(
            ("t", "c", "source", "known", "growth", "net", "x"),
            zip(*rows, strict=True),
            strict=True,
        )
    }


def train(root: Path) -> dict:
    """整日成熟后训练。亏损模型给排序分数，不作概率承诺。"""
    _, tape = frozen(root)
    data = records(tape, sources(root))
    t, known, x, growth, net = (data[k] for k in ("t", "known", "x", "growth", "net"))
    days = tape.raw["days"]
    np.testing.assert_array_equal(known < len(days), np.isfinite(growth))
    meta = {
        "sources": {k: digest(root / k) for k in (RESULT, VIEWS, LAG)},
        "models": {},
    }
    loss = np.where(np.isfinite(growth), (net <= -3).astype(float), np.nan)
    for name in MODELS:
        fields = MARKET if name == "simple" else FIELDS
        files = []
        scores, info = rolling(
            days,
            t,
            x[:, : len(fields)],
            known,
            loss if name == "loss" else growth,
            fields,
            first_quarter=START,
            last_models=files,
        )
        if len(info["folds"]) != 28:
            raise ValueError("季度覆盖不完整")
        path = root / f"ma520-guard-{name}-2026Q4.txt"
        save(path, files[0].encode())
        data["pred_" + name] = scores
        meta["models"][name] = {"training": info, "model": digest(path)}
        print(name, len(t), info["tested"], info["folds"][-1], flush=True)
    buf = io.BytesIO()
    np.savez(buf, **data, days=days, codes=tape.raw["codes"])
    save(root / PANEL, buf.getvalue())
    meta["panel"] = digest(root / PANEL)
    return meta


if __name__ == "__main__":
    save(DATA / META, json.dumps(train(DATA), allow_nan=False, indent=2).encode())
