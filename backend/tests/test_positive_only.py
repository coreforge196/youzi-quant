"""正分开仓对照。只用事前预测做决定。"""
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def cash(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import positive_only
    return positive_only


def test_threshold_applies_after_short_penalty_and_checks_original_plan(cash):
    cases = [(0., -.1, -.1, 5), (.2, 0., 0., 5), (.4, .1, .2, 3), (.1, .05, .05, 5)]
    orders, holds = {}, {}
    for day, (fast, regular, score, hold) in enumerate(cases):
        orders[day] = [dict(day=day, predictions=[[9., 9.], [fast, regular]], score=score)]
        holds[day] = hold
    assert list(cash.positive_only(orders, holds)) == [2, 3]
    holds[2] = 5
    with pytest.raises(ValueError, match="退出期限"):
        cash.positive_only(orders, holds)
    orders[0][0]["predictions"][1][0] = float("nan")
    with pytest.raises(ValueError, match="缺失"):
        cash.positive_only(orders, holds)


def test_positive_group_must_improve_on_both_and_rejected_mean_must_be_negative(cash):
    rows = {k: dict(closed=40, total=1., stress=.5, trimmed=.5, drawdown=-30., win=50.,
                    accelerated=7, years={"2026": 0.}) for k in ("flow", "typed", "positive")}
    rows["positive"].update(total=2., stress=1.)
    events = dict(kept=dict(mean=.5), skipped=dict(mean=-.1))
    assert cash.checks(rows, events, False) == []
    events["skipped"]["mean"] = 0.
    rows["typed"]["total"] = 2.
    assert set(cash.checks(rows, events, True)) == {"标准净收益", "跳过日期负收益", "2026 年"}
