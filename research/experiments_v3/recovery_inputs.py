"""缩量转强。只用信号日与之前的日线选池和构造特征。"""

from pathlib import Path

import duckdb
import numpy as np
from anticipate_inputs import FEATURES
from fill_factors import LEADER, MONEY, START, activity, leadership
from first_board_inputs import EXAMPLES
from leader_features import load_snapshots
from youzi_quant.repositories.flow_bars import read

PEERS = ("peers_up", "peers_change", "peers_cash", "peers_strong")
EXTRA = MONEY + START + LEADER + PEERS
FIELDS = FEATURES + EXTRA
GROUPS = {
    "base": FEATURES,
    "cash": FEATURES + MONEY + START,
    "industry": FEATURES + LEADER + PEERS,
    "joint": FIELDS,
}


def volumes(root: Path, raw: dict) -> np.ndarray:
    """冻结包未保留逐日成交量。从只读历史库和审核完毕的增量按日期、代码对齐。"""
    days, codes = raw["days"], raw["codes"]
    volume = np.zeros_like(raw["amount"], dtype=np.float64)
    with duckdb.connect(
        str(root / "ashare_pit.duckdb"), read_only=True, config={"threads": 3}
    ) as db:
        anchor = str(db.execute("SELECT max(trade_date) FROM bars").fetchone()[0])
        stop = np.searchsorted(days, anchor, side="right")
        if anchor != days[stop - 1] or anchor >= days[-1]:
            raise ValueError("历史库截止日与冻结行情不一致")
        for i in range(int(np.searchsorted(days, "2017")) - 10, stop, 300):
            segment = days[i : min(i + 300, stop)]
            result = db.execute(
                """
                SELECT date_idx, code_idx, volume FROM bars JOIN security_master USING(security_id)
                JOIN (SELECT unnest(?)::DATE AS trade_date, unnest(?) AS date_idx) USING(trade_date)
                JOIN (SELECT unnest(?) AS symbol, unnest(?) AS code_idx) USING(symbol)
                WHERE trade_date BETWEEN ? AND ?
            """,
                [
                    segment.tolist(),
                    list(range(i, i + len(segment))),
                    codes.tolist(),
                    list(range(len(codes))),
                    str(segment[0]),
                    str(segment[-1]),
                ],
            ).fetchnumpy()
            volume[result["date_idx"], result["code_idx"]] = np.ma.filled(
                result["volume"], 0
            )
    rows, _ = read(root, anchor, str(days[-1]))
    index = np.searchsorted(days, rows["day"]), np.searchsorted(codes, rows["code"])
    if not np.array_equal(codes[index[1]], rows["code"]) or not np.array_equal(
        days[index[0]], rows["day"]
    ):
        raise ValueError("增量代码或日历未对齐")
    volume[index] = rows["volume"]
    return volume


