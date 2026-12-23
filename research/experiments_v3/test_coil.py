"""合成日线仅验证时间边界、排序和退出路径。"""

import numpy as np
import pytest
from coil_coverage import outcomes, summarize
from coil_study import flexible, same_buy
from coil_train import rank
from desk_replay import replay_desk
from test_start_exit import scenario


def test_coverage_never_treats_blocked_as_bought():
    _, _, tape = scenario(550, 550, 550)

    def flags():
        return [bool(v[0]) for v in outcomes(tape.raw, 0, np.array([0]))]

    assert flags() == [True, True, True]
    tape.raw["opening"][1] = 505
    assert flags() == [True, True, False]
    tape.raw["status"][3] = 2
    assert flags() == [False, False, False]
    assert not any(a[0] for a in outcomes(tape.raw, 10, np.array([0])))


def test_daily_pairing_without_volume_weighting():
    stats = summarize(
        np.array(
            [
                [[1, 1, 1, 1], [2, 2, 1, 0], [1, 1, 0, 0]],
                [[9, 9, 0, 0], [2, 2, 0, 0], [1, 1, 0, 0]],
                [[0, 0, 0, 0], [1, 1, 1, 1], [1, 1, 1, 1]],
            ]
        )
    )
    assert stats["days"] == 2 and stats["passed"]
    assert stats["daily"]["watch"] == [50, 50]
    assert stats["coverage"] == pytest.approx(100 / 3)


def test_rank_and_empty_positive():
    days = np.array(["2018-12-31", "2019-01-02", "2019-01-03"])
    x = np.zeros((5, 22))
    x[:, 4] = [9, 2, 3, 3, 1]
    result = rank(
        days,
        np.array([0, 1, 1, 1, 2]),
        np.array(["a", "b", "d", "c", "b"]),
        x,
        np.array([np.nan, 1.0, 1.0, 1.0, 0]),
    )
    assert result["model"] == result["amount"] == {days[1]: "c", days[2]: "b"}
    assert result["positive"] == {days[1]: "c"}


@pytest.mark.parametrize(
    "peak,close,reason",
    [
        (550, 525, "到期"),
        (549, 525, "跟踪止盈"),
        (550, 510, "跟踪止盈"),
        (550, 480, "止损"),
    ],
)
def test_strong_exit_and_cost(peak, close, reason):
    days, picks, tape = scenario(
        500, 500, peak, close, 550 if reason == "到期" else close
    )
    run = replay_desk(days, picks, tape, exit_rule=flexible(tape))
    (trade,) = run["trades"]
    assert trade["reason"] == reason
    assert same_buy(tape, days, picks, run)["changed"] == int(reason == "到期")
    if reason != "到期":
        assert trade["trigger"] == days[4] and trade["exit"] == days[5]


def test_no_future_confirmation_or_revocation():
    days, picks, tape = scenario(500, 500, 550, 525, 500, 550)
    (trade,) = replay_desk(days, picks, tape, exit_rule=flexible(tape))["trades"]
    assert trade["trigger"] == days[5] and trade["exit"] == days[6]
    tape.raw["status"][2] = 2
    (trade,) = replay_desk(days, picks, tape, exit_rule=flexible(tape))["trades"]
    assert trade["trigger"] == days[4]
