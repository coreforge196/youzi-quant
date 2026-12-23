"""实验 30 的持仓、退出日顺序与事件边界验证。"""
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def slot(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import slot_study
    return slot_study


def fixture_tape(slot, size):
    """构造横盘单元测试样本，只检验仓位与日期。"""
    days = [f"2024-01-{n + 1:02d}" for n in range(size)]
    data = dict(days=days, codes=["600001"], status=np.ones((size, 1), dtype=int),
                amount=np.full((size, 1), 1e8))
    for field in ("close", "opening", "prev"):
        data[field] = np.full((size, 1), 500)
    orders = {d: [dict(day=d, code="600001", price=5., risk=3)] for d in days[5:]}
    return days, orders, slot.Tape(data)


def test_exit_day_still_occupied_and_unfinished_holding(slot):
    days, orders, tape = fixture_tape(slot, 15)
    original = slot.replay(orders, False, days, tape, 5, account=slot.RULES)
    faster = slot.replay(orders, False, days, tape, 3, account=slot.FAST)
    bought, blocked = slot.positions(days, orders, original, tape, False)
    assert bought == {days[5], days[11]} and original["remaining"] == 1
    assert blocked == days[6:11] + days[12:14]
    assert original["trades"][0]["exit"] == days[11]
    quick, _ = slot.positions(days, orders, faster, tape, True)
    assert quick == {days[5], days[9], days[13]}
    assert faster["trades"][0]["exit"] == days[9]
    assert days[-1] not in blocked


def test_independent_event_missing_fill_and_unresolved_are_separate(slot):
    days, orders, tape = fixture_tape(slot, 18)
    tape.raw["opening"][8] = 505
    result, events = slot.individual(days, orders, tape, [days[6], days[7], days[-2]], {days[6]})
    assert [row["status"] for row in events] == ["已平仓", "未成交", "未平仓"]
    assert result["missed"] == result["open"] == result["closed"] == result["lost"] == 1
    # 开仓限价 5.05 元，预留买费，最多 79 手。按开盘价 5 元计双边费用。
    expected = -7900 * 5 * (0.0008 + 0.0013) * 100 / 40000
    assert result["mean"] == result["median"] == pytest.approx(expected)
    assert result["fast_fill"] == 1 and result["accelerated"] == 0


def test_dynamic_exit_exits_following_open_before_deadline(slot):
    days, orders, tape = fixture_tape(slot, 16)
    tape.raw["close"][6] = 480
    tape.raw["prev"][7] = 480
    for hold, rules in ((3, slot.FAST), (5, slot.RULES)):
        run = slot.replay(orders, False, days, tape, hold, account=rules)
        first = run["trades"][0]
        assert first["entry"] == first["trigger"] == days[6]
        assert first["exit"] == days[7] and first["at_open"]


def test_both_cost_levels_and_acceleration_fraction_required(slot):
    base = dict(start="2024-01-02", closed=40, total=5., stress=1., drawdown=-25.,
                accelerated=8, years={"2026": 1.})
    good = dict(base, closed=50, total=6., stress=2., accelerated=10)
    assert not slot.failures(base, good)
    poor = dict(good, stress=1., accelerated=9, years={"2026": 0})
    assert len(slot.failures(base, poor)) == 3
