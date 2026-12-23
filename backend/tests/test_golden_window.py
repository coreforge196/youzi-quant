"""均线、量能、市值与交叉日期的边界。"""

import numpy as np
import pytest
from youzi_quant.services import golden_window as golden
from youzi_quant.services import outlook


def test_ma_cross_and_histogram_states():
    p = np.full((21, 7), 500)
    p[-1] = 510
    hist = np.array(
        [
            [-4, -4, -4, -4, 1, 1, 1],
            [-3, -3, -3, 1, 2, 2, 2],
            [-2, -2, 1, 2, 3, 3, 3],
            [-1, 1, 2, 3, 4, 2, -1],
        ]
    )
    f = golden.timing(p, hist)
    assert f["fresh"].all()
    assert np.flatnonzero(f["near"]).tolist() == [0]
    assert np.flatnonzero(f["cross"]).tolist() == [1]
    assert np.flatnonzero(f["early"]).tolist() == [1, 2, 3]
    assert np.flatnonzero(f["dead"]).tolist() == [6]
    assert "红柱缩短" in golden.describe(f, hist, 5, np.arange(4))
    assert "死叉" in golden.describe(f, hist, 6, np.arange(4))
    p[-1] = 500
    assert not golden.timing(p, hist)["above"].any()


def test_prior_cross_only_in_breakout_with_volume(monkeypatch, tmp_path):
    """相同均线上穿下，早期放量入宽榜，旧金叉缩量与死叉都不进入。"""
    codes = np.array(["600001", "600002", "600003", "600004"])
    p = np.full((21, 4), 500)
    p[-1] = 510
    vol = np.full_like(p, 10000000)
    vol[-1, [0, 2]] = 15000000
    bars = {
        "close": p,
        "prev": np.full_like(p, 500),
        "volume": vol,
        "amount": vol * 5.1,
    }
    hist = np.array([[1, 1, 1, -2], [2, 2, 2, -1], [3, 3, 3, -1], [2, 2, -1, 1]])
    state = {"length": np.full(4, 90)}
    day = "2026-12-21"
    source = {c: (510, vol[-1, j], 2.0) for j, c in enumerate(codes)}
    monkeypatch.setattr(golden.turnover, "readings", lambda *_: source)
    monkeypatch.setattr(
        golden.flow_score, "load_package", lambda *_: ({"anchor": day}, {})
    )
    monkeypatch.setattr(
        golden.flow_score,
        "read",
        lambda *_: (
            {"day": np.array(["2026-12-16", "2026-12-17", "2026-12-18", day])},
            {c: "测试" for c in codes},
        ),
    )

    def extend(*args, trace):
        trace.extend(hist)
        return bars, state, codes, None

    monkeypatch.setattr(golden, "extend", extend)
    watch, notes = golden.screen(tmp_path, day, set(codes), set(codes))
    assert [(r["code"], r["earlier"]) for r in watch] == [
        ("600001", True),
        ("600004", False),
    ]
    assert "死叉" in notes["600003"]


def test_market_value_units_and_boundaries():
    pct = np.array([1.0, 2.0, 0.0, np.nan, 0.5])
    cap = golden.float_value(
        np.full(5, 10.0), np.array([2e6, 30e6, 3e6, 1e6, 2e6]), pct
    )
    np.testing.assert_allclose(cap, [20, 150, np.nan, np.nan, 40])
    assert golden.medium(cap, pct).tolist() == [True, True, False, False, False]


@pytest.mark.parametrize(
    "columns,expected",
    [
        ([-1, 1, 2, 1, 0.5], "2 金叉 · 红柱连续缩短 2 天"),
        ([-3, -2, 1], "3 金叉 · 首根红柱"),
        ([1, 2, -1], "3 死叉 · 首根绿柱"),
        ([None, 2, 1], "红柱连续缩短 1 天"),
    ],
)
def test_indicator_display_uses_only_preceding_days(columns, expected, monkeypatch):
    rows = [
        (str(i + 1), v, 5, 1, 0, 100, "测试", 0, 6, 4) for i, v in enumerate(columns)
    ]
    monkeypatch.setattr(outlook, "readings", lambda bars: {"macd": bars[-1][2]})
    assert outlook.macd_phase(rows) == expected
