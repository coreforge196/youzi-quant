"""验证市场特征时点、季度训练和单股票账户的对照口径。"""
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def research(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import regime_study
    import regime_train
    return regime_train, regime_study


def test_market_history_is_causal_and_requires_continuity(research):
    train, _ = research
    prices = np.repeat((100 + 20 * np.arange(23))[:, None], 11, axis=1)
    raw = dict(close=prices, prev=prices - 20, status=np.ones_like(prices),
               amount=np.full(prices.shape, 1e8))
    initial = train.environment(raw)
    assert np.isnan(initial[18, 0]) and initial[19, 0] == 1
    assert np.isnan(initial[4, 1]) and initial[5, 1] > 0
    raw["status"][20, :2] = 2
    raw["prev"][20, 2:] -= 1
    changed = train.environment(raw)
    np.testing.assert_equal(changed[:20], initial[:20])
    assert np.isnan(changed[20:, :2]).all()
    assert changed[20, 3] == 1 and changed[20, 4] == 0


def test_quarter_only_uses_mature_labels_and_equal_days(research):
    train, _ = research
    days = np.array(["2013-12-31", "2014-01-02", "2014-02-03", "2016-12-28",
                     "2016-12-29", "2016-12-30", "2017-01-03"])
    times = np.array([0, 1, 1, 1, 3, 4, 6])
    known = np.array([1, 2, 2, 2, 4, 6, 7])
    growth = np.array([4., 1., 2., 1., -1., 3., np.nan])
    features = np.zeros((len(times), len(train.COLUMNS + train.CONTEXT)))
    scores, rates, folds, models = train.train(days, times, features, known, growth)
    assert len(folds) == len(models) == 1
    assert folds[0]["count"] == 4 and folds[0]["last"] == "2016-12-29"
    assert rates[-1] == pytest.approx(0.5)
    assert np.isnan(scores[:-1]).all() and np.isfinite(scores[-1])
    known[3] = times[3]
    with pytest.raises(ValueError, match="训练时间"):
        train.train(days, times, features, known, growth)


def test_filters_and_rank_never_replace_a_failed_pick(research):
    _, study = research
    assert not any(study.filters(np.array([0.5, 0.]), 0.4, 0.4).values())
    assert study.filters(np.array([0.51, np.nan]), 0.5, 0.4) == {
        "trend_only": True, "follow_only": False, "market": False, "gate": True, "both": False}
    old = np.array([[0.7, 1.], [0.3, 1.], [0.8, 0.]])
    loss = np.array([0.2, 0.1, 0.])
    scores = np.array([0.3, 0.6, 0.9])
    amount = np.array([10, 30, 60])
    codes = np.array(["600001", "600002", "600003"])
    assert study.leaders(old, loss, scores, amount, codes) == (0, 1)
    assert study.leaders(-old, loss, scores, amount, codes) is None
    raw = dict(t=np.zeros(3, int), c=np.arange(3), days=np.array(["2024-01-10"]),
               codes=codes, close=np.array([[501, 503, 505]]))
    prior = {key: {"2024-01-10": [{"code": "600001"}]} for key in study.CONTROLS}
    plans, _ = study.decisions(raw, prior, np.arange(3), np.zeros((3, 28)), old, loss,
                               np.array([[0.51, 0.1]]), scores, np.full(3, 0.4))
    assert plans["market"] == plans["wide"] and not plans["gate"] and not plans["both"]
    assert plans["rerank"]["2024-01-10"][0]["code"] == "600002"


def test_diagnostics_excludes_period_end_unresolved_and_counts_no_fill(research):
    _, study = research
    days = np.array(["2023-12-27", "2023-12-28", "2023-12-29", "2024-01-02", "2024-01-03"])
    times = np.array([0, 1, 2, 3, 4])
    labels = dict(known=times + 1, stage=np.array([0, 3, 3, 1, -1]),
                  growth=np.array([0., 100 * np.log(1.1), 6., -1., np.nan]))
    picks = {day: [{"code": "600001"}] for day in days}
    lookup = {(day, "600001"): i for i, day in enumerate(days)}
    stats = study.diagnostics(dict(days=days), times, labels, np.array([0., 1., 0., 0., 1.]),
                              np.full(5, 0.5), np.ones((5, 2)), picks, lookup)
    assert stats["2017"]["groups"]["11"] == dict(signals=3, known=2, filled=1, kept=1,
                                                mean=pytest.approx(5.))
    assert stats["2017"]["brier"] == 0 and stats["2024"]["n"] == 1


def test_qualification_requires_both_windows_and_all_stress_starts(research):
    _, study = research
    rows = [dict(key=key, start=start, stress=stress, closed=40, total=10 if key == "wide" else 20,
                 drawdown=-30., acceleration={"won": 10}, years={"2026": 1.}, paths=[1.] * 6)
            for start in ("2017", "2024") for key in ("wide", "gate") for stress in (False, True)]
    stats = {start: dict(brier=0.2, base=0.21) for start in ("2017", "2024")}
    assert study.verdict(rows, stats, "gate")["qualified"]
    rows[3]["paths"][4] = 0
    stats["2024"]["brier"] = 0.21
    result = study.verdict(rows, stats, "gate")
    assert not result["qualified"] and result["failed"] == {"2017": ["stress"], "2024": ["brier"]}


def test_monthly_includes_idle_and_excludes_incomplete_month(research):
    import regime_audit
    ledger = [
        dict(day="2026-09-30", before=100., nav=100.),
        dict(day="2026-10-01", before=100., nav=120.),
        dict(day="2026-10-30", before=120., nav=130.),
        dict(day="2026-11-30", before=130., nav=117.),
        dict(day="2026-12-17", before=117., nav=234.),
    ]
    result = regime_audit.monthly(ledger)
    assert result["periods"] == 3 and result["flat"] == 1
    assert result["hits"] == result["positive"] == 1
    assert result["partial"] == 100 and result["worst"] == pytest.approx(-10)
    assert result["median"] == 0


def test_orders_split_into_fill_blocked_unavailable_and_pending(research):
    import regime_audit
    days = [str(d) for d in range(6)]
    orders = {d: [dict(code="600001", price=5)] for d in days}
    tape = {(d, "600001"): (5., 5., 5., True, False, 1e8) for d in days}
    tape["4", "600001"] = (5.05, 5., 5., True, False, 1e8)
    record = dict(trades=[dict(signal="0", entry="1", exit="3", code="600001")],
                  ledger=[dict(before=40000)] * 6, skipped=3, remaining=1)
    assert regime_audit.explain(days, orders, record, tape) == dict(bought=2, blocked=2, missed=1, pending=1)
    with pytest.raises(ValueError, match="计数不一致"):
        regime_audit.explain(days, orders, dict(record, skipped=2), tape)
