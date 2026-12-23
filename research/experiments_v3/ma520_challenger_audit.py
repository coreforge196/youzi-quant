"""逐日恢复一次原首名，核对非强市替换是否依赖单次换股。"""

import json
from pathlib import Path
from statistics import median

from desk_replay import replay_desk, summarize
from golden_study import CASH, frozen, orders
from holding_rotation import replay_scenarios
from ma520_challenger import META
from ma520_challenger_study import BASE, REPORT, START
from ma520_daily_hold_study import load_scores, reviewer
from ma520_train import DATA, digest, save

OUTPUT = "ma520-challenger-audit-v1.json"


def restore(original: dict, alternative: dict, day: str) -> dict:
    """只改变一个已有信号，不修改原计划和其他日期。"""
    if original.keys() != alternative.keys() or day not in original:
        raise ValueError("缺少同日可比信号")
    return {**alternative, day: original[day]}


def study(root: Path) -> dict:
    """完整重算每条路径，复核原本金、持仓冲突与平仓收益。"""
    prior = json.loads((root / REPORT).read_bytes())
    if prior["training"] != digest(root / META):
        raise ValueError("模型清单不符")
    _, tape = frozen(root)
    calendar = tape.raw["days"].tolist()
    days = [d for d in calendar if d >= START]
    fn = reviewer(load_scores(root, tape), "shorten")
    signals = prior["signals"]
    original = orders(tape, signals["official"])
    other = orders(tape, signals["other"])
    baseline = prior["windows"]["full"][BASE]
    changes = {}
    for day, stock in signals["other"].items():
        if stock == signals["official"][day]:
            continue
        path = restore(original, other, day)
        run = replay_desk(days, path, tape, on_close=fn)
        stats = summarize(run)
        final = run["ledger"][-1]["nav"]
        changes[day] = {
            "final": final,
            "win": stats["win"],
            "drawdown": stats["drawdown"],
            "better": final > baseline["final"]
            and stats["win"] > baseline["summary"]["win"]
            and stats["drawdown"] > baseline["summary"]["drawdown"],
        }
    if len(changes) != prior["events"]["rows"]["other"]["switches"]:
        raise ValueError("恢复信号数不一致")
    windows = {}
    for start, group in prior["years"]["windows"].items():
        ref = group["official"]
        year = calendar[tape.days[ref["start"]] : tape.days[ref["end"]] + 1]
        windows[start] = {}
        for name, plan, rule in (
            ("official", original, None),
            (BASE, original, fn),
            ("other", other, fn),
        ):
            run, stress, trimmed = replay_scenarios(
                tape, year, plan, set(), False, on_close=rule
            )
            if run["ledger"][-1]["nav"] != group[name]["final"]:
                raise ValueError("年度期末不符")
            windows[start][name] = {
                "stress": stress["ledger"][-1]["nav"],
                "trimmed": trimmed["ledger"][-1]["nav"],
            }
    summary = {}
    for name in ("official", BASE, "other"):
        summary[name] = {}
        for mode in ("stress", "trimmed"):
            values = [r[name][mode] for r in windows.values()]
            summary[name][mode] = {
                "median": median(values),
                "positive": sum(v > CASH for v in values),
            }
    return {
        "source": digest(root / REPORT),
        "changes": changes,
        "windows": windows,
        "summary": summary,
    }


if __name__ == "__main__":
    result = study(DATA)
    save(DATA / OUTPUT, json.dumps(result, indent=2, allow_nan=False).encode())
    print(result["summary"])
