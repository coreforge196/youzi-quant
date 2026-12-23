"""实验 39。只用单元测试数组核对分组、成熟时点和冻结模型回退。"""
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def specialist(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import specialist_study
    import specialist_train
    return specialist_train, specialist_study


def test_thresholds_are_joint_and_inclusive(specialist):
    train, _ = specialist
    assert train.sufficient(1000, 100, 30)
    assert not train.sufficient(999, 100, 30)
    assert not train.sufficient(1000, 99, 30)
    assert not train.sufficient(1000, 100, 29)


def test_specialists_share_full_day_baseline_and_only_see_settled_days(specialist):
    train, study = specialist
    # 100 个训练日各 10 只活跃股和 1 只高波动股，另 1 日因同行未结算全部排除。
    days = np.array([str(d) for d in np.arange("2016-01-01", "2016-04-12", dtype="datetime64[D]")]
                    + ["2017-01-03"])
    times = np.repeat([*range(101), 102], 11)
    stocks = np.tile(np.arange(11), 102) + (times % 3) * 11
    raw = dict(t=times, c=stocks, days=days)
    style = np.tile([2] * 10 + [3], 102)
    matrix = np.ones((len(times), len(train.BASE)), dtype=np.float32)
    growth = np.tile([1.] * 10 + [-10.], 102)
    known = times + 1
    known[-12] = 102
    labels = dict(known=known, growth=growth)
    rows, target, weights = train.relative_targets(times, known, growth, 102)
    assert len(rows) == 1100
    flow = np.full(len(times), np.nan)
    flow[-11:], original = train.fit_regression(matrix, rows, target, weights, train.BASE, matrix[-11:])
    folds = [dict(start="2017-01-01", count=1100, last=days[100], test=11)]
    scores, counts, models = train.train(raw, np.arange(len(times)), matrix, style, labels, flow, folds, [original])
    assert len(models) == 1
    assert counts[2]["count"] == 1000 and counts[3]["count"] == 100
    # 类内单独居中会得到 0，按全体原基准居中后活跃股应为 1。
    np.testing.assert_allclose(scores[-11:-1], 1.)
    assert scores[-1] == flow[-1]
    args = scores, np.array(models), counts, days[times], matrix, style, flow, folds
    active = study.verify(*args)
    assert active.sum() == 10 and not active[-1]
    counts[2]["last"] = folds[0]["start"]
    with pytest.raises(ValueError, match="时界"):
        study.verify(*args)
    counts[2]["last"] = days[100]
    scores[-1] += .1
    with pytest.raises(AssertionError):
        study.verify(*args)


def test_all_criteria_apply_to_same_group(specialist):
    _, study = specialist
    rows = {name: dict(closed=40, total=2., stress=1., trimmed=.1, drawdown=-30., win=50.,
                       accelerated=6, years={"2026": 0.}) for name in study.GROUPS}
    rows["blend"].update(total=3., stress=2.)
    stats = dict(changed=30, delta=.01)
    assert study.failures(rows, stats, False) == []
    assert study.failures(rows, stats, True) == ["2026 年"]
    rows["specialist"]["stress"] = 2.
    rows["flow"]["total"] = 3.
    rows["blend"].update(drawdown=-31., trimmed=0., accelerated=5)
    assert set(study.failures(rows, dict(changed=29, delta=0.), False)) == {
        "共同日改选", "标准净收益", "高费净收益", "最大回撤", "剔除三笔", "加速盈利占比", "独立收益差",
    }


def test_cross_year_and_open_trade_are_split_by_holding_day(specialist):
    from specialist_audit import attribution

    entries = [dict(signal="a", entry="2025-12-31"), dict(signal="b", entry="2026-01-06")]
    run = dict(remaining=1, trades=[dict(signal="a", exit="2026-01-05", profit=8.)], floating=-3.,
               ledger=[dict(day="2025-12-31", before=100., nav=105.),
                       dict(day="2026-01-05", before=105., nav=108.),
                       dict(day="2026-01-06", before=108., nav=105.)])
    first, second = attribution(run, entries)
    assert first["amount"] == 5. and first["total"] == 5.
    assert second["amount"] == 3. and second["total"] == 0.
    assert second["rest"] == pytest.approx(-300 / 105)
    run["floating"] = -2.
    with pytest.raises(ValueError, match="损益"):
        attribution(run, entries)
