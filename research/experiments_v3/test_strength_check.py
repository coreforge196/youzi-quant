"""用合成行情测试实验 60 独立复核能否识别时序和金额错误。"""
from fractions import Fraction

import numpy as np
import pytest

from anticipate import Tape
import strength_check as audit


def market():
    """样例的首个到期收盘封涨停，次日相同价格开盘，已低于新涨停价。"""
    days = np.busday_offset("2026-08-03", np.arange(9)).astype(str).tolist()
    raw = dict(days=days, codes=["000001"], status=np.ones((9, 1)), amount=np.full((9, 1), 1e8))
    close = np.full((9, 1), 500)
    close[6:] = 550
    prior = np.vstack((close[0], close[:-1]))
    raw.update(close=close, high=close.copy(), prev=prior, opening=prior.copy())
    picks = {days[0]: [dict(code="000001", day=days[0], price=5.)]}
    return days, picks, Tape(raw)


def test_rounding_and_delayed_exit_or_floating():
    assert audit.rounded(Fraction(5, 2)) == 3
    days, picks, tape = market()
    full = audit.check(days, picks, tape)
    partial = audit.check(days[:7], picks, tape)
    assert partial["remaining"] == 1 and partial["realized"] == 0
    assert partial["floating"] == full["realized"] and full["remaining"] == 0
    assert full["tags"]["blocked_up"] == [full["net"]]
    assert full["tags"]["open"] == [full["net"]]


@pytest.mark.parametrize("field", ["shares", "trigger", "exit", "deferred", "profit"])
def test_detects_incorrect_execution(monkeypatch, field):
    days, picks, tape = market()
    run = audit.replay_desk(days, picks, tape)
    run["trades"][0][field] = "故意损坏"
    monkeypatch.setattr(audit, "replay_desk", lambda *args: run)
    with pytest.raises(ValueError, match="独立成交"):
        audit.check(days, picks, tape)


def test_month_compounding_and_partial_month():
    days = ["2026-10-08", "2026-10-30", "2026-11-30", "2026-12-17"]
    result = audit.concentration(days, [10000, 12000, 10800, 12960])
    assert result["best"] == "2026-10"
    assert result["months"] == 2 and result["positive"] == 1
    assert result["partial_pct"] == 20 and result["other_factor"] == 8
