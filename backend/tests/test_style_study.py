"""动态分类、整日成熟、择期门槛和账户比较的离线回归验证。"""
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def style(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import style_study
    import style_train
    return style_train, style_study


def test_classification_priority_boundaries_and_missing_peers(style):
    train, _ = style
    # 每行从同时满足多项的股票逐步撤去高优先级条件。
    values = np.zeros((10, len(train.PLAIN)), dtype=np.float32)
    col = {name: values[:, j] for j, name in enumerate(train.PLAIN)}
    col["r20"][:] = .01
    col["r20"][0] = -.05
    col["industry"][:] = 2 / 3
    col["amount_percentile"][:] = [.8, .8, np.nan, .79, .8, .8, .8, .8, .8, .8]
    col["peer_gap"][:] = [.01, .01, .01, .01, 0, 0, 0, 0, 0, 0]
    col["active_days"][:3] = 2
    col["caps"][3] = 1
    col["mean_range20"][:5] = .035
    col["dry"][:] = 1
    col["peak"][:] = -.05
    col["dry"][6] = 1.01
    col["peak"][7] = -.051
    col["r20"][8:] = [0., -.049]
    actual = [train.TYPES[i] for i in train.classify(values)]
    assert actual == ["跌后整理", "行业靠前", "交易活跃", "交易活跃", "高波动",
                      "缩量近高", "其他整理", "其他整理", "其他整理", "其他整理"]
    with pytest.raises(ValueError, match="字段"):
        train.classify(values[:, :-1])


def test_range_uses_twenty_sessions_including_signal_only(style):
    train, _ = style
    raw = {k: np.full((22, 1), v) for k, v in dict(status=1, high=103, low=100, prev=100).items()}
    raw["high"][20] = 113
    idx = np.array([20]), np.array([0])
    raw["status"][[0, 21]] = 2
    assert train.mean_range(raw, *idx)[0] == pytest.approx(.035)
    raw["high"][21] = 200
    assert train.mean_range(raw, *idx)[0] == pytest.approx(.035)
    raw["status"][1] = 2
    with pytest.raises(ValueError, match="不完整"):
        train.mean_range(raw, *idx)
    with pytest.raises(ValueError, match="窗口不足"):
        train.mean_range(raw, np.array([18]), idx[1])


def test_training_drops_entire_day_if_either_exit_reaches_quarter_start(style):
    train, _ = style
    days = np.array([*(f"2016-12-{day:02}" for day in range(19, 31)), "2017-01-03"])
    times = np.array([0, 0, 1, 2, 2, 3, 3, 12])
    labels = {
        3: dict(known=np.array([4, 4, 5, 6, 6, 7, 12, 13]),
                growth=np.array([0., 2., 3., 7., 8., 9., 10., np.nan])),
        5: dict(known=np.array([6, 6, 7, 8, 12, 9, 9, 13]),
                growth=np.array([1., 5., 4., 7., 8., 9., 10., np.nan])),
    }
    known = np.maximum(labels[3]["known"], labels[5]["known"])
    rows, y, w = train.paired_targets(times, known, labels[3]["growth"], 12)
    np.testing.assert_equal(rows, [0, 1, 2])
    np.testing.assert_equal(y, [0., 2., 3.])
    np.testing.assert_allclose(w, [.75, .75, 1.5])
    matrix = np.zeros((len(times), len(train.TYPED)), dtype=np.float32)
    scores, folds, models = train.train(days, times, matrix, labels)
    assert folds == [dict(start="2017-01-01", last=days[7], count=3, dates=2, test=1)]
    assert models.shape == (2, 2) and np.isnan(scores[:-1]).all()
    # 微型样本不足以分裂，预测等于按交易日等权的整体均值。
    np.testing.assert_allclose(scores[-1], [[2., 3.5], [2., 3.5]])


def test_horizon_penalty_is_strict_and_applies_to_rank(style):
    _, study = style
    scores = np.array([[[.2, 0.], [.21, 0.]], [[-.6, -1.], [0., .3]]])
    rank, holds = study.preference(scores)
    np.testing.assert_equal(holds, [[5, 3], [3, 5]])
    np.testing.assert_allclose(rank, [[0., .01], [-.8, .3]])
    with pytest.raises(ValueError, match="长短期"):
        study.preference(scores[:, 0])


def test_transitions_are_within_stock_and_can_change_independently(style):
    _, study = style
    result = study.transition(np.array([1, 2, 3, 4, 1, 2, 3]),
                              np.array([0, 1, 2, 3, 1, 2, 2]),
                              np.array([3, 3, 3, 3, 5, 3, 5]))
    assert result == dict(stocks=4, repeated=3, switch=2, both=1)


def test_independent_events_use_jointly_mature_dates_and_keep_missed_orders(style):
    _, study = style
    days = [str(i) for i in range(11)]
    codes = ["600001", "600002", "600003"]
    tape = {(d, c): (5., 5., 5., True, False, 1e8) for d in days for c in codes}
    tape["4", codes[1]] = (5., 5.2, 5., True, False, 1e8)
    tape["5", codes[1]] = (5.2, 5., 5.2, True, False, 1e8)
    for d in ("4", "6"):
        tape[d, codes[2]] = (5.05, 5., 5., True, False, 1e8)
    sizes = {"0": 2, "2": 1, "3": 2, "5": 2}
    picks = {}
    for name in study.RANKS:
        # 第 5 日仅原量价首名的长持未成熟，其余首名均无法买到。
        mapping = {"0": codes[int(name == "typed")], "2": codes[0], "3": codes[2],
                   "5": codes[0] if name == "flow" else codes[2]}
        picks[name] = {d: [dict(day=d, price=5., risk=3, code=code, style="交易活跃")]
                       for d, code in mapping.items()}
    choices = {name: dict.fromkeys(sizes, 3 if name in ("typed", "same3") else 5)
               for name in study.GROUPS}
    result = study.independent(days, tape, picks, choices, sizes)
    assert (result["eligible"], result["n"], result["changed"]) == (3, 2, 1)
    assert (result["wins"], result["losses"]) == (1, 0)
    assert result["groups"]["交易活跃"]["n"] == 2
    assert result["groups"]["其他整理"]["means"]["typed"] is None
    assert result["means"]["same5"] == result["means"]["plain"] < 0
    # 有效日含一笔未成交零收益，按两天取均值。
    expected = 7900 * (5.2 * .9987 - 5. * 1.0008) / 40000 * 100 / 2
    assert result["means"]["typed"] == result["means"]["same3"] == pytest.approx(expected)


def test_qualification_needs_all_controls_and_latest_year_only_in_recent_period(style):
    _, study = style
    rows = {name: dict(closed=40, total=10., stress=5., drawdown=-30., win=50.,
                       accelerated=8, trimmed=1., years={"2026": 1.}) for name in study.GROUPS}
    rows["typed"].update(total=11., stress=6.)
    means = dict(typed=1., plain=.8, same5=.9)
    assert study.failures(rows, means, recent=True) == []
    rows["typed"]["years"]["2026"] = 0.
    assert study.failures(rows, means, recent=False) == []
    rows["same3"]["stress"] = 6.
    rows["long"]["total"] = 11.
    rows["typed"].update(trimmed=0., accelerated=7)
    means["same5"] = means["typed"]
    assert set(study.failures(rows, means, recent=True)) == {
        "标准净收益", "高费净收益", "加速盈利占比", "剔除三笔", "独立收益对同股原规则", "2026 年",
    }
