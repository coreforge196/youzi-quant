"""按三类互相独立的量价条件从均线全池召集候选。"""

import io
import json
from pathlib import Path

import numpy as np
from golden_study import frozen
from leader_features import load_snapshots
from ma520_regime import dead_cross, ranks
from ma520_train import DATA, FIELDS, FILE, META, digest, save

PANEL = "ma520-views-v1.npz"
SOURCES = ("pressure", "leader", "resilience")
EXTRA = (
    "prior_pressure",
    "prior_dry",
    "high_distance",
    "excess5",
    "lead5",
    "share_change",
    "weak_excess",
    "worst_gap",
    "drawdown20",
    "breadth5",
    "weak_frequency",
    "retreat",
)


def peer_day(
    sector: np.ndarray, valid: np.ndarray, change: np.ndarray, amount: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """每日行业基准扣除个股自身，至少五家可比同行才有效。"""
    ok = valid & (sector > 0)
    ids = sector[ok]
    others = np.bincount(ids)[ids] - 1
    excess = np.full(len(sector), np.nan)
    share = np.full(len(sector), np.nan)
    usable = others >= 5
    index = np.flatnonzero(ok)[usable]
    returns = np.bincount(ids, weights=change[ok])[ids] - change[ok]
    turnover = np.bincount(ids, weights=amount[ok])[ids] - amount[ok]
    excess[index] = change[index] - returns[usable] / others[usable]
    share[index] = amount[index] / turnover[usable]
    return excess, share


def history(raw: dict, snapshots: np.ndarray, table: np.ndarray) -> tuple:
    """逐日生成不含当日新快照的同行基准，以及当日市场广度。"""
    vintage = np.searchsorted(snapshots, raw["days"], side="left") - 1
    context = np.full((len(vintage), 3), np.nan)
    excess = np.full(raw["close"].shape, np.nan, dtype=np.float32)
    share = np.full_like(excess, np.nan)
    for t, s in enumerate(vintage):
        p, prev, amt = (raw[k][t] for k in ("close", "prev", "amount"))
        valid = (raw["status"][t] == 1) & (prev > 0) & (p > 0) & (amt > 0)
        change = p / np.maximum(prev, 1) - 1
        if valid.any():
            context[t] = [
                (change[valid] > 0).mean(),
                (change[valid] < 0).mean(),
                change[valid].mean(),
            ]
        if s >= 0 and t > 0:
            linked = valid & (raw["status"][t - 1] == 1) & (prev == raw["close"][t - 1])
            excess[t], share[t] = peer_day(table[s], linked, change, amt)
    return context, excess, share


def factors(
    raw: dict,
    t: np.ndarray,
    c: np.ndarray,
    market: np.ndarray,
    excess: np.ndarray,
    share: np.ndarray,
) -> np.ndarray:
    """批量取截至信号日的窗口。蓄势量价特征特意排除信号当日。"""
    ix = t[:, None] + np.arange(-19, 1)
    j = c[:, None]
    p, prev = raw["close"][ix, j], raw["prev"][ix, j]
    hist = ix[:, -11:-1]
    hi, lo, amt = (raw[k][hist, j] for k in ("high", "low", "amount"))
    location = (2.0 * raw["close"][hist, j] - lo - hi) / np.maximum(hi - lo, 1)
    pressure = (location * amt).sum(axis=1) / amt.sum(axis=1)
    dry = amt[:, :7].mean(axis=1) / amt[:, -3:].mean(axis=1)
    peak = raw["close"][ix - 1, j].max(axis=1)
    diff = excess[ix[:, -5:], j]
    strength = np.where(np.isfinite(diff).all(axis=1), (diff > 0).mean(axis=1), np.nan)
    fraction = share[ix[:, -10:], j]
    relative = fraction[:, -3:].mean(axis=1) / fraction[:, :7].mean(axis=1) - 1
    weak = market[ix, 1] > 0.5
    relative_return = p / prev - 1 - market[ix, 2]
    count = weak.sum(axis=1)
    defense = np.where(
        count > 0,
        np.where(weak, relative_return, 0).sum(axis=1) / np.maximum(count, 1),
        np.nan,
    )
    gap = (raw["opening"][ix, j] / prev - 1).min(axis=1)
    drawdown = (p / np.maximum.accumulate(p, axis=1) - 1).min(axis=1)
    average = market[ix[:, -5:], 0].mean(axis=1)
    retreat = (market[t, 0] < 0.5) & (market[t, 0] < average)
    return np.column_stack(
        (
            pressure,
            dry,
            -np.abs(p[:, -1] / peak - 1),
            diff.mean(axis=1),
            strength,
            relative,
            defense,
            gap,
            drawdown,
            average,
            count / 20,
            retreat,
        )
    )


def membership(values: np.ndarray, amount: np.ndarray, codes: np.ndarray) -> np.ndarray:
    """每组三列在该组完整样本内按等权名次取前十，三组可以重合。"""
    flags = np.zeros((len(values), len(SOURCES)), dtype=bool)
    for num in range(len(SOURCES)):
        block = values[:, num * 3 : num * 3 + 3]
        eligible = np.flatnonzero(np.isfinite(block).all(axis=1))
        if not len(eligible):
            continue
        total = sum(ranks(col) for col in block[eligible].T)
        ranked = np.lexsort((codes[eligible], -amount[eligible], total))
        flags[eligible[ranked[:10]], num] = True
    return flags


def prepare(root: Path) -> None:
    """冻结原始样本后选池，选定索引后才加载独立交易结果。"""
    _, tape = frozen(root)
    raw = tape.raw
    if digest(root / FILE) != json.loads((root / META).read_bytes())["data"]:
        raise ValueError("原始均线样本版本异常")
    snaps, table = load_snapshots(
        root / "ashare_pit.duckdb", raw["codes"], str(raw["days"][-1])
    )
    market, excess, share = history(raw, snaps, table)
    with np.load(root / FILE, allow_pickle=False) as b:
        for k in ("codes", "days"):
            np.testing.assert_array_equal(b[k], raw[k])
        np.testing.assert_array_equal(b["fields"], FIELDS)
        x = b["x"]
        indices = np.flatnonzero(~dead_cross(x))
        t, c = b["t"][indices], b["c"][indices]
        extra = np.vstack(
            [
                factors(raw, t[i : i + 20000], c[i : i + 20000], market, excess, share)
                for i in range(0, len(t), 20000)
            ]
        )
        if np.isinf(extra).any() or not np.isfinite(extra[:, 9:]).all():
            raise ValueError("窗口特征异常")
        groups = np.zeros((len(t), len(SOURCES)), dtype=bool)
        for day, i, size in zip(
            *np.unique(t, return_index=True, return_counts=True), strict=True
        ):
            part = slice(i, i + size)
            stocks = c[part]
            groups[part] = membership(
                extra[part], raw["amount"][day, stocks], raw["codes"][stocks]
            )
        chosen = groups.any(axis=1)
        keep = indices[chosen]
        panel = np.column_stack((x[keep], extra[chosen]))
        results = {k: b[k][keep] for k in ("known", "growth", "net")}
    buf = io.BytesIO()
    np.savez(
        buf,
        t=t[chosen],
        c=c[chosen],
        x=panel,
        flags=groups[chosen],
        fields=np.array(FIELDS + EXTRA),
        days=raw["days"],
        codes=raw["codes"],
        source=digest(root / FILE),
        **results,
    )
    save(root / PANEL, buf.getvalue())
    print(len(indices), len(keep), groups.sum(axis=0))


if __name__ == "__main__":
    prepare(DATA)
