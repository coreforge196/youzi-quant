"""用合成序列验证实验 33 的时间边界，不计入历史研究净收益。"""
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def winner(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import winner_exit
    return winner_exit


def fixture_case(winner):
    """买入在序号 6，第 4 日浮盈 5%，第 8 日浮盈 10%。"""
    days = [f"2024-01-{i + 1:02}" for i in range(21)]
    px = np.array([500] * 7 + [505, 510, 515, 525, 530, 535, 540, 550, 555, 560, 565, 570, 580, 590])[:, None]
    prev = np.vstack((px[:1], px[:-1]))
    data = dict(days=days, codes=["600001"], close=px, prev=prev, opening=prev.copy(),
                status=np.ones_like(px), amount=np.full_like(px, 10**8))
    picks = {days[5]: [dict(code="600001", day=days[5], price=5., risk=3)]}
    return days, picks, winner.Tape(data)


@pytest.mark.parametrize("stress", [True, False])
def test_reference_and_extension_are_causal(winner, stress):
    days, picks, tape = fixture_case(winner)
    base, _ = winner.simulate(days, picks, tape, stress, "base")
    assert base == winner.replay(picks, stress, days, tape, 5, account=winner.RULES)
    assert base["trades"][0]["exit"] == days[14]
    later, _ = winner.simulate(days, picks, tape, stress, "next")
    first = later["trades"][0]
    assert first["trigger"] == days[14] and first["exit"] == days[15] and first["at_open"]
    extended, decisions = winner.simulate(days, picks, tape, stress, "extend")
    long_trade = extended["trades"][0]
    assert long_trade["exit"] == days[18] and not long_trade["at_open"]
    assert len(decisions) == 1 and decisions[0]["strong"]
    short, original = winner.simulate(days[:15], picks, tape, stress, "extend")
    assert short["remaining"] == 1 and not short["trades"] and original == decisions
    tape.raw["opening"][15] = 521
    changed, events = winner.simulate(days, picks, tape, stress, "extend")
    assert events == decisions and changed["ledger"][:15] == short["ledger"]


def test_trailing_stop_checked_on_and_after_eighth_close(winner):
    days, picks, tape = fixture_case(winner)
    tape.raw["close"][14] = 518
    tape.raw["prev"][15] = 518
    run, actions = winner.simulate(days, picks, tape, False, "extend")
    first = run["trades"][0]
    assert not actions[0]["strong"]
    assert first["reason"] == "跟踪止盈" and first["trigger"] == days[14] and first["exit"] == days[15]
    days, picks, tape = fixture_case(winner)
    tape.raw["close"][15] = 530
    tape.raw["prev"][16] = 530
    run, actions = winner.simulate(days, picks, tape, False, "extend")
    first = run["trades"][0]
    assert actions[0]["strong"] and first["trigger"] == days[15] and first["exit"] == days[16]


def test_open_order_waits_through_suspension_and_limit_down(winner):
    days, picks, tape = fixture_case(winner)
    tape.raw["status"][15] = 2
    tape.raw["prev"][16] = 550
    tape.raw["opening"][16] = 495
    tape.raw["close"][16] = 530
    tape.raw["prev"][17] = 530
    tape.raw["opening"][17] = 535
    later, _ = winner.simulate(days, picks, tape, False, "next")
    assert later["trades"][0]["exit"] == days[17]
    extended, actions = winner.simulate(days, picks, tape, False, "extend")
    stats = winner.differences(tape, days, actions, extended["trades"])
    assert actions[0]["next_exit"] == days[17]
    assert stats["paired"] == 1 and stats["mean"] == pytest.approx(0.)


def test_no_extension_for_risk_or_suspension_and_original_fifth_close(winner):
    days, picks, tape = fixture_case(winner)
    tape.raw["status"][14] = 3
    run, actions = winner.simulate(days, picks, tape, False, "extend")
    assert not actions[0]["strong"] and run["trades"][0]["exit"] == days[15]
    tape.raw["status"][14] = 2
    run, actions = winner.simulate(days, picks, tape, False, "extend")
    assert not actions and run["trades"][0]["exit"] == days[15] and not run["trades"][0]["at_open"]
    tape.raw["close"][10] = 519
    tape.raw["prev"][11] = 519
    run, actions = winner.simulate(days, picks, tape, False, "extend")
    assert not actions and run["trades"][0]["exit"] == days[11]


def test_qualification_requires_delay_control_and_enough_closed_extensions(winner):
    original = dict(start="2024-01-01", win=55., closed=50, total=10., stress=5.,
                    accelerated=9, drawdown=-25., years={"2026": 1.})
    rows = dict(base=original, next=dict(original, total=20.), extend=dict(original, total=20., stress=10.))
    assert winner.failures(rows, {"completed": 9}) == ["延长样本不足", "净收益"]
    rows["extend"]["total"] = 21.
    assert winner.failures(rows, {"completed": 10}) == []
