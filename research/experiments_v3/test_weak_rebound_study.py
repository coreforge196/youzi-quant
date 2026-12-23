"""弱市补位的门槛与选股时界。"""
import numpy as np
import pytest
from weak_rebound_study import CORE, INPUTS, additional, better, evaluate


def test_only_below_market_floor_and_only_positive_consensus():
    """同分看成交额与代码，负预测仅能进入观察对照。"""
    days = np.array(["2020-02-03", "2020-02-04", "2020-02-05"])
    raw = {"days": days, "codes": np.array(["600003", "600002", "600001"])}
    x = np.zeros((6, len(INPUTS)))
    x[:, CORE.index("breadth")] = [.29, .29, .29, .30, .20, .20]
    x[:, CORE.index("industry")] = [.65, .62, .60, .77, .60, .80]
    x[:, CORE.index("change")] = .01
    x[:, CORE.index("location")] = [.6, .7, .6, .8, .6, .50]
    x[:, CORE.index("up_amount_share")] = .61
    x[:, CORE.index("amount")] = [1, 2, 2, 4, 2, 6]
    sample = {
        "times": np.array([0, 0, 0, 1, 2, 2]),
        "stocks": np.array([0, 1, 2, 2, 1, 0]),
        "weak": np.array([.1, .1, .1, .2, -.2, -.1]),
        "matrix": x,
    }
    extra = additional(raw, sample)
    assert extra["base"] == {}
    assert extra["loose"] == {days[0]: "600003"}
    assert extra["support"] == {days[0]: "600001"}
    assert extra["observe"] == {days[0]: "600001", days[2]: "600002"}
    with pytest.raises(ValueError, match="禁止覆盖正式信号"):
        evaluate(None, [], extra["support"], extra["observe"], None)


def test_lower_exposure_or_worse_risk_fails():
    base = dict(total=10, stress=5, win=55, drawdown=-20, flat=40)
    trial = dict(base, total=12, stress=7, flat=38, extra_closed=10)
    assert better(base, trial)
    for failure in (dict(extra_closed=9), dict(flat=40), dict(win=54), dict(drawdown=-21), dict(stress=5)):
        assert not better(base, trial | failure)
