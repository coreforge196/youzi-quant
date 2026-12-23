"""实验 46。仅对量价择强的冻结研究路径做损益拆分，不训练或修改原记录。"""
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from anticipate import Tape
from anticipate_inputs import FEATURES
from flow_comparison import sources
from personal_audit import frozen
from regime_train import INPUT_HASH
from short_flow import PARENT_LEDGER
from style_study import DATA, END, account
from youzi_quant.services.short_portfolio import CASH

COMPARISON = "be0c28f85d32a5af412f02d41f214a3737cefefec1afbb948ad2f277a2d1765a"
WINDOWS = (("2017", "2024"), ("2024", "9999"), ("2026", "9999"))


def equal(actual: float, expected: float) -> None:
    """金额按分核对，收益率和占比另按原浮点值精确检查。"""
    if not math.isclose(actual, expected, rel_tol=0, abs_tol=.01):
        raise ValueError("汇总金额未对平")


def drawdown(ledger: list[dict]) -> dict:
    """取首次达到的最深谷底。峰顶若多次出现，取该谷底之前最近一次。"""
    values = [ledger[0]["before"], *(row["nav"] for row in ledger)]
    dates = [None, *(row["day"] for row in ledger)]
    peak = left = right = 0
    deepest = 0.
    for i, nav in enumerate(values):
        if nav >= values[peak]:
            peak = i
        drop = 100 * (nav / values[peak] - 1)
        if drop < deepest:
            left, right, deepest = peak, i, drop
    recovery = next((i for i in range(right + 1, len(values)) if values[i] >= values[left]), None)
    moves = [values[i] - values[i-1] for i in range(left+1, right+1)]
    gains = sum(x for x in moves if x > 0)
    losses = sum(-x for x in moves if x < 0)
    equal(losses - gains, values[left] - values[right])
    return dict(percent=deepest, peak=dates[left], trough=dates[right], fall_days=right-left,
                recovery=dates[recovery] if recovery and right else None,
                repair_days=recovery-right if recovery and right else None,
                down_amount=losses, up_amount=gains, decline=losses-gains)


def streak(profits: list[float]) -> dict:
    """按平仓计数，持平中断，笔数相同取较早达到的连亏。"""
    count = longest = 0
    loss = amount = 0.
    for profit in profits:
        if profit >= 0:
            count, loss = 0, 0.
            continue
        count += 1
        loss -= profit
        if count > longest:
            longest, amount = count, loss
    return dict(count=longest, loss=amount)


def totals(profits: list[float]) -> dict:
    """只计已平仓，亏损绝对额以正数记录，净贡献保留符号。"""
    wins = [p for p in profits if p > 0]
    losses = [-p for p in profits if p < 0]
    gain, loss = sum(wins), sum(losses)
    return dict(closed=len(profits), wins=len(wins), losses=len(losses),
                win=100*len(wins)/len(profits) if profits else None,
                gross_gain=gain, gross_loss=loss, net=gain-loss)


def trading(profits: list[float]) -> dict:
    """以实际账户的每笔扣费金额计算盈亏比和盈利集中程度。"""
    stats = totals(profits)
    gain, loss = stats["gross_gain"], stats["gross_loss"]
    average_win = gain/stats["wins"] if stats["wins"] else None
    average_loss = loss/stats["losses"] if stats["losses"] else None
    top = sum(sorted((x for x in profits if x > 0), reverse=True)[:3])
    return dict(stats, flat=len(profits)-stats["wins"]-stats["losses"], average_win=average_win,
                average_loss=average_loss, payoff=average_win/average_loss if average_win and average_loss else None,
                profit_factor=gain/loss if loss else None, streak=streak(profits),
                top3=top, top3_share=100*top/gain if gain else None)


def bucket(breadth: float, opening: int, reference: int) -> tuple[str, str]:
    """市场宽度在收盘可用，跳空必须等到实际下一交易日开盘后方可观察。"""
    if not .50 < breadth <= 1 or min(opening, reference) <= 0:
        raise ValueError("市场宽度或成交价格不符")
    market = "普涨" if breadth > .70 else "过半"
    gap = "高开" if opening > reference else "低开" if opening < reference else "平开"
    return market, gap


