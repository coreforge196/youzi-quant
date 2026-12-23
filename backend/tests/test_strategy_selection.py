"""优选规则与实际固定退出标签的回归保护，仅使用测试夹具。"""
from datetime import date, timedelta

import pytest

from youzi_quant.config import ROOT
from youzi_quant.services.short_portfolio import AccountRules


@pytest.fixture()
def study(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import strategy_selection
    return strategy_selection


def test_rank_filters_fragile_results_and_weights_both_metrics(study):
    def option(key, total, win, **changes):
        metrics = dict(total=total, win=win, without_best=5, closed=60, drawdown=-10)
        return dict(key=key, normal=metrics, stress={**metrics, **changes})

    rows = [option("thin", 20, 90, closed=59), option("isolated", 30, 80, without_best=0),
            option("deep", 15, 65, drawdown=-12.1), option("matched", 90, 99)]
    assert not study.rank(rows)
    rows += [option("high", 10, 53), option("balanced", 9, 58, drawdown=-8),
             option("frequent", 4, 61)]
    ranked = study.rank(rows)
    assert [r["key"] for r in ranked] == ["balanced", "high", "frequent"]
    assert all(r["points"] == 4 for r in ranked)


def test_forecast_isolation_and_quotas(study, monkeypatch):
    days = [(date(2022,8,18)+timedelta(days=i)).isoformat() for i in range(503)]
    pool = [dict(code="a", long_macd=-.1), dict(code="b", long_macd=0)]
    last = days[-1]
    orders = {key:{} for key in study.STRATEGIES}
    orders["daily_fixed"][last] = pool
    pools = {day:[] for day in days}
    pools[last] = pool
    def labels(*args, rules, **kwargs):
        assert rules == AccountRules(limit=103)
        return [(d,[1.]*22,1.) for d in days]

    class Model:
        def model_to_string(self):
            return "测试"

        def predict(self, matrix, **kwargs):
            return [.5, .8] if matrix.shape[1] == 14 else [.5, .4]

    def fit(samples):
        assert len(samples) == 500 and samples[0][0] == days[2] and samples[-1][0] == days[-2]
        return Model()

    monkeypatch.setattr(study, "labels", labels)
    monkeypatch.setattr(study, "expanded", lambda *args: [1.]*22)
    monkeypatch.setattr(study, "fit_return", fit)
    proof = study.forecast(days, pools, {}, {last:[dict(breadth=24)]}, orders)
    assert len(proof["predictions"]) == 2
    assert orders["expiry"][last] == orders["blend"][last] == orders["confirmed_macd"][last] == pool[1:]
    assert not orders["expiry_ta"][last] and not orders["breadth"][last]
    assert orders["blend_matched"][last] == pool[:1]
    assert study.select_orders(pool, pool, [dict(breadth=25)])["breadth"] == pool


def test_fixed_labels_ignore_intermediate_stop(study):
    days = [f"2025-04-{i:02}" for i in range(1,8)]
    item = dict(day=days[0], price=5, risk=3, code="a")
    bars = [(5,4.8,5),(4.7,4.9,4.8),(4.9,5,4.9),(5,5,5),(5,5,5),(5,5.1,5)]
    tape = {(d,"a"):(*bar,1,0,100) for d,bar in zip(days[1:], bars, strict=True)}
    args = (days,{days[0]:[item]},tape,{days[0]:[]})
    early, = study.labels(*args, vector=lambda *_: [])
    fixed, = study.labels(*args, vector=lambda *_: [], rules=AccountRules(limit=103))
    assert early[0] == days[2] and early[2] < 0
    assert fixed[0] == days[6] and fixed[2] > 0


def test_future_winners_cannot_change_choice(study,monkeypatch):
    monkeypatch.setattr(study, "STRATEGIES", {"one":("甲",5,False), "two":("乙",5,False)})
    results, journals = [], []
    for name in ("甲","乙"):
        for stress in (False, True):
            period = dict(total=10,closed=61,drawdown=-2,profit=4000,win=60)
            results.append(dict(strategy=name, stress=stress, selection_period=period))
            journals.append([dict(exit="2025-12-31",profit=4100 if name=="乙" else 1000),
                             dict(exit="2026-01-01",profit=9999)])
    report = study.evaluate(results,journals,{"one":{}},["2025-12-31","2026-01-01"])
    assert report["focus"]["key"] == "one"
    assert report["focus"]["stress"]["without_best"] == 3000
    assert report["eligible"] == 1 and not report["picks"]


def test_early_replay_stays_out_before_minimum_sample(study, monkeypatch):
    import early_check

    days = ["2016-12-30","2017-01-03","2017-01-04"]
    samples = [(days[0],[1],1)] * 119 + [(days[1],[1],0)]
    pools = {day:[dict(code="a")] for day in days}
    monkeypatch.setattr(early_check, "factors", lambda *_: [1])
    orders, skipped = early_check.orders_for(days, pools, {d:[] for d in days}, samples)
    assert skipped == 1 and orders == {days[-1]:pools[days[-1]]}


def test_old_window_not_confused_with_forward_period(tmp_path):
    import json
    from youzi_quant.services import pullback_model

    report = dict(full=dict(rotation=dict(selection=dict(eligible=2))))
    (tmp_path/pullback_model.FILE).write_text(json.dumps(dict(report=report)))
    row = dict(strategy="甲", stress=False, total=-3, win=42, drawdown=-10, closed=80,
               start="2017-01-03", end="2023-12-29")
    path = tmp_path/"early-check.json"
    path.write_text(json.dumps([row, dict(row, end="2024-03-01")]))
    def early():
        return pullback_model.read(tmp_path, None)["report"]["full"]["rotation"]["selection"]["early"]
    assert len(early()) == 1 and early()[0]["total"] == -3
    path.write_text("[")
    assert early() == []
