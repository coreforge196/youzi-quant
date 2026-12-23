"""验证个股方法对照的截面隔离和信号时序。"""
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def methods(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import stock_methods
    return stock_methods


def sample() -> dict:
    """两只股票的测试日线，最后一行在信号之后。"""
    prices = np.column_stack((np.arange(500, 525), np.arange(400, 450, 2)))
    x = np.zeros((2, 22))
    x[:, 4] = [2, 1]
    x[:, 19] = 0.6
    x[:, 21] = [np.nan, 0.7]
    return dict(days=np.arange("2024-01-01", "2024-01-26", dtype="datetime64[D]").astype(str),
                codes=np.array(["600001", "600002"]), t=np.array([23, 23]), c=np.arange(2),
                x=x, status=np.ones_like(prices), close=prices, high=prices.copy(),
                prev=np.roll(prices, 1, axis=0))


def test_trend_rejects_discontinuity_and_falling_stock(methods):
    raw = sample()
    assert methods.trend(raw, 23, np.arange(2)).all()
    assert not methods.trend(raw, 22, np.arange(2)).any()
    raw["status"][0, 0] = 2
    raw["prev"][4, 1] += 1
    assert not methods.trend(raw, 23, np.arange(2)).any()
    raw = sample()
    raw["close"] = raw["close"][::-1]
    raw["high"] = raw["close"]
    raw["prev"] = np.roll(raw["close"], 1, axis=0)
    assert not methods.trend(raw, 23, np.arange(2)).any()


def test_rank_and_industry_require_only_known_information(methods):
    raw = sample()
    args = np.arange(2), np.array([[0.8, 0.1], [0.7, 0.1]])
    chosen = methods.select(raw, *args)
    day = raw["days"][23]
    for key in ("joint", "matched", "trend"):
        assert chosen[key][day][0]["code"] == "600001"
    for key in ("environment", "blend", "combined"):
        assert chosen[key][day][0]["code"] == "600002"
    raw["close"][24] = 0
    assert methods.select(raw, *args) == chosen
    raw["x"][:, 19] = 0.5
    assert not methods.select(raw, *args)["combined"]
    assert not methods.select(raw, np.arange(2), np.zeros((2, 2)))["trend"]


def test_universe_and_constant_momentum(methods):
    raw = sample()
    raw["codes"][0] = "510300"
    with pytest.raises(ValueError, match="非主板"):
        methods.select(raw, np.arange(2), np.ones((2, 2)))
    for count in (1, 4):
        assert not methods.momentum(np.ones(count)).any()
    assert methods.momentum(np.array([0.1, 0.1, 0.1, 0.3]))[-1] == 1
