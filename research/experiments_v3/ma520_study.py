"""均线上方胜率、净增长、联合排序与保护退出的逐季对照。"""

import json
from functools import partial
from pathlib import Path

import numpy as np
from anticipate import Tape
from daily_strength_rotation import compare
from desk_replay import replay_desk, summarize
from golden_study import (
    CASH,
    WINDOWS,
    account,
    buy_order,
    frozen,
    orders,
    quarter,
    settle,
)
from ma520_train import DATA, FILE, META, TARGETS, digest, save
from strength_timing import TEST_QUARTERS

RESULT = "ma520-study-v2.json"


def ordered_indices(codes: np.ndarray, amount: np.ndarray, predictions: dict) -> dict:
    """同日同池各排一次。模型分数越高越优，名次和越小越优。"""

    def rank(scores: np.ndarray) -> np.ndarray:
        if scores.shape != codes.shape or not np.isfinite(scores).all():
            raise ValueError("季度打分缺失")
        return np.lexsort((codes, -amount, -scores))

    ordered = {key: rank(scores) for key, scores in predictions.items()}
    combined = np.argsort(ordered["growth"]) + np.argsort(ordered["direction"])
    ordered["joint"] = rank(-combined)
    return ordered


def choose(codes: np.ndarray, amount: np.ndarray, predictions: dict) -> dict:
    """保留原研究的完整排序与成交额破同分口径。"""
    ordered = ordered_indices(codes, amount, predictions)
    return {key: str(codes[indices[0]]) for key, indices in ordered.items()}


def selections(root: Path, tape: Tape, baseline: dict) -> dict:
    """核验输入指纹、原首名及完整子池，预测和模拟结局隔离。"""
    meta = json.loads((root / META).read_bytes())
    if digest(root / FILE) != meta["data"]:
        raise ValueError("训练集指纹变化")
    with np.load(root / FILE, allow_pickle=False) as b:
        t, c, sub = b["t"], b["c"], b["sub"]
        fields = b["fields"].tolist()
        x = b["x"]
        window = (x[:, fields.index("near")] > 0) | (x[:, fields.index("early")] > 0)
        ratio = x[:, fields.index("volume")]
        volume = (
            window
            & (ratio >= 1.2)
            & (ratio <= 2.5)
            & (x[:, fields.index("change")] >= 0)
        )
        for field in ("days", "codes"):
            np.testing.assert_array_equal(tape.raw[field], b[field])
    preds = {}
    for name in TARGETS:
        path = root / f"ma520-{name}-v1.npy"
        manifest = meta["models"][name]
        if (
            digest(path) != manifest["prediction"]
            or digest(root / f"ma520-{name}-2026Q4.txt") != manifest["model"]
        ):
            raise ValueError("预测文件或末季模型版本不符")
        preds[name] = np.load(path, allow_pickle=False)
    subsets = {
        "ma_cross_volume": ("breakout", sub),
        "window": ("window_joint", window),
        "volume": ("volume_joint", volume),
    }
    signals = {
        k: {} for k in (*TARGETS, "joint", "breakout", "window_joint", "volume_joint")
    }
    days = tape.raw["days"]
    for i in range(np.searchsorted(days, "2019"), len(days)):
        day = str(days[i])
        start, end = np.searchsorted(t, [i, i + 1])
        all_rows = np.arange(start, end)
        for key in ("ma", *subsets):
            indices = all_rows if key == "ma" else all_rows[subsets[key][1][start:end]]
            reference = baseline[key].get(day)
            if not len(indices):
                if reference is not None:
                    raise ValueError("对照信号遗漏")
                continue
            codes = tape.raw["codes"][c[indices]]
            amounts = tape.raw["amount"][i, c[indices]]
            if codes[np.lexsort((codes, -amounts))[0]] != reference:
                raise ValueError("日线、交易池或原排序不一致")
            first = choose(codes, amounts, {k: v[indices] for k, v in preds.items()})
            if key == "ma":
                for name, code in first.items():
                    signals[name][day] = code
            else:
                signals[subsets[key][0]][day] = first["joint"]
    return signals


def protect(tape: Tape, pos: dict, day: str, i: int) -> None:
    """仅收盘生成退出条件，次日成交由统一撮合器决定。"""
    if pos["peak"] >= 1.02 and pos["value"] <= 1.005 * pos["entry_value"]:
        pos.update(trigger=day, reason="浮盈保护")
        return
    if i <= pos["entered"] or pos["value"] > pos["paid"]:
        return
    t = tape.days[day]
    j = tape.codes[pos["code"]]
    if t < 4 or not np.all(tape.raw["status"][t - 4 : t + 1, j] == 1):
        return
    window = tape.raw["close"][t - 4 : t + 1, j]
    if (
        np.array_equal(window[:-1], tape.raw["prev"][t - 3 : t + 1, j])
        and 5 * window[-1] < window.sum()
    ):
        pos.update(trigger=day, reason="失守五日线")