def decompose(trades: list[dict], tape: Tape, breadth: dict[str, float]) -> dict:
    """每一笔平仓进入三张独立表，避免跨维度重复计入。"""
    pools = {"exit": {"止损": [], "跟踪止盈": [], "到期": []},
             "market": {"过半": [], "普涨": []}, "gap": {"低开": [], "平开": [], "高开": []}}
    for trade in trades:
        i = tape.days[trade["signal"]]
        j = tape.codes[trade["code"]]
        if tape.days[trade["entry"]] != i+1:
            raise ValueError("买入未使用信号后首个交易日")
        market, gap = bucket(breadth[trade["signal"]], int(tape.raw["opening"][i+1, j]),
                             int(tape.raw["close"][i, j]))
        pools["exit"][trade["reason"]].append(trade["profit"])
        pools["market"][market].append(trade["profit"])
        pools["gap"][gap].append(trade["profit"])
    summary = {}
    all_profit = sum(t["profit"] for t in trades)
    for dimension, groups in pools.items():
        reports = {key: totals(values) for key, values in groups.items()}
        if sum(r["closed"] for r in reports.values()) != len(trades):
            raise ValueError("分类遗漏或重复")
        equal(sum(r["net"] for r in reports.values()), all_profit)
        summary[dimension] = reports
    return summary


def diagnose(row: dict, run: dict, tape: Tape, breadth: dict[str, float]) -> dict:
    """对账标准费用路径，压力费用重放只说明路径敏感性。"""
    profits = [t["profit"] for t in run["trades"]]
    stats = trading(profits)
    decline = drawdown(run["ledger"])
    if (stats["closed"] != row["closed"] or not math.isclose(stats["win"], row["win"])
            or not math.isclose(decline["percent"], row["drawdown"], abs_tol=1e-10)):
        raise ValueError("平仓胜率或最大回撤与原结果不同")
    equal(stats["net"], run["realized"])
    equal(stats["net"]+run["floating"], run["ledger"][-1]["nav"]-CASH)
    return dict(total=row["total"], stress=row["stress"], trimmed=row["trimmed"],
                fees=run["fees"], fee_on_start=100*run["fees"]/CASH,
                stress_delta=row["stress"]-row["total"], remaining=run["remaining"], floating=run["floating"],
                drawdown=decline, trades=stats, groups=decompose(run["trades"], tape, breadth))


def study(root: Path) -> dict:
    """核对实验 29 首名与实验 41 账户、实验 44 聚合结果。输出不含股票或逐笔记录。"""
    filename = root / "anticipate-19.npz"
    with filename.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != INPUT_HASH:
            raise ValueError("原始日线与冻结研究不一致")
    picks = frozen(root, PARENT_LEDGER)["plans"]["flow"]
    _, _, references = sources(root)
    history = frozen(root, COMPARISON)
    if history["revision"] != "flow-comparison-41" or history["end"] != END:
        raise ValueError("跨期账户版本错误")
    prior = json.loads(Path(__file__).with_name("community_44.json").read_text(encoding="utf-8"))
    with np.load(filename, allow_pickle=False) as archive:
        raw = {k: archive[k] for k in ("days", "codes", "close", "opening", "prev", "status", "amount")}
        times, first = np.unique(archive["t"], return_index=True)
        shares = archive["x"][first, FEATURES.index("breadth")]
        breadth = dict(zip(raw["days"][times].tolist(), shares.tolist(), strict=True))
    tape = Tape(raw)
    report = {}
    for start, stop in WINDOWS:
        days = [d for d in raw["days"].tolist() if start <= d < stop]
        if start == "2026":
            ref = history["records"]["flow"][start]
            stats = history["annual"]["flow"][start]
        else:
            ref = references[start, "flow"][0]
            stats = history["segments"][start]["flow"]
        row, runs = account(days, tape, picks, dict.fromkeys(picks, 5), ref)
        for key in ("total", "stress", "closed", "win", "drawdown"):
            if row[key] != stats[key]:
                raise ValueError("未复现实验 41")
        if start == "2026":
            if row["total"] != prior["annual"][start]["flow"]:
                raise ValueError("未复现实验 44 年度收益")
        elif any(row[k] != prior["segments"][start]["flow"][k]
                 for k in ("total", "stress", "closed", "win", "drawdown", "trimmed")):
            raise ValueError("未复现实验 44 分段账户")
        report[start] = diagnose(row, runs[0], tape, breadth)
    return dict(revision="flow-loss-46", end=END, segments=report)


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
