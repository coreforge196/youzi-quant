"""实验 42 的门槛、季度防越界和信号隔离测试。全部使用合成数值单元测试。"""
import numpy as np
import pytest

from weak_sector import COLUMNS, QUARTERS, checks, exception, failures, orders


@pytest.mark.parametrize("market,industry,passed", [
    (.30, .65, True), (.2999, .90, False), (.45, .65, True), (.46, .65, False),
    (.50, .70, True), (.50, .6999, False), (.5001, .80, False), (.40, np.nan, False),
])
def test_exception_boundaries(market, industry, passed):
    result = exception(np.float32(market), np.array([industry], dtype=np.float32))
    assert bool(result[0]) is passed


def test_walk_forward_rejects_unsettled_or_missing_fold():
    folds = [dict(start=start, last="2016-12-30") for start in QUARTERS]
    checks(folds)
    with pytest.raises(ValueError):
        checks(folds[1:])
    folds[2]["last"] = folds[2]["start"]
    with pytest.raises(ValueError):
        checks(folds)


def test_exception_does_not_change_strong_day_or_promote_zero_growth():
    dates = np.array(["2026-02-11"] * 3 + ["2026-02-12"])
    codes = np.array(["600001", "600002", "600003", "600004"])
    matrix = np.zeros((len(dates), len(COLUMNS)), dtype=np.float32)
    matrix[:, COLUMNS.index("breadth")] = [.4, .4, .4, .6]
    matrix[:, COLUMNS.index("industry")] = [.63, .70, .90, .60]
    matrix[:, COLUMNS.index("price")] = 5.
    scores = np.array([[0., .1, .2, .8], [0., .2, .2, .4], [0., 0., .2, .9], [0., .1, .2, .4]])
    plans, sizes = orders(dates, codes, matrix, scores)
    assert sizes == dict(flow=1, sector=2, open=3, only=1)
    assert plans["sector"] == plans["flow"] | plans["only"]
    assert plans["open"][dates[0]][0]["code"] == "600001"
    assert plans["only"][dates[0]][0]["code"] == "600002"
    assert plans["flow"][dates[-1]] == plans["open"][dates[-1]]


def test_improved_return_does_not_cancel_risk_and_sample_failures():
    base = dict(total=8., stress=3., drawdown=-15., win=50.)
    main = dict(total=10., stress=5., drawdown=-16., win=51., trimmed=1., added_closed=9, closed=70)
    assert failures(base, main) == ["最大回撤", "例外平仓数"]
