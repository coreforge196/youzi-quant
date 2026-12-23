"""MA5、MA20 与 MACD 金叉在单仓账户中的对照。"""

import json
from pathlib import Path

import duckdb
import numpy as np
from anticipate_inputs import EXAMPLES, eligible
from daily_strength_rotation import compare
from desk_replay import buy_order, quarter, settle
from holding_rotation import account
from period_rank import WINDOWS
from speed_train import DATA
from start_exit_study import orders
from start_exit_train import frozen, save
from youzi_quant.repositories.turnover import readings
from youzi_quant.services.flow_features import indicators
from youzi_quant.services.golden_window import float_value, medium, timing
from youzi_quant.services.short_portfolio import CASH


def liquidity(root: Path, raw: dict) -> tuple[np.ndarray, np.ndarray]:
    """逐日还原成交股数和换手率，不以现存股票重建过去。"""
    days, codes = raw["days"], raw["codes"]
    vol = np.zeros_like(raw["amount"])
    turn = np.full_like(vol, np.nan)
    path = root / "ashare_pit.duckdb"
    with duckdb.connect(str(path), read_only=True) as db:
        last = str(db.execute("select max(trade_date) from bars").fetchone()[0])
        for offset in range(0, len(days), 300):
            stop = min(offset + 300, len(days))
            if days[offset] > last:
                break
            block = db.execute(
                """
                select b.trade_date as d, k.idx, b.volume, b.turn, round(b.close*100) as price
                from bars b join security_master m using(security_id)
                join (select unnest(?) as symbol,unnest(?) as idx) k on k.symbol=m.symbol
                where b.trade_date between ? and ? and b.tradestatus=1
            """,
                [
                    codes.tolist(),
                    list(range(len(codes))),
                    str(days[offset]),
                    str(days[stop - 1]),
                ],
            ).fetchnumpy()
            idx = (
                np.searchsorted(days, block["d"].astype("datetime64[D]").astype(str)),
                block["idx"],
            )
            if np.any(
                (raw["status"][idx] == 1) & (raw["close"][idx] != block["price"])
            ):
                raise ValueError("历史收盘价不一致")
            vol[idx] = block["volume"]
            turn[idx] = np.ma.filled(block["turn"], np.nan)
    lookup = {v: i for i, v in enumerate(codes)}
    for t in range(np.searchsorted(days, last, side="right"), len(days)):
        for code, (price, qty, pct) in readings(root, str(days[t])).items():
            j = lookup.get(code)
            if j is None or raw["status"][t, j] != 1:
                continue
            if raw["close"][t, j] != price:
                raise ValueError("增量收盘价不一致")
            vol[t, j], turn[t, j] = qty, pct
    if np.any((raw["status"] == 1) & (vol <= 0)):
        raise ValueError("存在有效行情缺少成交量")
    return vol, turn


def select(root: Path, raw: dict, *, all_hits: dict | None = None) -> tuple[dict, dict]:
    """不使用信号日以后的结果排序。每个条件只记成交额首名。"""
    p = raw["close"]
    vol, turn = liquidity(root, raw)
    length = eligible(dict(raw, volume=vol))
    traces = []
    indicators(dict(raw, valid=length > 0), trace=traces)
    allowed = ~np.isin(raw["codes"], list(EXAMPLES))
    daily, counts = {}, {}
    for i in range(np.searchsorted(raw["days"], "2019"), len(p)):
        day = str(raw["days"][i])
        j = np.flatnonzero(
            allowed
            & (length[i] >= 60)
            & (p[i] >= 100)
            & (p[i] <= 1000)
            & (raw["amount"][i] >= 5e7)
        )
        f = timing(p[i - 20 : i + 1, j], np.array(traces[i - 3 : i + 1])[:, j])
        v = vol[i, j] / vol[i - 5 : i, j].mean(axis=0)
        volume = (v >= 1.2) & (v <= 2.5) & (p[i, j] >= raw["prev"][i, j])
        pct = turn[i, j]
        cap = float_value(p[i, j] / 100, vol[i, j], pct)
        size = medium(cap, pct)
        window = f["near"] | f["early"]
        groups = {
            "ma": f["above"],
            "near": f["near"],
            "cross": f["cross"],
            "red": f["red"],
            "either": f["near"] | f["red"],
            "either_volume": (f["near"] | f["red"]) & volume,
            "ma_cross": (f["near"] | f["red"]) & f["fresh"],
            "ma_cross_volume": (f["near"] | f["red"]) & f["fresh"] & volume,
            "window": window,
            "fresh": window & f["fresh"],
            "volume": window & volume,
            "size": window & size,
            "both": window & size & volume,
            "near_both": f["near"] & size & volume,
            "early_both": f["early"] & size & volume,
        }
        bands = np.digitize(cap, [20, 50, 100, 150, 300])
        for k in range(6):
            groups[f"band{k}"] = window & (bands == k) & np.isfinite(cap)
        groups["unknown"] = window & ~np.isfinite(cap)
        order = np.lexsort((raw["codes"][j], -raw["amount"][i, j]))
        for name, mask in groups.items():
            mask = mask & f["above"]
            daily.setdefault(name, {})
            counts.setdefault(name, {})
            if not mask.any():
                continue
            if all_hits is not None:
                all_hits.setdefault(day, {})[name] = j[mask]
            counts[name][day] = pct[mask]
            first = j[order[mask[order]][0]]
            daily[name][day] = str(raw["codes"][first])
    return daily, counts


