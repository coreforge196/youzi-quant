"""技术指标只使用收盘时已知的连续行情。所有数值为独立测试夹具。"""
import pytest

from youzi_quant.services.technicals import indicators

FLAT = (10., 10., 10., 10.)


def test_flat_and_minimum_history():
    assert indicators([]) is None
    assert indicators([FLAT] * 59) is None
    assert indicators([FLAT] * 60) == dict(
        k=50., d=50., j=50., dif=0., dea=0., macd=0., j_delta=0., macd_delta=0.)


def test_nine_day_range_and_macd_last_bar():
    # 倒数第十根的高低点不再参与，倒数第九根的最低价保留。
    bars = [FLAT] * 50 + [(19., 1., 10., 10.), (12., 8., 10., 10.)] + [FLAT] * 7
    before = indicators(bars + [FLAT])
    bars.append((12., 10., 11., 10.))
    result = indicators(bars)
    k = (100 + 75) / 3
    d = (100 + k) / 3
    dif = 2 / 13 - 2 / 27
    assert result == pytest.approx(dict(
        k=k, d=d, j=3*k-2*d, j_delta=3*k-2*d-50,
        dif=dif, dea=dif/5, macd=1.6*dif, macd_delta=1.6*dif))
    assert before["macd"] == 0


def test_ex_rights_rescale_yesterday_and_keep_inputs():
    # 最后一日价格折半，未变更的完整路径也全部使用新单位作对照。
    prior = [(10+i/100, 9+i/100, 9.5+i/100, 9.5+(i-1)/100) for i in range(80)]
    last = (5.4, 5.0, 5.3, prior[-1][2]/2)
    bars = prior + [last]
    expected = indicators([tuple(v/2 for v in row) for row in prior] + [last])
    yesterday = indicators(prior)
    today = indicators(bars)
    assert today == pytest.approx(expected)
    assert today["macd_delta"] == pytest.approx(today["macd"] - yesterday["macd"]/2)
    assert today["j_delta"] == pytest.approx(today["j"] - yesterday["j"])
    assert bars == prior + [last]


@pytest.mark.parametrize("bad", [
    (None, 9, 10, 10), (11, 9, 10, 0), (11, 9, float("nan"), 10),
    (float("inf"), 9, 10, 10), (9, 10, 10, 10), (10, 9, 11, 10),
])
def test_only_last_unbroken_segment_counts(bad):
    rows = [(4, 3, 4, 4)]*59 + [bad]
    assert indicators(rows) is None
    assert indicators(rows + [FLAT]*59) is None
    assert indicators(rows + [FLAT]*60) == indicators([FLAT]*60)
