"""三种短线形态的边界样本，仅在测试中使用。"""
import numpy as np
import pytest

from youzi_quant.services.community_patterns import evaluate_patterns, readings


def windows() -> tuple[np.ndarray, ...]:
    """提供分段收窄、最后一天触及并收回十日线的连续整分窗口。"""
    close = np.array([[961, 975, 980, 985, 990, 991, 991, 992, 994, 995, 997, 998, 999, 1000, 1000]])
    high = np.array([[1010] * 5 + [1005] * 5 + [1002] * 4 + [1001]])
    low = np.array([[940] * 5 + [970] * 5 + [990] * 4 + [995]])
    return high, low, close, np.array([.82]), np.array([.78])


def test_all_three_flags_can_coexist_with_independent_measurements():
    args = windows()
    data = readings(*args)
    assert all(matches[0] for matches in data.flags.values())
    assert data.width[0] == 6 and data.previous_min[0] == 12
    assert data.ranges[0] == pytest.approx([70 / 1010, 35 / 1005, 12 / 1002])
    assert data.ma10[0] == pytest.approx(args[2][0, -10:].mean())
    assert data.prior_ma10[0] == pytest.approx(args[2][0, -11:-1].mean())


def test_nr7_requires_a_nonzero_strict_minimum():
    args = windows()
    high, low, close = args[:3]
    low[0, -1] = 989
    assert not evaluate_patterns(*args)["nr7"][0]
    high[0, -1] = low[0, -1] = close[0, -1]
    assert not evaluate_patterns(*args)["nr7"][0]


def test_contraction_needs_two_volume_checks_and_strict_price_contractions():
    args = windows()
    high, low, _, multiple, dry = args
    dry[0] = 1.
    assert not evaluate_patterns(*args)["contraction"][0]
    dry[0], multiple[0] = .75, 1.
    flags = evaluate_patterns(*args)
    assert not flags["contraction"][0] and not flags["pullback"][0]
    multiple[0] = .8
    high[:, :5], low[:, :5] = 1100, 990
    high[:, 5:10], low[:, 5:10] = 1000, 900
    args[2][:, :5] = 995
    assert not evaluate_patterns(*args)["contraction"][0]


def test_pullback_requires_a_touch_and_recovery_above_rising_support():
    args = windows()
    _, low, close = args[:3]
    low[0, -1] = 1000
    assert not evaluate_patterns(*args)["pullback"][0]
    low[0, -1], close[0, -1] = 990, 993
    assert not evaluate_patterns(*args)["pullback"][0]
    close[0, -1], low[0, -1] = 990, 990
    assert not evaluate_patterns(*args)["pullback"][0]


def test_input_errors_and_empty_pool():
    args = windows()
    assert all(len(x) == 0 for x in evaluate_patterns(*(a[:0] for a in args)).values())
    with pytest.raises(ValueError, match="15 根"):
        evaluate_patterns(args[0][:, 1:], *args[1:])
    with pytest.raises(ValueError, match="行数"):
        evaluate_patterns(*args[:-1], np.array([]))
    args[-1][0] = np.nan
    with pytest.raises(ValueError, match="无效价量"):
        evaluate_patterns(*args)
