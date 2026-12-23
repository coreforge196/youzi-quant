"""实验 55。只用合成日历验证单仓、费用及退出时序，再与脱敏汇总对账。"""
import json
from pathlib import Path

import numpy as np
import pytest

from desk_replay import MissingExitError, Tape, charge, replay_desk, shares_at_cap


def sample(start="2026-03-02"):
    """合成平开平收的 5 元主板股票，仅用于测试。"""
    days = [str(d) for d in np.busday_offset(start, np.arange(12))]
    raw = dict(days=days, codes=["600001"])
    for k in ("opening", "close", "prev", "amount"):
        raw[k] = np.full((len(days), 1), 500)
    raw["status"] = np.ones((len(days), 1))
    return days, {days[0]: [dict(day=days[0], code="600001", price=5.)]}, Tape(raw)


def test_cross_quarter_never_retries():
    run = replay_desk(*sample("2026-03-31"))
    assert run["cross_quarter"] == run["skipped"] == 1
    assert run["cash"] == 40000 and not run["trades"]


def test_limit_and_lot_cost_in_fen():
    days, picks, tape = sample()
    tape.raw["opening"][1] = 505
    assert replay_desk(days, picks, tape)["skipped"] == 1
    tape.raw["opening"][1] = 504
    trade, = replay_desk(days, picks, tape)["trades"]
    assert trade["shares"] == 7900
    assert trade["exit"] == days[6] and not trade["at_open"]
    assert shares_at_cap(50040, 500, False) == 100
    assert shares_at_cap(50039, 500, False) == 0
    assert shares_at_cap(50040, 500, True) == 0
    assert charge(50000, True, True) == 90
    assert charge(50000, False, True) == 115
    assert shares_at_cap(999999999, 100, False) == 1_000_000


def test_fees_and_unrealized_are_not_double_charged():
    days, picks, tape = sample()
    open_run = replay_desk(days[:2], picks, tape)
    run = replay_desk(days, picks, tape)
    assert open_run["floating"] == -82.95 and open_run["remaining"] == 1
    assert open_run["ledger"][-1]["nav"] == run["cash"] == 39917.05
    assert run["fees"] == 82.95 and run["floating"] == 0
    assert replay_desk(days, picks, tape, True)["fees"] == 161.95


@pytest.mark.parametrize("price", [450, 550])
def test_exit_trigger_is_not_executed_same_day_or_on_limit(price):
    days, picks, tape = sample()
    tape.raw["opening"][2] = price
    tape.raw["status"][3] = 2
    picks[days[3]] = [dict(day=days[3], code="600001", price=5.)]
    calls = []

    def trigger(signal, code, day):
        calls.append((signal, code, day))
        return True

    run = replay_desk(days, picks, tape, exit_signal=trigger)
    assert calls == [(days[0], "600001", days[1])]
    trade, = run["trades"]
    assert trade["trigger"] == days[1] and trade["exit"] == days[4]
    assert trade["at_open"] and trade["deferred"] and trade["reason"] == "提前退出"
    assert run["occupied"] == run["skipped"] == 1


@pytest.mark.parametrize("price", [450, 550])
def test_blocked_due_close_requires_next_sellable_open(price):
    days, picks, tape = sample()
    tape.raw["close"][6] = price
    tape.raw["prev"][7] = price
    tape.raw["opening"][7] = price
    trade, = replay_desk(days, picks, tape)["trades"]
    assert trade["reason"] == "到期" and trade["at_open"] and trade["deferred"]
    assert trade["exit"] == days[7]


def test_stop_and_strong_extension():
    days, picks, tape = sample()
    tape.raw["close"][1] = 480
    tape.raw["prev"][2] = 480
    trade, = replay_desk(days, picks, tape)["trades"]
    assert trade["reason"] == "止损" and trade["exit"] == days[2]
    days, picks, tape = sample()
    tape.raw["close"][5:] = 525
    tape.raw["prev"][6:] = 525
    trade, = replay_desk(days, picks, tape)["trades"]
    assert trade["extended"] and trade["held"] == 8 and trade["exit"] == days[9]


def test_missing_position_quote_raises():
    days, picks, tape = sample()
    tape.raw["status"][2] = 0
    with pytest.raises(MissingExitError):
        replay_desk(days, picks, tape)


def test_complete_months_and_reference_values():
    folder = Path(__file__).parent
    report = json.loads((folder / "desk_55.json").read_bytes())
    baseline = json.loads((folder / "loss_46.json").read_bytes())["segments"]
    assert set(report["segments"]) == {"2017", "2024", "2026"}
    for year, rows in report["segments"].items():
        assert rows["flow"]["standard"]["total"] == baseline[year]["total"]
        assert rows["flow"]["stress"]["total"] == baseline[year]["stress"]
        assert rows["flow"]["trimmed"]["total"] == baseline[year]["trimmed"]
        assert rows["desk"]["removed"] == 3
        for case in ("standard", "stress", "trimmed"):
            row = rows["desk"][case]
            assert row["months"] == {"2017": 84, "2024": 35, "2026": 11}[year]
            assert row["closed"] + row["skipped"] + row["remaining"] == (
                rows["signals"] - rows["pending"] - (3 if case == "trimmed" else 0)
            )
