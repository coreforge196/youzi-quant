"""实验 41。验证完整年度口径、相对筛选与严格条件相互独立。"""
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def comparison(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import flow_comparison
    return flow_comparison


def test_complete_years_exclude_partial_and_pool_trade_counts(comparison):
    rows = {str(year): dict(total=year - 2021, stress=year - 2022, closed=1, wins=0, delta=.5)
            for year in range(2017, 2026)}
    rows["2018"].update(closed=8, wins=4, delta=-8.)
    rows["2026"] = dict(total=500., stress=500., closed=90, wins=90, delta=100.)
    result = comparison.annual_summary(rows)
    assert result["win"] == 25. and result["closed"] == 16
    assert result["total"] == dict(positive=4, median=0., worst_year="2017", worst=-4.)
    assert result["stress"] == dict(positive=3, median=-1., worst_year="2017", worst=-5.)
    assert result["year"] == "2018" and result["delta"] == -8.


def test_zero_trade_years_have_no_win_rate(comparison):
    rows = {year: dict(total=0., stress=0., closed=0, wins=0, delta=0.) for year in comparison.FULL_YEARS}
    result = comparison.annual_summary(rows)
    assert result["win"] is None
    assert result["total"]["positive"] == 0 and result["stress"]["positive"] == 0


@pytest.fixture
def controls(comparison):
    rows = {start: {key: dict(total=8., closed=40, stress=3., trimmed=1., drawdown=-30., win=60.)
                    for key in comparison.KEYS} for start, _ in comparison.PERIODS}
    summary = {key: dict(total=dict(median=4.), stress=dict(median=2.)) for key in comparison.KEYS}
    return rows, summary


def test_relative_choice_does_not_imply_cross_period_pass(comparison, controls):
    rows, summary = controls
    rows["2017"]["flow"].update(stress=-1., trimmed=0., drawdown=-31., win=59.)
    summary["flow"]["stress"]["median"] = 0.
    result = comparison.assess(rows, summary)
    assert result["selected"] == "flow"
    assert not result["relative_failures"]["flow"]
    assert set(result["strict_failures"]["flow"]) == {
        "2017 起算高费净收益", "2017 起算去三笔重放", "2017 起算最大回撤", "2017 起算胜率", "完整年高费中位数",
    }
    assert not result["strict_failures"]["blend"]


def test_selection_tie_breaks_and_no_eligible_choice(comparison, controls):
    rows, summary = controls
    rows["2024"]["positive"]["win"] = 80.
    assert comparison.assess(rows, summary)["selected"] == "positive"
    summary["typed"]["total"]["median"] = 8.
    assert comparison.assess(rows, summary)["selected"] == "typed"
    rows["2024"]["blend"]["stress"] = 9.
    assert comparison.assess(rows, summary)["selected"] == "blend"
    rows["2017"]["flow"]["total"] = 0.
    rows["2017"]["specialist"]["closed"] = 39
    rows["2024"]["blend"]["trimmed"] = 0.
    rows["2024"]["typed"]["stress"] = 0.
    rows["2024"]["positive"]["closed"] = 39
    assert comparison.assess(rows, summary)["selected"] is None


def test_reject_mismatched_cash_dates_before_replay(comparison, monkeypatch):
    style = dict(source="common", plans=dict(orders=dict(typed={}), choices=dict(typed={})))
    specialist = dict(source="common", plans=dict(flow={}))
    cash = dict(source=comparison.STYLE, plans=["2024-01-02"])
    mapping = {comparison.STYLE: style, comparison.SPECIALIST: specialist, comparison.POSITIVE: cash}
    monkeypatch.setattr(comparison, "frozen", lambda root, sha: mapping[sha])
    with pytest.raises(ValueError, match="历史日期"):
        comparison.sources(ROOT)
