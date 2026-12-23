"""实验 52。冻结原量价首名，按信号日诊断启动机会与单仓路径。"""
from collections import defaultdict
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from flow_comparison import sources
from flow_drawdown import COMPARISON, WINDOWS
from leader_train import OUTPUT
from personal_audit import frozen
from rank_coverage import rankings
from short_flow import PARENT_LEDGER
from slot_study import positions
from speed_study import verify
from speed_train import DATA, END, FILE
from style_study import account


def breakdown(pool: dict[str, list[tuple[int, int]]], stop: int, bought: set[str],
              blocked: set[str], actual: set[str]) -> dict:
    """每个信号日只计一次。列表按原排名给出（结算日序号，独立成交标签）。"""
    if bought & blocked or not actual <= bought:
        raise ValueError("账户状态冲突")
    incomplete = empty = quiet = 0
    missed = [0, 0, 0]
    occupied = blocked_first = unfilled = captured = 0
    for day, candidates in pool.items():
        if not candidates:
            raise ValueError("信号日缺少候选")
        if any(end > stop for end, _ in candidates):
            incomplete += 1
            continue
        stages = [stage for _, stage in candidates]
        if not set(stages) <= {0, 1, 2, 3}:
            raise ValueError("存在未知结局")
        top = stages[0]
        if (day in actual) != (top == 3 and day in bought):
            raise ValueError("账户实际命中与独立成交不符")
        if max(stages) == 0:
            empty += 1
        elif max(stages) < 3:
            quiet += 1
        else:
            occupied += int(day in blocked)
            if top != 3:
                missed[top] += 1
            elif day in blocked:
                blocked_first += 1
            elif day not in bought:
                unfilled += 1
            else:
                captured += 1

    complete = len(pool) - incomplete
    opportunities = complete - empty - quiet
    first_hits = opportunities - sum(missed)
    free_missed = sum(missed) - (occupied - blocked_first)
    if first_hits != blocked_first + unfilled + captured:
        raise ValueError("排名分解未对平")
    if opportunities != occupied + free_missed + unfilled + captured:
        raise ValueError("账户分解未对平")
    return dict(signals=len(pool), incomplete=incomplete, complete=complete, none_buyable=empty,
                buyable_no_hit=quiet, opportunities=opportunities,
                rank_first=dict(unfilled=missed[0], slow=missed[1], reversal=missed[2],
                                first_hits=first_hits, blocked_hits=blocked_first),
                account_first=dict(occupied=occupied, free_rank_miss=free_missed,
                                   free_unfilled_hit=unfilled, captured=captured),
                ranking_main=free_missed > max(occupied, unfilled))


def study(root: Path) -> dict:
    """先复现完整入围池和排名，再关联原结局及三段原账户。只输出日数和汇总。"""
    prior = frozen(root, PARENT_LEDGER)
    events, calendar = rankings(root, prior)
    picks = prior["plans"]["flow"]
    ranked = defaultdict(list)
    for event in events:
        rank = event["ranks"]["flow"]
        if rank:
            ranked[event["day"]].append((rank, event["code"]))
    if ranked.keys() != picks.keys():
        raise ValueError("入围日不符")

    with np.load(root / OUTPUT, allow_pickle=False) as leader, np.load(root / FILE, allow_pickle=False) as speed:
        rows = leader["rows"]
        labels = {key: speed[key][rows] for key in ("known", "stage")}
        keys = zip(speed["days"][rows].tolist(), speed["codes"][rows].tolist(), strict=True)
        lookup = {key: i for i, key in enumerate(keys)}
    if len(lookup) != len(rows):
        raise ValueError("冻结样本有重复")
    pools = {}
    for day, rows_for_day in ranked.items():
        sequence = sorted(rows_for_day)
        if [r for r, _ in sequence] != list(range(1, len(sequence) + 1)):
            raise ValueError("入围池排名不连续")
        ids = [lookup[day, code] for _, code in sequence]
        pools[day] = list(zip(labels["known"][ids].tolist(), labels["stage"][ids].tolist(), strict=True))

    with np.load(root / "anticipate-19.npz", allow_pickle=False) as raw:
        tape = Tape({k: raw[k] for k in ("days", "codes", "close", "opening", "prev", "status", "amount")})
    np.testing.assert_array_equal(calendar, tape.raw["days"])
    _, _, references = sources(root)
    baseline = frozen(root, COMPARISON)
    report = {}
    for start, stop in WINDOWS:
        days = [d for d in calendar.tolist() if start <= d < stop]
        signals = {d: picks[d] for d in days if d in picks}
        if start == "2026":
            ref = baseline["records"]["flow"][start]
            expected = baseline["annual"]["flow"][start]
        else:
            ref = references[start, "flow"][0]
            expected = baseline["segments"][start]["flow"]
        stats, runs = account(days, tape, signals, dict.fromkeys(signals, 5), ref)
        run = runs[0]
        verify(run, tape, lookup, labels)
        bought, blocked = positions(days, signals, run, tape, False)
        actual = {t["signal"] for t in run["trades"] if labels["stage"][lookup[t["signal"], t["code"]]] == 3}
        if len(actual) != stats["accelerated"] or any(stats[k] != expected[k] for k in ("total", "closed", "win")):
            raise ValueError("单仓账本未复现")
        summary = breakdown({d: pools[d] for d in signals}, tape.days[days[-1]], bought, set(blocked), actual)
        summary["account"] = dict(**stats["orders"], closed=stats["closed"], hits=len(actual),
                                  total=stats["total"], win=stats["win"])
        report[start] = summary
    return dict(revision="launch-funnel-52", end=END, segments=report,
                ranking_main_both=all(report[y]["ranking_main"] for y in ("2017", "2024")))


if __name__ == "__main__":
    print(json.dumps(study(DATA), ensure_ascii=False, allow_nan=False, indent=2))
