"""实验 29。只使用信号日已知的量价和按日回溯的同行业截面。"""
from pathlib import Path

import duckdb
import numpy as np

FLOW = ("close_pressure", "up_share_change", "amount_ratio", "recent_range", "lower_shadow", "prior_surge")
SECTOR = ("peer_mean", "peer_strong", "peer_limits", "amount_share", "amount_percentile",
          "peer_gap", "sector_prior", "sector_change")


def load_snapshots(path: Path, codes: np.ndarray, end: str) -> tuple[np.ndarray, np.ndarray]:
    """仅从本地历史库读取分类快照。缺失分类保留为空，不跨快照填充。"""
    with duckdb.connect(str(path), read_only=True) as db:
        dates = np.array([str(r[0]) for r in db.execute(
            "SELECT DISTINCT snap_date FROM industry WHERE snap_date < ? ORDER BY snap_date", [end]
        ).fetchall()])
        rows = db.execute("""
            SELECT CAST(i.snap_date AS VARCHAR) AS snap, s.symbol AS code,
                   dense_rank() OVER (ORDER BY i.industry) AS sector_id
            FROM industry i JOIN security_master s USING(security_id)
            WHERE i.snap_date < ? AND s.list_date <= i.snap_date
                AND (s.delist_date IS NULL OR s.delist_date > i.snap_date)
                AND nullif(i.industry, '') IS NOT NULL AND s.symbol IN (SELECT unnest(?))
        """, [end, codes.tolist()]).fetchnumpy()
    if not dates.size or not np.all(codes[1:] > codes[:-1]):
        raise ValueError("行业快照为空或股票代码未严格排序")
    table = np.zeros((len(dates), len(codes)), dtype=np.int32)
    index = np.searchsorted(dates, rows["snap"].astype(str)), np.searchsorted(codes, rows["code"].astype(str))
    table[index] = rows["sector_id"]
    if np.count_nonzero(table) != len(rows["code"]):
        raise ValueError("行业快照存在重复股票")
    return dates, table


def pressure(raw: dict, times: np.ndarray, stocks: np.ndarray) -> np.ndarray:
    """最近五日的收盘与影线强度，配合成交额和振幅收缩。"""
    if np.any(times < 19):
        raise ValueError("量价窗口不足")
    index = times[:, None] - np.arange(20), stocks[:, None]
    close, prev, high, low, opening, amount = (
        raw[k][index] for k in ("close", "prev", "high", "low", "opening", "amount")
    )
    if (np.any(raw["status"][index] != 1) or np.any(prev[:, :-1] != close[:, 1:])
            or np.any(prev <= 0) or np.any(amount <= 0) or np.any(high < low)):
        raise ValueError("候选量价窗口存在断点")
    width = high - low
    location = np.where(width > 0, (close - low) / np.maximum(width, 1), 0.5)
    shadow = (np.minimum(opening, close) - low) / np.maximum(width, 1)
    up = amount * (close > prev)
    current, past = amount[:, :5].sum(axis=1), amount[:, 5:10].sum(axis=1)
    spread = width / prev
    return np.column_stack((
        (location[:, :5] * amount[:, :5]).sum(axis=1) / current,
        up[:, :5].sum(axis=1) / current - up[:, 5:10].sum(axis=1) / past,
        amount[:, :3].mean(axis=1) / amount[:, 3:10].mean(axis=1),
        spread[:, :3].mean(axis=1) / np.maximum(spread[:, 3:10].mean(axis=1), 1e-8),
        shadow[:, :5].mean(axis=1), (close[:, 5:] / prev[:, 5:] - 1).max(axis=1),
    )).astype(np.float32)


def peers(raw: dict, times: np.ndarray, stocks: np.ndarray, shares: np.ndarray,
          snapshots: np.ndarray, table: np.ndarray) -> tuple[np.ndarray, dict]:
    """以历史行业和每日有效成分计算相对强度，逐个股票日核对旧特征。"""
    if np.any(np.diff(times) < 0) or not np.all(snapshots[1:] > snapshots[:-1]):
        raise ValueError("信号或快照未按日期排序")
    days = raw["days"]
    source = np.searchsorted(snapshots, days, side="left") - 1
    width = int(table.max()) + 1
    excess = np.full((len(days), width), np.nan)
    features = np.full((len(times), len(SECTOR)), np.nan, dtype=np.float32)
    seen = 0
    for t, snap in enumerate(source):
        if snap < 0:
            continue
        sector = table[snap]
        close, prev, amount = raw["close"][t], raw["prev"][t], raw["amount"][t]
        valid = (raw["status"][t] == 1) & (prev > 0) & (close > 0) & (amount > 0)
        valid_sector = valid & (sector != 0)
        change = close / np.maximum(prev, 1) - 1
        groups = sector[valid_sector]
        n = np.bincount(groups, minlength=width)
        returns = np.bincount(groups, weights=change[valid_sector], minlength=width)
        eligible = n >= 6
        if valid.any():
            excess[t, eligible] = returns[eligible] / n[eligible] - change[valid].mean()
        left, right = np.searchsorted(times, [t, t + 1])
        if left == right:
            continue
        chosen = stocks[left:right]
        if not valid_sector[chosen].all():
            raise ValueError(f"{days[t]} 候选缺少行业或有效行情")
        rising = np.bincount(groups, weights=(close > prev)[valid_sector], minlength=width)
        tags = sector[chosen]
        np.testing.assert_array_equal((rising[tags] / n[tags]).astype(np.float32), shares[left:right])
        seen += len(chosen)
        strong = (close * 100 >= prev * 103).astype(int)
        limit = (close == (prev * 11 + 5) // 10).astype(int)
        for tag in np.unique(tags[eligible[tags]]):
            rows = left + np.flatnonzero(tags == tag)
            members = np.flatnonzero(valid_sector & (sector == tag))
            pos = stocks[rows]
            other = n[tag] - 1
            peer_mean = (returns[tag] - change[pos]) / other
            amounts = np.sort(amount[members])
            low = np.searchsorted(amounts, amount[pos], side="left")
            high = np.searchsorted(amounts, amount[pos], side="right")
            # 并列股票取平均名次，最大成交额的百分位为 1。
            features[rows, :6] = np.column_stack((
                peer_mean, (strong[members].sum() - strong[pos]) / other,
                (limit[members].sum() - limit[pos]) / other, amount[pos] / amounts.sum(),
                (low + high - 1) / (2 * other), change[pos] - peer_mean,
            ))
            if t >= 5:
                history = excess[t - 5:t + 1, tag]
                features[rows, 6] = history[:-1].mean()
                features[rows, 7] = history[3:].mean() - history[:3].mean()
    if seen != len(times):
        raise ValueError("并非全部信号都能按时点匹配行业")
    return features, dict(matches=seen, snapshots=len(snapshots), last=str(snapshots[-1]),
                          small=int(np.isnan(features[:, 0]).sum()),
                          complete=int(np.isfinite(features).all(axis=1).sum()),
                          after_snapshot=int((days[times] > snapshots[-1]).sum()))
