"""实验 59。只向信号日筛选传入历史截面，核对三组选择及模拟下单边界。"""
import json
from pathlib import Path

import numpy as np
import pytest

import strength_gate as study


def signal():
    """合成同一行业的 10 只股票。第 2、3 只通过，原第 1 只未通过。"""
    days = np.busday_offset("2025-01-02", np.arange(28)).astype(str)
    codes = np.array([f"60000{i}" for i in range(10)])
    close = np.full((len(days), 10), 500, dtype=np.int32)
    close[5:10, 1:3] = 515
    close[10:, 1:3] = 531
    amount = np.full(close.shape, 1e8)
    amount[5, 1:3] = 1.5e8
    prev = np.vstack([close[0], close[:-1]])
    tape = study.Tape(dict(days=days, codes=codes, close=close, opening=prev.copy(),
                           prev=prev, amount=amount, status=np.ones_like(close)))
    day = str(days[19])
    snapshots = np.array([days[0], day, days[20]])
    mapping = np.zeros((3, 10), dtype=int)
    mapping[0] = 1
    # 第 3 只在原量价排序中领先第 2 只，不按代码挑选。
    return tape, {day: ["600000", "600002", "600001"]}, snapshots, mapping


def test_only_formal_pool_survives_and_later_labels_do_not_change_rank():
    picks = {"2025-01-02": [dict(code="600001", size=2)]}
    events = [dict(day="2025-01-02", code=f"60000{i}", ranks=dict(flow=i), status="未成交")
              for i in (2, 0, 1)]
    expected = {"2025-01-02": ["600001", "600002"]}
    assert study.eligible(events, picks) == expected
    events[0].update(status="已退出", exit="2025-01-10")
    assert study.eligible(events, picks) == expected
    with pytest.raises(ValueError, match="排序"):
        study.eligible(events + [events[0]], picks)


def test_no_same_day_industry_or_future_prices_and_stable_order():
    tape, pools, snapshots, mapping = signal()
    day, = pools
    plans, daily = study.screen(tape, pools, snapshots, mapping)
    assert daily == {day: 2}
    assert plans["flow"][day][0]["code"] == "600000"
    assert plans["gate"] == {}
    assert plans["strong"][day] == [dict(day=day, code="600002", price=5.31, risk=3)]
    tape.raw["close"][20:] = 1
    tape.raw["status"][20:] = 3
    mapping[1:] = 7
    assert study.screen(tape, pools, snapshots, mapping) == (plans, daily)
    with pytest.raises(ValueError, match="历史行业"):
        study.screen(tape, pools, snapshots[1:], mapping[1:])


def test_strong_first_and_no_strong_stock():
    tape, pools, snapshots, mapping = signal()
    day, = pools
    pools[day] = ["600002", "600000"]
    plans, _ = study.screen(tape, pools, snapshots, mapping)
    assert plans["gate"] == plans["strong"] == plans["flow"]
    mapping[0] = 0
    plans, daily = study.screen(tape, pools, snapshots, mapping)
    assert not plans["strong"] and not plans["gate"] and daily[day] == 0
    assert plans["flow"]


def test_no_replacement_if_chosen_stock_opens_above_limit():
    tape, pools, snapshots, mapping = signal()
    plans, _ = study.screen(tape, pools, snapshots, mapping)
    tape.raw["opening"][20, 2] = 540
    report = study.account(tape.raw["days"].tolist(), plans["strong"], tape)
    assert report["signals"] == 1
    assert report["standard"]["bought"] == 0 and report["standard"]["missed"] == 1
    assert report["standard"]["win"] is None and report["standard"]["rate"] is None


def test_predeclared_thresholds_apply_together():
    def row(total):
        return dict(standard=dict(total=total, closed=40, win=60., drawdown=-30., accelerated=8),
                    stress=dict(total=total), trimmed=dict(total=total))

    base, main = row(1.), row(2.)
    assert not study.failures(main, base)
    main["standard"].update(win=59.99, closed=39, accelerated=7, drawdown=-30.01)
    main["stress"]["total"] = 1.
    main["trimmed"]["total"] = 0.
    assert set(study.failures(main, base)) == {"stress", "trimmed", "win", "closed", "accelerated", "drawdown"}


def test_daily_matches_and_three_replays_are_reconciled():
    report = json.loads(Path(__file__).with_name("strength_59.json").read_bytes())
    assert len(report["daily"]) == 839
    for start, stop in study.WINDOWS:
        groups = report["segments"][start]
        daily = [n for d, n in report["daily"].items() if start <= d < stop]
        c = groups["coverage"]
        assert sum(daily) == c["matched"]
        assert c["empty"] + c["single"] + c["multi"] == len(daily) == c["days"]
        assert c["single"] + c["multi"] == groups["strong"]["signals"]
        assert c["changed"] + groups["gate"]["signals"] == groups["strong"]["signals"]
        for name in ("flow", "gate", "strong"):
            group = groups[name]
            for case in ("standard", "stress", "trimmed"):
                row = group[case]
                assert row["bought"] == row["remaining"] + row["closed"]
                assert row["accelerated"] <= row["closed"]
                assert row["bought"] + row["occupied"] + row["missed"] + group["pending"] == (
                    group["signals"] - (group["removed"] if case == "trimmed" else 0)
                )
    assert report["qualified"] == all(not report["segments"][y]["failed"] for y in ("2017", "2024"))