def independent(
    tape: Tape, days: list[str], plan: dict, exit_fn, *, tails: bool = False
) -> dict:
    """逐笔以相同限价及卖法回放。未成交、未结和缺报不冒充平手。"""
    closed = []
    pending = blocked = missing = 0
    for i, day in enumerate(days):
        if day not in plan:
            continue
        if i + 1 >= len(days):
            pending += 1
            continue
        entry = days[i + 1]
        order = plan[day][0]
        code = order["code"]
        if quarter(entry) != quarter(day):
            blocked += 1
            continue
        pos = buy_order(
            order, tape[entry, code], entry, i + 1, round(CASH * 100), False
        )
        if not pos:
            blocked += 1
            continue
        for k in range(i + 1, len(days)):
            date = days[k]
            bar = tape[date, code]
            if not bar:
                missing += 1
                break
            trade = settle(pos, date, k, bar, False, None)
            if trade:
                closed.append(trade["net"])
                break
            if (
                exit_fn
                and not pos.get("trigger")
                and not pos["deferred"]
                and bar[3]
                and not bar[4]
            ):
                exit_fn(pos, date, k)
        else:
            pending += 1
    if len(closed) + pending + blocked + missing != len(plan):
        raise ValueError("独立事件数量不符")
    extremes = (
        {
            "large_gain": sum(x >= 8 for x in closed),
            "large_loss": sum(x <= -3 for x in closed),
        }
        if tails
        else {}
    )
    return {
        **extremes,
        "closed": len(closed),
        "pending": pending,
        "blocked": blocked,
        "missing": missing,
        "win": float(100 * np.mean(np.array(closed) > 0)) if closed else None,
        "mean": float(np.mean(closed)) if closed else None,
        "median": float(np.median(closed)) if closed else None,
    }


def failures(row: dict, base: dict, pool: dict) -> list[str]:
    """均线池改进与正式替换是两个独立条件。"""
    failed = []
    a, b = row["summary"], base["summary"]
    solo = row["single"]
    if solo["missing"] or solo["win"] is None or solo["win"] <= pool["win"]:
        failed.append("独立胜率或覆盖不足")
    if a["closed"] < 30 or a["win"] is None or a["win"] <= b["win"]:
        failed.append("账户胜率或笔数不足")
    if a["total"] <= b["total"]:
        failed.append("收益未提高")
    if a["drawdown"] <= b["drawdown"]:
        failed.append("回撤未缩小")
    if min(a["stress"], a["trimmed"]) <= 0:
        failed.append("压力未盈利")
    return failed


def staggered(
    tape: Tape,
    plans: dict,
    *,
    names: tuple[str, ...] = ("ma", "official", "direction", "joint"),
) -> dict:
    """统一切换启动日和终止日，首日无委托，期末未平仓按扣费净值计。"""
    quarters = TEST_QUARTERS
    calendar = tape.raw["days"].tolist()
    result = {}
    for start, stop in zip(quarters[:-4], quarters[4:], strict=True):
        days = [d for d in calendar if start <= d < stop]
        group = {}
        for name in names:
            signals = plans[name]
            plan = orders(tape, {d: signals[d] for d in days if d in signals})
            group[name] = summarize(replay_desk(days, plan, tape))
        result[start] = group
    return result


def study(root: Path) -> dict:
    """分段检验独立笔、满仓账户、持仓约束和成本压力。"""
    ref, tape = frozen(root)
    control = json.loads((root / "golden-study-v2.json").read_bytes())
    pools = json.loads((root / "golden-events-v2.json").read_bytes())
    daily = selections(root, tape, control["daily"])
    plans = {
        "official": ref["daily"]["official"],
        "ma": control["daily"]["ma"],
        "ma_cross_volume": control["daily"]["ma_cross_volume"],
        "window": control["daily"]["window"],
        "volume": control["daily"]["volume"],
        **daily,
        "direction_exit": daily["direction"],
        "joint_exit": daily["joint"],
    }
    windows = {}
    for key, start, end in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < end]
        group = {}
        for name, signals in plans.items():
            plan = orders(tape, {d: signals[d] for d in days if d in signals})
            fn = partial(protect, tape) if name.endswith("_exit") else None
            row = account(tape, days, plan, set(), False, on_close=fn)
            row["flat"] = row["actions"]["sell"] + row["actions"]["flat"]
            row["signals"] = len(plan)
            row["single"] = independent(tape, days, plan, fn)
            if name in ("ma", "ma_cross_volume", "official", "volume", "window"):
                expected = control["windows"][key][name]
                if (
                    row["summary"] != expected["summary"]
                    or row["flat"] != expected["flat"]
                ):
                    raise ValueError("账户对照未复现")
                for k, v in expected["single"].items():
                    np.testing.assert_allclose(row["single"][k], v, rtol=1e-12)
            elif name.endswith("_joint"):
                a, b = row["summary"], group["joint"]["summary"]
                row["improved"] = (
                    a["win"] > b["win"]
                    and a["total"] > b["total"]
                    and a["drawdown"] >= b["drawdown"]
                )
            else:
                benchmark = "ma_cross_volume" if name == "breakout" else "ma"
                row["failed"] = failures(
                    row, group[benchmark], pools[key]["events"]["ma"]
                )
                row["official_failed"] = compare(row, group["official"])
            group[name] = row
        windows[key] = group
    passed = [
        name
        for name in plans
        if "failed" in windows["full"][name]
        and all(not g[name]["failed"] for g in windows.values())
    ]
    promote = [
        name
        for name in passed
        if all(not g[name]["official_failed"] for g in windows.values())
    ]
    return {
        "staggered": staggered(tape, plans),
        "windows": windows,
        "daily": daily,
        "passed": passed,
        "promote": promote,
        "manifest": digest(root / META),
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / RESULT,
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    print(result["passed"], result["promote"])
