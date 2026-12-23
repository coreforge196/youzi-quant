"""合成行情只验证情绪归类、退出优先级和持仓日序。"""

import numpy as np
import pytest
from anticipate import Tape
from cycle_phase import MOOD, STAGE, environment, regime, stages
from cycle_phase_study import review
from desk_replay import replay_desk


def history(*closes: int) -> tuple[list[str], dict, Tape]:
    """信号日前有 24 根预热日线，输入从买入日收盘开始，价格单位为分。"""
    calendar = np.busday_offset("2026-01-05", np.arange(40)).astype(str)
    close = np.full((40, 1), 500)
    close[25 : 25 + len(closes), 0] = closes
    prev = np.vstack([close[:1], close[:-1]])
    tape = Tape(
        {
            "days": calendar,
            "codes": ["600001"],
            "close": close,
            "prev": prev,
            "opening": prev.copy(),
            "high": np.maximum(prev, close),
            "low": np.minimum(prev, close),
            "status": np.ones_like(close),
            "amount": np.full_like(close, 100_000_000),
        }
    )
    days = calendar[24:].tolist()
    return days, {days[0]: [{"day": days[0], "code": "600001", "price": 5.0}]}, tape


def test_only_comparable_prior_caps_count():
    assert [regime(up, ret) for up in (True, False) for ret in (0, 0.01)] == [
        1,
        2,
        4,
        3,
    ]
    _, _, tape = history(550, 560)
    raw = {
        k: v.repeat(6, axis=1)
        for k, v in tape.raw.items()
        if k not in ("days", "codes")
    }
    raw["high"][26, 0] = 605
    phase, values = environment(raw)
    assert phase[25:27].tolist() == [0, 3]
    assert values[26, MOOD.index("unsealed")] == 1
    raw["status"][26, :2] = 2
    changed, matrix = environment(raw)
    assert changed[26] == 0
    np.testing.assert_equal(values[:26], matrix[:26])


def test_stage_retains_past_only():
    _, _, tape = history(520, 515, 510)
    tape.raw["amount"][25:27, 0] = [200_000_000, 90_000_000]
    row = stages(tape.raw, np.array([25, 26, 27]), np.zeros(3, dtype=int))
    assert row[0, STAGE.index("expansion")] == row[1, STAGE.index("rest")] == 1
    assert row[1, STAGE.index("age10")] == 1
    tape.raw["prev"][25, 0] = 499
    assert np.isnan(stages(tape.raw, np.array([26]), np.array([0]))).all()
    with pytest.raises(ValueError):
        stages(tape.raw, np.array([9]), np.array([0]))


def test_grace_forbids_extra_extension():
    days, plan, tape = history(500, 500, 500, 550, 528, 528)
    rule = review(tape, np.full(40, 2), "delay")
    (prior,) = replay_desk(days, plan, tape)["trades"]
    (late,) = replay_desk(days, plan, tape, exit_rule=rule)["trades"]
    assert prior["exit"] == late["exit"] == days[6]
    assert prior["at_open"] and not late["at_open"] and not late["extended"]
    tape.raw["status"][21, 0] = 2
    assert replay_desk(days, plan, tape, exit_rule=rule)["trades"] == [prior]


@pytest.mark.parametrize(
    ("closes", "phase", "trigger", "reason"),
    [
        ((550, 528, 528), 1, 3, "跟踪止盈"),
        ((550, 480), 2, 2, "止损"),
        ((525, 520), 4, 2, "退潮保护"),
    ],
)
def test_single_grace_and_hard_stop(closes, phase, trigger, reason):
    days, plan, tape = history(*closes)
    rule = review(tape, np.full(40, phase), "both")
    (trade,) = replay_desk(days, plan, tape, exit_rule=rule)["trades"]
    assert trade["trigger"] == days[trigger] and reason in trade["reason"]
    assert trade["at_open"] and trade["exit"] == days[trigger + 1]
