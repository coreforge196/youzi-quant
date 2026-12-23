"""发布逆势补位智能止盈的模拟回测和独立图表事件，复查按月启动的稳定性。"""

import json
from pathlib import Path
from statistics import median

from desk_replay import replay_desk
from export_fill_points import chart_events
from golden_study import frozen, orders
from ma520_daily_hold_study import load_scores, reviewer
from ma520_smart_exit_study import REPORT, RESULT, SMART
from ma520_train import DATA, digest, save


def stability(study: dict) -> dict:
    """按起始月份分组，每组六个互不重叠的完整年度。"""
    windows = study["years"]["windows"]
    annual = study["years"]["summary"]
    stress = study["sensitivity"]["summary"]
    if len(windows) != 72 or len(annual) != 13:
        raise ValueError("年度账户不完整")
    for results, field in ((annual, "median"), (stress, "stress")):
        if max(results, key=lambda k: results[k][field]) != SMART:
            raise ValueError("年度稳定性排序改变，须重新复核")
    grouped = {}
    for month in range(1, 13):
        group = [g for start, g in windows.items() if int(start[5:7]) == month]
        if len(group) != 6:
            raise ValueError("起始月份不完整")
        grouped[month] = {
            name: median(g[name]["final"] for g in group) for name in annual
        }
    return grouped


def export(root: Path) -> None:
    """复核选定账户后发布新文件，保留实验 82 和已冻结的历史数据。"""
    study = json.loads((root / REPORT).read_bytes())
    groups = stability(study)
    for month, row in groups.items():
        print(
            month,
            *(round(row[k], 2) for k in ("official", "fixed", SMART)),
            max(row, key=row.get),
        )
    _, tape = frozen(root)
    plan = orders(tape, json.loads((root / RESULT).read_bytes())["plans"]["official"])
    scores = load_scores(root, tape)
    days = [day for day in tape.raw["days"].tolist() if day >= "2024"]
    run = replay_desk(
        days, plan, tape, on_close=reviewer(scores, "shorten"), record_actions=True
    )
    recent = study["windows"]["recent"][SMART]
    summary = recent["summary"]
    if (
        run["ledger"][-1]["nav"] != recent["final"]
        or len(run["trades"]) != summary["closed"]
        or sum(t["profit"] > 0 for t in run["trades"]) != recent["wins"]
    ):
        raise ValueError("智能止盈账户不一致")
    stats = dict(
        start="2024 年初",
        end=days[-1],
        total=summary["total"],
        win=summary["win"],
        drawdown=summary["drawdown"],
        **recent["goals"],
    )
    artifact = {
        "days": days,
        "events": chart_events(days, plan, tape, run),
        "backtest": stats,
    }
    target = root / "smart-exit-trades-v1.json"
    save(
        target,
        json.dumps(
            artifact, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode(),
    )
    print(digest(target), len(artifact["events"]), stats)


if __name__ == "__main__":
    export(DATA)
