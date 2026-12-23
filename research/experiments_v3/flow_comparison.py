"""实验 41。冻结原信号，比较两段连续账户与每年年初重新空仓的差异。"""
import hashlib
from pathlib import Path
from statistics import median

import numpy as np

from anticipate import Tape
from entry_exit import save
from personal_audit import frozen
from positive_only import SOURCE as STYLE, positive_only
from regime_study import PERIODS
from regime_train import INPUT_HASH
from specialist_audit import SOURCE as SPECIALIST
from style_study import DATA, END, account

POSITIVE = "a7a3ea3b9c21b2c0f4bdef47b5d2bfb2db5a3c3548a252fb7245eab9e5eb396d"
KEYS = ("flow", "specialist", "blend", "typed", "positive")
FULL_YEARS = tuple(str(y) for y in range(2017, 2026))


def sources(root: Path) -> tuple[dict, dict, dict]:
    """读回冻结的首名和持有计划，不根据复盘结果更换策略。"""
    style = frozen(root, STYLE)
    specialized = frozen(root, SPECIALIST)
    cash = frozen(root, POSITIVE)
    if cash["source"] != STYLE or specialized["source"] != style["source"]:
        raise ValueError("三份账本来源不一致")
    picks = dict(specialized["plans"])
    holds = {key: dict.fromkeys(picks[key], 5) for key in picks}
    picks["typed"] = style["plans"]["orders"]["typed"]
    holds["typed"] = style["plans"]["choices"]["typed"]
    picks["positive"] = positive_only(picks["typed"], holds["typed"])
    if list(picks["positive"]) != cash["plans"]:
        raise ValueError("未复现正分才开仓的历史日期")
    holds["positive"] = {day: holds["typed"][day] for day in picks["positive"]}
    references = {}
    for i, (start, _) in enumerate(PERIODS):
        runs = dict(specialized["records"][i])
        if runs["flow"] != style["records"][i]["flow"]:
            raise ValueError("原量价在两个实验中的账户不一致")
        runs["typed"] = style["records"][i]["typed"]
        runs["positive"] = cash["records"][i]
        for key in KEYS:
            src = {"typed": style, "positive": cash}.get(key, specialized)
            if src["results"][i]["start"] != start:
                raise ValueError("原两段起点发生变化")
            references[start, key] = (runs[key], src["results"][i]["rows"][key])
    return picks, holds, references


def annual_summary(rows: dict) -> dict:
    """完整年统计不掺入未结束的 2026 年，合并胜率按平仓笔数计。"""
    full = {year: rows[year] for year in FULL_YEARS}
    result = {}
    for field in ("total", "stress"):
        values = {y: r[field] for y, r in full.items()}
        worst = min(values, key=values.get)
        result[field] = dict(median=median(values.values()), positive=sum(v > 0 for v in values.values()),
                             worst_year=worst, worst=values[worst])
    closed = sum(r["closed"] for r in full.values())
    wins = sum(r["wins"] for r in full.values())
    sensitive = max(full, key=lambda y: abs(full[y]["delta"]))
    result.update(closed=closed, wins=wins, win=100 * wins / closed if closed else None,
                  year=sensitive, delta=full[sensitive]["delta"])
    return result


def assess(segments: dict, summary: dict) -> dict:
    """在五个已冻结选项之间做相对比较，严格条件另列，避免混淆。"""
    relative, strict = {}, {}
    for key in KEYS:
        shortfalls, risks = [], []
        for start, _ in PERIODS:
            row = segments[start][key]
            checks = {
                "标准净收益": row["total"] > 0,
                "平仓数": row["closed"] >= 40,
                "高费净收益": row["stress"] > 0,
                "去三笔重放": row["trimmed"] > 0,
                "最大回撤": row["drawdown"] >= -30,
                "胜率": row["win"] is not None and row["win"] >= 60,
            }
            required = {"标准净收益", "平仓数"}
            if start == "2024":
                required.update(("高费净收益", "去三笔重放"))
            for name, ok in checks.items():
                if not ok:
                    risks.append(f"{start} 起算{name}")
                    if name in required:
                        shortfalls.append(risks[-1])
        for field, label in (("total", "标准"), ("stress", "高费")):
            if summary[key][field]["median"] <= 0:
                risks.append(f"完整年{label}中位数")
        relative[key] = shortfalls
        strict[key] = risks
    recent = segments["2024"]
    selected = max((key for key in KEYS if not relative[key]), default=None,
                   key=lambda k: (recent[k]["stress"], summary[k]["total"]["median"], recent[k]["win"]))
    return dict(selected=selected, relative_failures=relative, strict_failures=strict)


def study(root: Path) -> dict:
    """两段复现和逐年重启都由相同单仓引擎执行，并用独立单股回放器对账。"""
    picks, holds, references = sources(root)
    path = root / "anticipate-19.npz"
    if hashlib.sha256(path.read_bytes()).hexdigest() != INPUT_HASH:
        raise ValueError("原冻结行情摘要不符")
    with np.load(path, allow_pickle=False) as src:
        tape = Tape({k: src[k] for k in ("days", "codes", "opening", "close", "amount", "status", "prev")})
    days = tape.raw["days"].tolist()
    if days[-1] != END or days != sorted(set(days)):
        raise ValueError("日历与原研究不符")
    segments, annual, summary, records = {}, {}, {}, {}
    for start, stop in PERIODS:
        period = [d for d in days if start <= d < stop]
        segments[start] = {}
        for key in KEYS:
            ref, expected = references[start, key]
            row, _ = account(period, tape, picks[key], holds[key], ref)
            if any(row[k] != expected[k] for k in ("total", "stress", "win", "closed", "drawdown",
                                                    "trimmed", "removed", "years", "month")):
                raise ValueError("两段账户统计与原账本不一致")
            segments[start][key] = row
    for key in KEYS:
        annual[key], records[key] = {}, {}
        for year in (*FULL_YEARS, END[:4]):
            period = [d for d in days if d.startswith(year)]
            row, runs = account(period, tape, picks[key], holds[key], None)
            source = segments["2017" if year < "2024" else "2024"][key]
            yearly = {k: row[k] for k in ("start", "end", "total", "stress", "win", "closed", "drawdown", "remaining")}
            yearly.update(wins=sum(t["profit"] > 0 for t in runs[0]["trades"]),
                          delta=row["total"] - source["years"][year])
            annual[key][year] = yearly
            records[key][year] = runs
        summary[key] = annual_summary(annual[key])
    return dict(revision="flow-comparison-41", end=END, sources=[STYLE, SPECIALIST, POSITIVE],
                segments=segments, annual=annual, summary=summary, assessment=assess(segments, summary),
                records=records)


if __name__ == "__main__":
    save(study(DATA), DATA)
