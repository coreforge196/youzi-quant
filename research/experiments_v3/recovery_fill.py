"""仅在原首名空缺时加入转强信号。逐笔重算仓位冲突和压力净收益。"""

import hashlib
import json
from pathlib import Path

import numpy as np
from anticipate import Tape
from desk_replay import replay_desk
from holding_rotation import account
from period_rank import WINDOWS
from recovery_inputs import FIELDS, factors
from recovery_study import RESULT, inputs
from speed_train import DATA
from start_exit_study import orders
from start_exit_train import frozen, save


def confirm(x: np.ndarray) -> np.ndarray:
    """在当日联合首名上核验量价和行业，缺值不递补。"""
    cash, rank, up, delta = (
        x[:, FIELDS.index(k)]
        for k in ("rising_cash5", "sector_percentile5", "peers_up", "peers_change")
    )
    return (cash > 0.5) & (rank >= 0.75) & (up > 0.5) & (delta > 0)


def screened(root: Path, tape: Tape, source: dict) -> dict:
    """只读取已选首名当时的原始因子。"""
    days = sorted(source)
    t = np.array([tape.days[d] for d in days])
    c = np.array([tape.codes[source[d]] for d in days])
    raw = tape.raw
    indices = []
    for i, j in zip(t, c, strict=True):
        left, right = np.searchsorted(raw["t"], [i, i + 1])
        (k,) = np.flatnonzero(raw["c"][left:right] == j)
        indices.append(k + left)
    matrix = factors(root, raw, t, c, raw["x"][indices])
    return {
        d: source[d] for d, valid in zip(days, confirm(matrix), strict=True) if valid
    }


def compare(prior: dict, summary: dict, number: int) -> list[str]:
    """仅比较原账户与其自身的补充组。"""
    failed = []
    if number < 20:
        failed.append("补充样本")
    if summary["total"] <= prior["total"]:
        failed.append("收益")
    for k, title in (
        ("win", "胜率"),
        ("drawdown", "回撤"),
        ("stress", "加费"),
        ("trimmed", "去三笔"),
    ):
        if (
            summary[k] is None
            or summary[k] < prior[k]
            or (k in ("stress", "trimmed") and summary[k] <= 0)
        ):
            failed.append(title)
    return failed


def run(tape: Tape, days: list, main: dict, extra: dict, original: dict) -> dict:
    """冲突按实际买入日回查，未平仓也视作已买，不把浮盈算作已平仓收入。"""
    base = {d: main[d] for d in days if d in main}
    supplement = {d: extra[d] for d in days if d not in base and d in extra}
    combined = orders(tape, base | supplement)
    result = account(tape, days, combined, set(), False)
    normal = replay_desk(days, orders(tape, base), tape, record_actions=True)
    merged = replay_desk(days, combined, tape, record_actions=True)
    if (
        normal["trades"] != original["trades"]
        or normal["ledger"][-1]["nav"] != original["nav"]
    ):
        raise ValueError("原主策略路径无法复现")

    def bought(book: dict) -> set:
        return {days[i - 1] for i, row in enumerate(book["ledger"]) if row["bought"]}

    before = bought(normal)
    after = bought(merged)
    closed = [trade for trade in merged["trades"] if trade["signal"] in supplement]
    result.update(
        signals=len(supplement),
        bought=len(after & supplement.keys()),
        extra=closed,
        profit=round(sum(trade["profit"] for trade in closed), 2),
        lost=sorted(before - after),
        added=sorted((after & base.keys()) - before),
        failed=compare(original["summary"], result["summary"], len(closed)),
    )
    return result


def study(root: Path) -> dict:
    """按日期独立重启，不跨段携带持仓。"""
    ref, tape = frozen(root)
    daily, _, digest = inputs(root)
    payload = (root / RESULT).read_bytes()
    book = json.loads(payload)
    if book["source"] != digest:
        raise ValueError("首轮结果与训练输入不一致")
    extra = daily["joint_positive"]
    variants = {"all": extra, "confirmed": screened(root, tape, extra)}
    windows = {}
    for label, start, end in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < end]
        group = {}
        for main in ("official", "start_rank"):
            prior = book["windows"][label]["group"][main]
            for variant, picks in variants.items():
                v = run(tape, days, ref["daily"][main], picks, prior)
                group[main + "_" + variant] = v
                print(
                    label,
                    main,
                    variant,
                    len(v["extra"]),
                    len(v["lost"]),
                    round(v["summary"]["total"], 2),
                    v["failed"],
                )
        windows[label] = group
    return {"source": hashlib.sha256(payload).hexdigest(), "windows": windows}


if __name__ == "__main__":
    save(
        DATA / "recovery-fill-v1.json",
        json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
