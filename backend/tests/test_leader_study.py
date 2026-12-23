"""实验 29。只用合成数组测时界与排序，不计入历史成绩。"""
from pathlib import Path

import duckdb
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def leader(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import leader_features
    import leader_study
    import leader_train
    return leader_features, leader_train, leader_study


def test_whole_group_must_have_mature_results_and_equal_day_weight(leader):
    _, train, _ = leader
    times = np.array([0, 0, 1, 1, 1, 2, 3, 3, 5])
    growth = np.array([0., 4., 1., 0., 5., 9., 3., np.nan, np.nan])
    known = np.array([1, 3, 3, 2, 4, 3, 4, 5, 6])
    rows, y, w = train.relative_targets(times, known, growth, 5)
    np.testing.assert_equal(rows, [0, 1, 2, 3, 4])
    np.testing.assert_allclose(y, [-2., 2., -1., -2., 3.])
    assert w.mean() == pytest.approx(1.) and w[:2].sum() == pytest.approx(w[2:].sum())
    known[3] = 1
    with pytest.raises(ValueError, match="时界"):
        train.relative_targets(times, known, growth, 5)


def test_snapshot_is_strictly_earlier_and_missing_labels_are_not_reused(leader, tmp_path: Path):
    features, _, _ = leader
    path = tmp_path / "industry.duckdb"
    with duckdb.connect(str(path)) as db:
        db.execute("""CREATE TABLE security_master AS SELECT * FROM (VALUES
            (1,'600001', DATE '2012-01-01',NULL),
            (2,'600002', DATE '2012-01-01',DATE '2017-01-01'))
            t(security_id,symbol,list_date,delist_date)""")
        db.execute("""CREATE TABLE industry AS SELECT * FROM (VALUES
            (1,'甲', DATE '2016-12-30'),(2,'甲',DATE '2016-12-30'),
            (1,'',DATE '2017-01-03'),(2,'乙',DATE '2017-01-03'),
            (1,'乙',DATE '2017-01-04')) t(security_id,industry,snap_date)""")
    dates, table = features.load_snapshots(path, np.array(["600001", "600002"]), "2017-01-04")
    np.testing.assert_array_equal(dates, ["2016-12-30", "2017-01-03"])
    assert (table[0] > 0).all() and (table[1] == 0).all()
    raw = dict(days=np.array(["2017-01-03", "2017-01-04"]), status=np.ones((2, 2)),
               close=np.full((2, 2), 101), prev=np.full((2, 2), 100), amount=np.ones((2, 2)))
    x, info = features.peers(raw, np.array([0]), np.array([0]), np.array([1.]), dates, table)
    assert info["small"] == 1 and np.isnan(x).all()
    with pytest.raises(ValueError, match="候选缺少行业"):
        features.peers(raw, np.array([1]), np.array([0]), np.array([1.]), dates, table)


def test_industry_excludes_self_and_ineligible_peers(leader):
    features, _, _ = leader
    raw = dict(days=np.array(["2017-01-03"]), status=np.array([[1, 1, 1, 1, 1, 1, 3]]),
               close=np.array([[120, 110, 103, 100, 100, 100, 250]]),
               prev=np.full((1, 7), 100), amount=np.array([[5, 1, 2, 3, 4, 5, 100]]))
    x, info = features.peers(raw, np.array([0]), np.array([0]), np.array([0.5]),
                             np.array(["2016-12-30"]), np.ones((1, 7), dtype=int))
    np.testing.assert_allclose(x[0, :6], [.026, .4, .2, .25, .9, .174], rtol=1e-6)
    assert info["matches"] == 1 and np.isnan(x[0, 6:]).all()


def test_pressure_is_causal_and_rejects_gaps(leader):
    features, _, _ = leader
    raw = {key: np.full((21, 1), value) for key, value in
           dict(close=101, prev=101, opening=101, high=102, low=98, amount=100, status=1).items()}
    idx = np.array([19]), np.array([0])
    x = features.pressure(raw, *idx)
    np.testing.assert_allclose(x[0], [.75, 0, 1, 1, .75, 0])
    raw["close"][20, 0] = 90
    np.testing.assert_array_equal(x, features.pressure(raw, *idx))
    raw["prev"][12, 0] = 95
    with pytest.raises(ValueError, match="断点"):
        features.pressure(raw, *idx)


def test_rank_preserves_pool_dates_and_blocks_ineligible_winner(leader):
    _, _, study = leader
    day = "2024-01-02"
    raw = dict(days=np.array([day]), t=np.zeros(3, int), codes=np.array(["600001", "600002", "600003"]),
               c=np.arange(3), close=np.array([[500, 501, 502]]))
    original = np.array([[.7, 1.], [.5, 2.], [.9, 0.]])
    prior = {"wide": {day: [{"code": "600001"}]}, "growth": {day: [{"code": "600002"}]}}
    values = np.array([[1., 2., 1.], [2., 1., 1.], [3., 3., 3.]])
    args = raw, np.arange(3), np.ones(3), original, np.zeros(3), values, prior
    plans, _, sizes = study.decisions(*args)
    assert sizes == {day: 2}
    assert plans["core"][day][0]["code"] == "600002"
    assert plans["lead"][day][0]["code"] == plans["flow"][day][0]["code"] == "600001"
    prior["wide"][day][0]["code"] = "600002"
    with pytest.raises(ValueError, match="首名未复现"):
        study.decisions(*args)


def test_short_labels_keep_unfilled_and_wait_for_actual_exit(leader):
    import short_flow
    days = np.array([f"2024-01-{i:02}" for i in range(1, 14)])
    raw = dict(days=days, status=np.ones((13, 3), dtype=int), codes=np.array(["600001", "600002", "600003"]),
               t=np.array([5, 5, 5, 12]), c=np.array([0, 1, 2, 0]), amount=np.full((13, 3), 1e8))
    for k in ("close", "opening", "prev"):
        raw[k] = np.full((13, 3), 500)
    raw["status"][9, 1] = 2
    raw["opening"][6, 2] = 505
    short = short_flow.labels(raw, np.arange(4), hold=3, account=short_flow.FAST)
    standard = short_flow.labels(raw, np.arange(4))
    np.testing.assert_equal(short["known"], [9, 10, 6, 13])
    np.testing.assert_equal(standard["known"], [11, 11, 6, 13])
    np.testing.assert_equal(short["stage"], [1, 1, 0, -1])
    assert short["growth"][0] < 0 and short["growth"][2] == 0 and np.isnan(short["growth"][3])


def test_short_account_must_beat_both_controls(leader):
    import short_flow
    row = dict(start="2024-01-02", win=50., closed=40, total=20., stress=5., drawdown=-25.,
               accelerated=10, omit=2., years={"2026": 1.})
    results = [dict(row, key="flow5"), dict(row, key="flow3", total=23.),
               dict(row, key="short3", total=25., stress=8.), dict(row, key="short5", total=30.)]
    assert short_flow.compare(results) == []
    results[1]["stress"] = 8.
    results[2]["omit"] = -1.
    assert short_flow.compare(results) == ["压力收益", "剔除三笔"]
