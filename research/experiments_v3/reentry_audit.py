"""逐一删除择机再入独有信号，检验净收益差对单次入场的敏感性。"""

import hashlib
import json
from pathlib import Path

from anticipate import Tape
from reentry_study import WINDOWS, run_path
from reentry_train import SCORES
from speed_train import DATA
from start_exit_study import orders
from start_exit_train import frozen, save
from youzi_quant.services.short_portfolio import CASH


def paired(tape: Tape, days: list[str], plan: dict, scores: dict) -> dict:
    """相同删除条件下重放两本账，包含所有后续仓位变化和费用。"""
    nav = {}
    for method in ("edge", "wait"):
        run = run_path(tape, days, plan, method, scores, False)
        nav[method] = run["ledger"][-1]["nav"]
    return {**nav, "gap": 100 * (nav["edge"] - nav["wait"]) / CASH}


def audit(tape: Tape, days: list[str], plan: dict, scores: dict, group: dict) -> dict:
    """按实际新增买入日反查前一日信号，含末日仍持有的委托。"""
    base = paired(tape, days, plan, scores)
    if any(base[k] != group[k]["nav"] for k in ("edge", "wait")):
        raise ValueError("主检验账户未复现")
    extra = group["edge"]["buys"].keys() - group["wait"]["buys"].keys()
    rows = []
    for entry in sorted(extra):
        signal = days[days.index(entry) - 1]
        if (
            signal not in plan
            or plan[signal][0]["code"] != group["edge"]["buys"][entry]
        ):
            raise ValueError("删除信号与买入不匹配")
        reduced = plan.copy()
        del reduced[signal]
        case = paired(tape, days, reduced, scores)
        rows.append(
            {
                "signal": signal,
                "entry": entry,
                **case,
                "reversed": base["gap"] * case["gap"] < 0,
            }
        )
    return {"base": base, "cases": rows}


def study(root: Path) -> dict:
    """核验首轮分数摘要，保留全部删除检验。"""
    ref, tape = frozen(root)
    plan = orders(tape, ref["daily"]["start_rank"])
    source = json.loads((root / "reentry-results-v1.json").read_bytes())
    blob = (root / SCORES).read_bytes()
    if hashlib.sha256(blob).hexdigest() != source["scores_sha256"]:
        raise ValueError("首轮打分已变化")
    scores = json.loads(blob)["predictions"]
    result = {}
    for name, start, stop in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < stop]
        selected = {d: plan[d] for d in days if d in plan}
        result[name] = audit(tape, days, selected, scores, source["windows"][name])
    return result


if __name__ == "__main__":
    result = study(DATA)
    save(
        DATA / "reentry-audit-v1.json",
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    for window, row in result.items():
        print(
            window,
            round(row["base"]["gap"], 2),
            [(r["entry"], round(r["gap"], 2), r["reversed"]) for r in row["cases"]],
        )
