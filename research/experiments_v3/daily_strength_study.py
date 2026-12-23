"""在同一单仓账本验证无信号日每日补充首名的实际代价。"""

import hashlib
import json
from pathlib import Path

import numpy as np
from daily_strength_train import DATA, META, SCORES, inputs
from desk_replay import replay_desk
from holding_rotation import account
from period_rank import WINDOWS
from start_exit_study import orders
from start_exit_train import frozen, save
from youzi_quant.services.daily_strength import DIGEST, MODEL, rank


def plans(root: Path, raw: dict, official: dict) -> dict:
    """复核季度训练记录，只在原策略无信号时补充首名。"""
    meta = json.loads((root / META).read_bytes())
    folds = meta["training"]["folds"]
    if len(folds) != 32 or any(f["last"] >= f["start"] for f in folds):
        raise ValueError("训练时点异常")
    if (
        hashlib.sha256((root / MODEL).read_bytes()).hexdigest() != meta["model"]
        or meta["model"] != DIGEST
    ):
        raise ValueError("模型版本不符")
    if hashlib.sha256((root / SCORES).read_bytes()).hexdigest() != meta["scores"]:
        raise ValueError("预测校验失败")
    scores = np.load(root / SCORES, allow_pickle=False)
    ids, x = inputs(raw)
    times = raw["t"][ids]
    codes = raw["codes"][raw["c"][ids]]
    result = {
        name: dict(official) for name in ("official", "plain", "daily", "positive")
    }
    for t in range(np.searchsorted(raw["days"], "2019"), len(raw["days"])):
        day = str(raw["days"][t])
        left, right = np.searchsorted(times, [t, t + 1])
        if day in official or left == right:
            continue
        part = slice(left, right)
        top, active = rank(codes[part], x[part], scores[part])
        plain, _ = rank(codes[part], x[part], scores[part], prefer_active=False)
        first = left + top[0]
        result["plain"][day] = str(codes[left + plain[0]])
        result["daily"][day] = str(codes[first])
        if active[top[0]] and scores[first] > 0:
            result["positive"][day] = str(codes[first])
    return result


def failures(row: dict, base: dict) -> list[str]:
    """根据登记条件判定，不能以覆盖率抵消收益恶化。"""
    s, b = row["summary"], base["summary"]
    checks = {
        "补充平仓不足30笔": row["extra"] < 30,
        "空仓未减少": row["flat"] >= base["flat"],
        "胜率未提高": s["win"] is None or s["win"] <= b["win"],
        "收益未提高": s["total"] <= b["total"],
        "回撤加深": s["drawdown"] < b["drawdown"],
        "加费未盈利": s["stress"] <= 0,
        "去三笔未盈利": s["trimmed"] <= 0,
    }
    return [k for k, failed in checks.items() if failed]


def study(root: Path) -> dict:
    """用真实交易日逐段从空仓开始，记录未平仓、挤占与补充成交。"""
    ref, tape = frozen(root)
    official = ref["daily"]["official"]
    variants = plans(root, tape.raw, official)
    windows = {}
    for key, start, end in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < end]
        group = {}
        original_entries = set()
        for name, signals in variants.items():
            plan = orders(tape, {d: signals[d] for d in days if d in signals})
            row = account(tape, days, plan, set(), False)
            run = replay_desk(days, plan, tape, record_actions=True)
            ledger = run["ledger"]
            entries = {days[i - 1] for i, r in enumerate(ledger) if r["bought"]}
            if name == "official":
                expected = ref["windows"][key][name]["summary"]
                if any(expected[k] != v for k, v in row["summary"].items()):
                    raise ValueError("原版未复现")
                original_entries = entries
            extra = [t for t in run["trades"] if t["signal"] not in official]
            row.update(
                days=len(days),
                signals=len(plan),
                flat=sum(not r["holding"] for r in ledger),
                extra=len(extra),
                extra_win=round(
                    100 * sum(t["profit"] > 0 for t in extra) / len(extra), 2
                )
                if extra
                else None,
                extra_net=round(sum(t["profit"] for t in extra), 2),
                displaced=len(original_entries - entries),
            )
            if name != "official":
                row["failed"] = failures(row, group["official"])
            group[name] = row
        windows[key] = group
    return {
        "windows": windows,
        "passed": {
            name: all(not windows[k][name]["failed"] for k in ("early", "recent"))
            for name in variants
            if name != "official"
        },
    }


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / "daily-strength-study-v1.json",
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False).encode(),
    )
    print(result["passed"])