def single(tape, days: list[str], plan: dict) -> dict:
    """独立首名每次重置资金，只统计窗口内已真实完成模拟退出的交易。"""
    outcomes = []
    pending = blocked = 0
    for i, day in enumerate(days):
        if day not in plan:
            continue
        order = plan[day][0]
        code = order["code"]
        if i + 1 >= len(days):
            pending += 1
            continue
        entry = days[i + 1]
        if quarter(day) != quarter(entry):
            blocked += 1
            continue
        pos = buy_order(
            order, tape.get((entry, code)), entry, i + 1, round(CASH * 100), False
        )
        if not pos:
            blocked += 1
            continue
        for index in range(i + 1, len(days)):
            stamp = days[index]
            trade = settle(pos, stamp, index, tape[stamp, code], False, None)
            if trade:
                outcomes.append(trade["net"])
                break
        else:
            pending += 1
    if len(outcomes) + pending + blocked != len(plan):
        raise ValueError("独立首名数量未对平")
    return {
        "closed": len(outcomes),
        "pending": pending,
        "blocked": blocked,
        "mean": float(np.mean(outcomes)) if outcomes else None,
        "median": float(np.median(outcomes)) if outcomes else None,
        "win": float(100 * np.mean(np.array(outcomes) > 0)) if outcomes else None,
    }


def study(root: Path) -> dict:
    """三个期间均从空仓开始，所有登记组使用相同卖法。"""
    ref, tape = frozen(root)
    daily, counts = select(root, tape.raw)
    windows = {}
    for key, start, end in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < end]
        group = {}
        for name, signals in {"official": ref["daily"]["official"], **daily}.items():
            plan = orders(tape, {d: signals[d] for d in days if d in signals})
            values = [counts[name][d] for d in plan] if name in counts else []
            pct = np.concatenate(values) if values else np.array([])
            row = {
                "signals": len(plan),
                "events": len(pct),
                "turn": float(np.nanmedian(pct)) if np.isfinite(pct).any() else None,
            }
            if plan:
                row.update(account(tape, days, plan, set(), False))
                row["flat"] = row["actions"]["flat"] + row["actions"]["sell"]
                row["single"] = single(tape, days, plan)
                if name == "official":
                    if (
                        row["summary"]["total"]
                        != ref["windows"][key]["official"]["summary"]["total"]
                    ):
                        raise ValueError("对照未复现")
                else:
                    row["failed"] = compare(row, group["official"])
                    if row["summary"]["closed"] < 30:
                        row["failed"].append("不足30笔")
            else:
                row["failed"] = ["无信号"]
            group[name] = row
        windows[key] = group
    passed = [
        name for name in daily if all(not g[name]["failed"] for g in windows.values())
    ]
    return {"windows": windows, "passed": passed, "daily": daily}


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / "golden-study-v2.json",
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode(),
    )
    print(result["passed"])
