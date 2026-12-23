"""实验 45 仅以合成价格和模拟贡献验证定义，不运行真实账户或修改现有行情。"""
import numpy as np
import pytest

import community_rank as study
from youzi_quant.services.community_factors import FACTORS, community_factors
from youzi_quant.services.community_patterns import evaluate_patterns


def test_measurements_match_shared_flags_with_explicit_continuous_ratios():
    high = np.array([[560]*5 + [540]*5 + [520]*4 + [510]])
    low = np.array([[440]*5 + [460]*5 + [480]*4 + [490]])
    close = np.array([[500]*13 + [505, 509]])
    args = high, low, close, np.array([.85]), np.array([.90])
    flags = evaluate_patterns(*args)
    factors = community_factors(*args)
    assert len(study.FIELDS) == len(set(study.FIELDS)) == 42
    assert factors.shape == (1, 8)
    np.testing.assert_array_equal(factors[0, :3], [flags[key][0] for key in FACTORS[:3]])
    np.testing.assert_array_equal(factors[0, :3], [1., 1., 1.])
    np.testing.assert_allclose(factors[0, 3:], [
        20/40, (40/520)/(120/560), (40/520)/(80/540), 490/501.4-1, 501.4/500.5-1,
    ], atol=1e-7)


def test_flat_denominators_are_missing_and_flat_current_width_is_zero():
    close = np.full((2, 15), 500)
    high = close.copy()
    high[1, :-1] = 520
    factors = community_factors(high, close, close, np.ones(2), np.ones(2))
    assert np.isnan(factors[0, 3:6]).all()
    assert not np.isinf(factors).any()
    assert factors[1, 3] == 0 and factors[1, 0] == 0


def test_feature_cutoff_excludes_future_and_rejects_broken_window():
    close = np.arange(500, 516).reshape(-1, 1)
    raw = dict(close=close, high=close+1, low=close-1, prev=close-1, status=np.ones_like(close))
    args = raw, np.array([14]), np.array([0]), np.ones((1, len(study.BASE)))
    values = study.extra(*args)
    raw["close"][-1] = 900
    np.testing.assert_array_equal(study.extra(*args), values)
    raw["prev"][5] = 1
    with pytest.raises(ValueError, match="不连续"):
        study.extra(*args)


def test_quarter_contributions_ignore_intercept_and_require_score_recovery(monkeypatch):
    class Contributions:
        def __init__(self, model_str):
            self.score = float(model_str)

        def feature_name(self):
            return study.FIELDS

        def predict(self, x, **params):
            assert params["pred_contrib"]
            assert x.shape[0] == 1
            values = np.zeros((1, len(study.FIELDS)+1))
            values[0, 0] = -self.score
            values[0, -2] = 1.
            values[0, -1] = 5.
            return values

    monkeypatch.setattr(study.lgb, "Booster", Contributions)
    dates = np.array(["2017-01-03", "2026-12-17"])
    x = np.ones((2, len(study.FIELDS)))
    models = [str(i+1) for i in range(40)]
    scores = np.array([5., -34.])
    report = study.explain(dates, x, scores, models)
    assert report["2017"]["share"] == .5 and report["2024"]["share"] == pytest.approx(1/41)
    assert report["2024"]["added"]["ma10_slope"] == 1.
    with pytest.raises(AssertionError):
        study.explain(dates, x, scores+1, models)
