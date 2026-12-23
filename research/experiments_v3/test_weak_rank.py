"""实验 43。用合成特征检查跨季时界，绝不写入研究或账户数据。"""
import numpy as np
import pytest

from leader_train import FEATURES, relative_targets, train
from weak_rank import combine


def test_unsettled_whole_day_and_singletons_excluded():
    times = np.array([0, 0, 1, 1, 2, 3, 3])
    known = np.array([1, 2, 2, 3, 3, 4, 4])
    profits = np.array([2., -1., 2., 3., 9., 5., -7.])
    rows, y, weights = relative_targets(times, known, profits, 3)
    np.testing.assert_array_equal(rows, [0, 1])
    np.testing.assert_allclose(y, [1.5, -1.5])
    np.testing.assert_allclose(weights, [1., 1.])


def test_singleton_groups_have_no_relative_target():
    times = np.arange(4)
    with pytest.raises(ValueError, match="同日训练样本"):
        relative_targets(times, times + 1, np.array([1., 1., 2., 3.]), 3)


def test_changing_future_growth_leaves_quarter_predictions_unchanged():
    days = np.array([f"2016-12-{i:02d}" for i in range(1, 23)] + ["2017-01-03", "2017-01-04"])
    times = np.repeat(np.arange(len(days)), 16)
    x = np.random.default_rng(42).normal(size=(len(times), len(FEATURES))).astype(np.float32)
    known = times + 1
    target = dict(known=known, growth=x[:, 0].copy())
    scores, folds, models = train(days, times, x, target, names=("flow",))
    assert len(folds) == len(models) == 1 and folds[0]["last"] < folds[0]["start"]
    assert folds[0]["count"] == 21 * 16 and folds[0]["test"] == 32
    assert np.isfinite(scores[-32:]).all() and np.isnan(scores[:-32]).all()
    target["growth"][known >= 22] += 100.
    changed, _, _ = train(days, times, x, target, names=("flow",))
    np.testing.assert_array_equal(changed, scores)


def test_only_exception_winner_can_change():
    base = {"A": [dict(code="a", size=1)]}
    old = {"B": [dict(code="b", size=2)]}
    new = {"B": [dict(code="c", size=2)]}
    assert combine(base, old, new) == base | new
    with pytest.raises(ValueError, match="例外日"):
        combine(base, old, {})
    with pytest.raises(ValueError, match="例外日"):
        combine(base, base, base)
    with pytest.raises(ValueError, match="数量"):
        combine(base, old, {"B": [dict(code="c", size=1)]})