def keep(raw: dict, t: np.ndarray, c: np.ndarray, x: np.ndarray) -> np.ndarray:
    """D−1 缩量，D 量增收涨。所有条件截止 D 收盘。"""
    if np.any(t < 10) or x.shape != (len(t), len(FEATURES)) or t.shape != c.shape:
        raise ValueError("转强窗口不足或特征错位")
    ids = t[:, None] - np.arange(10, -1, -1), c[:, None]
    p, pc, amt, vol = (raw[k][ids] for k in ("close", "prev", "amount", "volume"))
    if np.any(vol <= 0) or not np.isfinite(vol).all():
        raise ValueError("转强窗口缺少成交量")
    np.testing.assert_array_equal(
        (vol[:, -1] / vol[:, -6:-1].mean(axis=1)).astype(np.float32), x[:, 5]
    )
    active = ((p[:, :-1] * 100 >= pc[:, :-1] * 103) & (amt[:, :-1] >= 1e8)).any(axis=1)
    capped = (p[:, -6:-1] == (pc[:, -6:-1] * 11 + 5) // 10).any(axis=1)
    return (
        active
        & ~capped
        & (p[:, -2] <= pc[:, -2])
        & (vol[:, -2] * 5 < vol[:, -7:-2].sum(axis=1))
        & (vol[:, -1] > vol[:, -2])
        & (p[:, -1] * 5 >= p[:, -5:].sum(axis=1))
        & (p[:, -1] > pc[:, -1])
        & (p[:, -1] * 100 < pc[:, -1] * 105)
        & (x[:, 2] <= 0.05)
        & (x[:, 3] <= 0.12)
        & (amt[:, -1] >= 5e7)
        & np.isfinite(x[:, 18])
    )


def pool(raw: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """先按冻结包的宽池条件缩小读取范围，再计算完整价量条件。"""
    base = raw["x"]
    eligible = (
        np.isfinite(base[:, 18])
        & (base[:, 1] > 0)
        & (base[:, 2] <= 0.05)
        & (base[:, 3] <= 0.12)
        & (base[:, 4] >= 0.5)
        & (raw["t"] >= np.searchsorted(raw["days"], "2017"))
    )
    ids = np.flatnonzero(eligible)
    ids = ids[~np.isin(raw["codes"][raw["c"][ids]], list(EXAMPLES))]
    selected = []
    for i in range(0, len(ids), 50000):
        batch = ids[i : i + 50000]
        mask = keep(raw, raw["t"][batch], raw["c"][batch], base[batch])
        selected.append(batch[mask])
    chosen = np.concatenate(selected)
    return raw["t"][chosen], raw["c"][chosen], base[chosen]


def pulse(raw: dict, day: int, chosen: np.ndarray, sector: np.ndarray) -> np.ndarray:
    """六日同一可比成分。逐只剔除自身后比较行业上涨面和成交额变化。"""
    if day < 5:
        raise ValueError("缺少同行比较日")
    span = slice(day - 5, day + 1)
    p, pc, amt, status = (raw[k][span] for k in ("close", "prev", "amount", "status"))
    valid = (
        ((status == 1) & (p > 0) & (pc > 0) & (amt > 0)).all(axis=0)
        & (p[:-1] == pc[1:]).all(axis=0)
        & (sector > 0)
    )
    tags = sector[chosen]
    groups = sector[valid]
    counts = np.bincount(groups, minlength=int(sector.max()) + 1)[tags] - 1
    usable = valid[chosen] & (counts >= 5)
    result = np.full((len(chosen), 4), np.nan)
    if not usable.any():
        return result

    def peers(values: np.ndarray) -> np.ndarray:
        totals = np.bincount(
            groups, weights=values[valid], minlength=int(sector.max()) + 1
        )
        return totals[tags[usable]] - values[chosen[usable]].astype(float)

    up = peers(p[-1] > pc[-1])
    prior = peers(p[-2] > pc[-2])
    strong = peers(p[-1] * 100 >= pc[-1] * 103)
    cash = peers(amt[-1]) / peers(amt[:-1].mean(axis=0))
    n = counts[usable]
    result[usable] = np.column_stack((up / n, (up - prior) / n, cash, strong / n))
    return result


def factors(
    root: Path, raw: dict, t: np.ndarray, c: np.ndarray, x: np.ndarray
) -> np.ndarray:
    """行业快照严格早于信号日。没有同行时保留原样本及缺失值。"""
    money, start = activity(raw, t, c)
    stamps, mapping = load_snapshots(
        root / "ashare_pit.duckdb", raw["codes"], str(raw["days"][-1])
    )
    leader = leadership(raw, t, c, stamps, mapping)
    sector = np.full((len(t), 4), np.nan)
    for i in np.unique(t):
        slot = np.searchsorted(stamps, raw["days"][i], side="left") - 1
        if slot >= 0:
            rows = slice(*np.searchsorted(t, [i, i + 1]))
            sector[rows] = pulse(raw, i, c[rows], mapping[slot])
    return np.column_stack((x, money, start, leader, sector))
