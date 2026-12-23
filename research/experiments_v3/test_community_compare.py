"""实验 44 的合成输入测试，覆盖窗口、形态重排与同日候选隔离。"""
import numpy as np
import pytest

import community_compare as study


def matrix(size: int) -> np.ndarray:
    values = np.zeros((size, len(study.COLUMNS)), dtype=np.float32)
    values[:, study.COLUMNS.index("multiple")] = .8
    values[:, study.COLUMNS.index("dry")] = .9
    values[:, study.COLUMNS.index("price")] = 5.
    return values


def test_signal_window_ends_on_same_day_and_never_uses_later_price(monkeypatch):
    close = np.arange(500, 536).reshape(18, 2)
    raw = dict(close=close, prev=close-2, high=close+3, low=close-3, status=np.ones_like(close))
    inputs = []
    shared = study.evaluate_patterns

    def collect(high, low, price, multiple, dry):
        inputs.append(price)
        return shared(high, low, price, multiple, dry)

    monkeypatch.setattr(study, "evaluate_patterns", collect)
    t, c = np.array([15, 14]), np.array([0, 1])
    before = study.signals(raw, t, c, matrix(2))
    np.testing.assert_array_equal(inputs[0], np.vstack((close[1:16, 0], close[:15, 1])))
    close[16:, 0] = 1
    close[15:, 1] = 1
    after = study.signals(raw, t, c, matrix(2))
    for key in study.PATTERNS:
        np.testing.assert_equal(before[key], after[key])
    raw["status"][3, 0] = 2
    with pytest.raises(ValueError, match="停牌"):
        study.signals(raw, t, c, matrix(2))
    with pytest.raises(ValueError, match="窗口缺失"):
        study.signals(raw, np.array([13]), np.array([0]), matrix(1))


def test_each_variant_uses_own_flags_and_original_tie_breaks():
    codes = np.array(["600002", "600001", "600003", "600004"])
    dates = np.array(["2026-12-11"]*3 + ["2026-12-14"])
    scores = np.array([[.2, .2, .1, .4], [.2, .3, .1, .4], [.1, .1, .1, .8], [.2, .3, .1, .6]])
    flags = dict(nr7=np.array([True, True, False, False]),
                 contraction=np.array([True, False, False, False]),
                 pullback=np.array([False, False, False, True]))
    plans, hits = study.rerank(dates, codes, matrix(4), scores, flags)
    assert [plans[k][dates[0]][0]["code"] for k in study.GROUPS] == ["600003", "600001", "600002", "600003"]
    assert hits["nr7"] == {dates[0]: 2, dates[-1]: 0}
    for picks in plans.values():
        assert list(picks) == [dates[0], dates[-1]]
        assert picks[dates[0]][0]["size"] == 3
        assert picks[dates[-1]] == plans["flow"][dates[-1]]


def test_duplicate_and_nonpositive_candidates_stop_replay():
    dates = np.array(["2026-12-11"] * 2)
    codes = np.array(["600002", "600002"])
    flags = {key: np.ones(2, dtype=bool) for key in study.PATTERNS}
    scores = np.ones((2, 4))
    with pytest.raises(ValueError, match="重复"):
        study.rerank(dates, codes, matrix(2), scores, flags)
    scores[0, 1] = 0
    with pytest.raises(ValueError, match="正净增长"):
        study.rerank(dates, codes, matrix(2), scores, flags)
