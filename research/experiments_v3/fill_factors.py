"""逆势补位的资金持续性、行业辨识度和启动异动因子，严格截止信号日。"""
import numpy as np

MONEY = ("liquid5", "rising_cash5", "rising_expansion5", "price_amount_sync5")
LEADER = ("sector_cash5", "sector_percentile5", "sector_excess5", "sector_up_gap5")
START = ("range_coil3", "cash_coil3", "cash_today", "close_zone3")


def activity(raw: dict, t: np.ndarray, c: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """每行取 14 根日线，前段对照均不含被比较的那一天。"""
    if t.shape != c.shape or np.any(t < 13):
        raise ValueError("量价窗口不足")
    index = t[:, None] - np.arange(13, -1, -1), c[:, None]
    p, pc, amt, high, low = (raw[k][index] for k in ("close", "prev", "amount", "high", "low"))
    if (np.any(raw["status"][index] != 1) or np.any(p[:, :-1] != pc[:, 1:])
            or np.any(pc <= 0) or np.any(amt <= 0) or np.any(high < low)):
        raise ValueError("量价窗口不连续")
    cash = amt[:, -5:]
    change = p[:, -5:] - pc[:, -5:]
    rising = change > 0
    prior = np.lib.stride_tricks.sliding_window_view(amt[:, -10:-1], 5, axis=1).mean(axis=2)
    sync = np.sign(change) * np.sign(cash - amt[:, -6:-1])
    money = np.column_stack(((cash >= 1e8).mean(axis=1), (cash*rising).sum(axis=1)/cash.sum(axis=1),
                             (rising & (cash > prior)).mean(axis=1), sync.mean(axis=1)))
    span = (high-low) / pc
    old_span = span[:, -13:-3].mean(axis=1)
    bottom = low[:, -13:-3].min(axis=1)
    width = high[:, -13:-3].max(axis=1) - bottom
    before = amt[:, -4:-1].mean(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        coil = np.where(old_span > 0, span[:, -3:].mean(axis=1)/old_span, np.nan)
        zone = np.where(width > 0, (p[:, -3:].mean(axis=1)-bottom)/width, np.nan)
    launch = np.column_stack((coil, before/amt[:, :10].mean(axis=1), amt[:, -1]/before, zone))
    return money, launch


def leadership(raw: dict, t: np.ndarray, c: np.ndarray, snapshots: np.ndarray,
               mapping: np.ndarray) -> np.ndarray:
    """行业内以五日可比的全部股票为分母，相对涨幅与上涨天数均剔除本人。"""
    if (np.any(np.diff(t) < 0) or np.any(t < 4) or np.any(snapshots[1:] <= snapshots[:-1])
            or len(mapping) != len(snapshots) or t.shape != c.shape):
        raise ValueError("行业窗口或股票行未对齐")
    out = np.full((len(t), len(LEADER)), np.nan)
    for i in np.unique(t):
        slot = np.searchsorted(snapshots, raw["days"][i], side="left") - 1
        if slot < 0:
            continue
        sector = mapping[slot]
        left, right = np.searchsorted(t, (i, i+1))
        window = slice(i-4, i+1)
        p, pc, amt, state = (raw[k][window] for k in ("close","prev","amount","status"))
        valid = ((state == 1) & (p > 0) & (pc > 0) & (amt > 0)).all(axis=0)
        valid &= (p[:-1] == pc[1:]).all(axis=0)
        labels = sector[c[left:right]]
        for tag in np.unique(labels[labels > 0]):
            peers = np.flatnonzero(valid & (sector == tag))
            n = len(peers)
            if n < 6:
                continue
            ids = left + np.flatnonzero((labels == tag) & valid[c[left:right]])
            pos = np.searchsorted(peers, c[ids])
            cash = amt[:, peers].sum(axis=0)
            ordered = np.sort(cash)
            lower = np.searchsorted(ordered, cash[pos])
            upper = np.searchsorted(ordered, cash[pos], side="right")
            change = p[-1, peers] / pc[0, peers] - 1
            up = (p[:, peers] > pc[:, peers]).sum(axis=0)
            out[ids] = np.column_stack((cash[pos]/cash.sum(), (lower+upper-1)/(2*(n-1)),
                                        (n*change[pos]-change.sum())/(n-1),
                                        (n*up[pos]-up.sum())/(n-1)))
    return out
