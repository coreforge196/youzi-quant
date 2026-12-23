"""在实验 19 宽池中比较全部回踩和同日未命中股票。"""

import json

import numpy as np
from desk_replay import quarter
from first_board_inputs import EXAMPLES
from period_rank import WINDOWS
from speed_train import DATA
from start_exit_train import frozen, save
from youzi_quant.services.coil import identify

GROUPS = ("watch", "other", "down")


def outcomes(
    raw: dict, day: int, codes: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """只在母体和观察组确定后取后三日。停牌或昨收断裂的样本整段未知。"""
    complete = np.zeros(len(codes), dtype=bool)
    cap = complete.copy()
    rise = complete.copy()
    days = raw["days"]
    if day + 3 >= len(days):
        return complete, cap, rise
    price = raw["close"][day, codes]
    opening = raw["opening"][day + 1, codes]
    buy = (
        (opening >= 100)
        & (opening <= 1000)
        & (opening < price * 101 // 100)
        & (opening > (price * 9 + 5) // 10)
        & (opening < (price * 11 + 5) // 10)
        & (raw["amount"][day + 1, codes] > 0)
        & (quarter(days[day]) == quarter(days[day + 1]))
    )
    complete[:] = True
    for j in range(day + 1, day + 4):
        close = raw["close"][j, codes]
        ceiling = (price * 11 + 5) // 10
        complete &= (
            (raw["status"][j, codes] == 1)
            & (raw["prev"][j, codes] == price)
            & (close <= ceiling)
            & (close >= (price * 9 + 5) // 10)
        )
        cap |= close == ceiling
        price = close
    rise = buy & (price * 100 >= opening * 105)
    return complete, cap & complete, rise & complete


def panel(raw: dict) -> tuple[np.ndarray, list]:
    """按日保存全部行数、可比行数、涨停和涨幅事件数。"""
    days = raw["days"]
    result = np.zeros((len(days), len(GROUPS), 4), dtype=np.int64)
    symbols = []
    exclude = np.isin(raw["codes"], list(EXAMPLES))
    for i, d in enumerate(days):
        symbols.append([])
        if d < "2019":
            continue
        left, right = np.searchsorted(raw["t"], [i, i + 1])
        c = raw["c"][left:right]
        x = raw["x"][left:right]
        mask = (~exclude[c]) & np.isfinite(x[:, 18]) & (raw["amount"][i, c] >= 5e7)
        c, x = c[mask], x[mask]
        if not len(c):
            continue
        values = [raw[k][i - 10 : i + 1, c].T for k in ("close", "prev", "amount")]
        watch, _ = identify(x, *values)
        down = ~watch & (x[:, 1] <= 0) & (x[:, 2] <= 0.05) & (x[:, 3] <= 0.12)
        symbols[-1] = c[watch].tolist()
        complete, cap, rise = outcomes(raw, i, c)
        for j, group in enumerate((watch, ~watch, down)):
            result[i, j] = [
                group.sum(),
                (complete & group).sum(),
                (cap & group).sum(),
                (rise & group).sum(),
            ]
    return result, symbols


def summarize(counts: np.ndarray) -> dict:
    """日均按各组都有样本的交易日配对，覆盖率按所有可观察事件合计。"""
    common = counts[(counts[:, :, 1] > 0).all(axis=1)]
    if not len(common):
        raise ValueError("没有可比交易日")
    averages = (common[:, :, 2:] / common[:, :, 1:2]).mean(axis=0) * 100
    rows = counts.sum(axis=0)
    boards = rows[:2, 2].sum()
    return {
        "days": len(common),
        "groups": dict(zip(GROUPS, rows.tolist(), strict=True)),
        "daily": dict(zip(GROUPS, averages.tolist(), strict=True)),
        "coverage": float(100 * rows[0, 2] / boards) if boards else None,
        "passed": bool(np.all(averages[0] > averages[1:])),
    }


def study(raw: dict) -> dict:
    """年度按信号年份归属，分段末三日不使用下一段结果。"""
    counts, symbols = panel(raw)
    days = raw["days"]
    result = {}
    spans = [
        *WINDOWS,
        *[(str(year), str(year), str(year + 1)) for year in range(2019, 2027)],
    ]
    for name, start, stop in spans:
        left, right = np.searchsorted(days, [start, stop])
        rows = counts[left:right].copy()
        rows[-3:, :, 1:] = 0
        result[name] = summarize(rows)
        result[name]["codes"] = len({c for group in symbols[left:right] for c in group})
    return result


if __name__ == "__main__":
    _, tape = frozen(DATA)
    data = study(tape.raw)
    save(
        DATA / "coil-coverage-v1.json",
        json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    for window, _, _ in WINDOWS:
        print(window, data[window])
