"""实验 32、34 的时点、目标权重及空仓对照测试。"""
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def efficiency(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import efficiency_study
    import efficiency_train
    return efficiency_train, efficiency_study


def test_targets_exclude_incomplete_group_and_weight_by_days(efficiency):
    train, _ = efficiency
    times = np.array([0, 0, 1, 2, 2, 5])
    known = np.array([2, 4, 2, 3, 5, 6])
    growth = np.array([-2., 8., 0., 3., 9., np.nan])
    args = times, known, growth, 5
    rows, y, w = train.targets(*args)
    np.testing.assert_equal(rows, [0, 1, 2])
    np.testing.assert_equal(y, [-1., 2., 0.])
    np.testing.assert_allclose(w, [.75, .75, 1.5])
    rows2, y2, w2 = train.duration_targets(*args)
    np.testing.assert_equal(rows2, rows)
    np.testing.assert_equal(y2, y)
    np.testing.assert_allclose(w2, [.75, 1.5, .75])
    assert np.average(y2, weights=w2) == pytest.approx(.75)
    assert np.average(y, weights=w) == pytest.approx(.25)


def test_turning_uses_previous_strong_group_and_ignores_future(efficiency):
    train, _ = efficiency
    raw = dict(codes=np.arange(10), amount=np.full((6, 10), 1e8), status=np.ones((6, 10)),
               close=np.full((6, 10), 100), prev=np.full((6, 10), 100))
    raw["close"][2] = 105
    raw["prev"][3] = 105
    raw["close"][3, :7] = 108
    market = np.ones((6, 5))
    market[3, 0] = .5
    old = train.turning_points(raw, market)
    assert old[3, 5] == pytest.approx(.7)
    assert old[3, 1] == pytest.approx(-.5)
    raw["close"][4:] = 80
    np.testing.assert_equal(train.turning_points(raw, market)[:4], old[:4])
    raw["status"][2, 0] = 2
    assert np.isnan(train.turning_points(raw, market)[3, 5])


def test_compression_separates_signal_day_from_prior_window(efficiency):
    train, _ = efficiency
    raw = {k: np.full((15, 1), v) for k, v in
           dict(close=100, prev=100, high=105, low=95, amount=100, status=1).items()}
    raw["amount"][10:13] = 50
    raw["amount"][13] = 150
    raw["high"][13] = 200
    raw["close"][13] = 110
    x = train.compression(raw, np.array([13]), np.array([0]))
    np.testing.assert_allclose(x[0], [.5, 1., 3., 110 / 105 - 1, 0., 0.])
    raw["status"][3] = 2
    with pytest.raises(ValueError, match="不连续"):
        train.compression(raw, np.array([13]), np.array([0]))


def test_nonpositive_never_replaced_and_matched_dates_identical(efficiency):
    _, study = efficiency
    flow = {"d1": [{"code": "600001"}], "d2": [{"code": "600002"}]}
    ranked = {key: {"d1": [{"score": 0.}], "d2": [{"score": .02}]} for key in study.NAMES}
    ranked.update(wide=flow, growth=flow)
    plans = study.schedule(ranked, flow)
    assert plans["turn"].keys() == plans["matched"].keys() == {"d2"}
    assert plans["all_turn"].keys() == flow.keys()
    assert plans["matched"]["d2"] == flow["d2"]
