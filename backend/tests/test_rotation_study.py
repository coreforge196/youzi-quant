"""启动实验的成交、跨期隔离、题材去重与模型保留。行情均为测试夹具。"""
from datetime import date, timedelta
import gzip
import json

import pytest

from youzi_quant.config import ROOT
from youzi_quant.repositories.training_archive import archive
from youzi_quant.services import pullback_model, rotation
from youzi_quant.services.short_portfolio import AccountRules, replay


def execute(bars):
    days = [f"2026-04-{i+1:02}" for i in range(len(bars)+1)]
    order = dict(day=days[0], code="600001", price=5, risk=3)
    tape = {(day, order["code"]): bar for day,bar in zip(days[1:], bars, strict=True)}
    return replay({days[0]:[order]}, False, days, tape, 5, account=AccountRules(limit=103, dynamic=True))


def test_setups_keep_frozen_history_and_separate_each_new_day(monkeypatch):
    """扩表不得向旧窗口追加数据，新增窗口按交易日而非自然日预热。"""
    import duckdb
    from youzi_quant.repositories import rotation_history as history

    dates = [date(2026, 11, 18) + timedelta(days=i) for i in range(34)]
    dates = [day for day in dates if day.weekday() < 5]
    boundary = dates.index(date(2026, 12, 17))
    assert dates[-1] == date(2026, 12, 21)
    monkeypatch.setattr(history, "_setups", lambda db, start, first, end: [(start, first, end)])
    with duckdb.connect() as db:
        db.execute("CREATE TABLE sessions_v2 (k INTEGER, d DATE)")
        db.executemany("INSERT INTO sessions_v2 VALUES (?, ?)", list(enumerate(dates[:-2])))
        initial = history.setups(db)
        assert initial == [
            ("2010-01-01", "2010-01-01", "2020-12-31"),
            ("2020-12-01", "2021-01-01", "2026-12-17"),
        ]
        for i in range(boundary + 1, len(dates)):
            db.execute("INSERT INTO sessions_v2 VALUES (?, ?)", [i, dates[i]])
            initial.append((str(dates[i - 20]), str(dates[i]), str(dates[i])))
            assert history.setups(db) == initial


def test_setup_window_with_gap_and_new_market_day():
    """真实执行窗口 SQL，检查前二十日齐全、停牌及下一日扩表。"""
    import duckdb
    from youzi_quant.repositories.rotation_history import setups

    with duckdb.connect() as db:
        db.execute("""
            CREATE TABLE sessions_v2 AS
            SELECT CAST(stamp AS DATE) AS d, row_number() OVER (ORDER BY stamp) AS k
            FROM generate_series(DATE '2026-11-18', DATE '2026-12-18', INTERVAL 1 DAY) AS t(stamp)
            WHERE isodow(stamp) < 6
        """)
        db.execute("""
            CREATE VIEW universe AS
            SELECT d, k, c, '测试' AS sector, 500 AS cents, 500 AS prev, 5.0 AS h,
                   123456789.12 AS amt, 1000000 * pow(0.9, k) AS vol,
                   NOT (c = '600002' AND k = 12) AS ok
            FROM sessions_v2 CROSS JOIN (VALUES ('600001'), ('600002')) AS stock(c)
        """)
        before = setups(db)
        assert [str(row[0]) for row in before] == ["2026-12-16", "2026-12-17", "2026-12-18"]
        db.execute("INSERT INTO sessions_v2 VALUES (DATE '2026-12-21', 24)")
        after = setups(db)
        assert after[:-1] == before
        assert all(row[1] == "600001" for row in after)
        assert after[-1][0] == date(2026, 12, 21)
        assert after[-1][-1] == [500] * 20


def test_stop_survives_floor_and_suspension():
    bars = [(5,4.8,5,1,0,100), (4.32,4.4,4.8,1,0,100), (0,0,4.4,0,0,0)]
    assert execute(bars)["remaining"] == 1
    result = execute(bars+[(4.48,4.5,4.4,1,0,100)])
    trade, = result["trades"]
    assert trade["reason"] == "止损" and trade["at_open"]
    assert (trade["trigger"],trade["exit"]) == ("2026-04-02","2026-04-05")
    assert trade["net"] == pytest.approx(100*(4.48*.9987/(5*1.0008)-1))


def test_trailing_only_uses_next_open():
    bars = [(5,5.4,5,1,0,100), (5.4,5.2,5.4,1,0,100)]
    assert not execute(bars)["trades"]
    trade, = execute(bars+[(5.16,5.5,5.2,1,0,100)])["trades"]
    assert trade["reason"] == "跟踪止盈" and trade["exit"] > trade["trigger"]
    assert trade["net"] == pytest.approx(100*(5.16*.9987/(5*1.0008)-1))


def test_no_repeated_industry_and_no_future_rank():
    rows = [(day, industry, 10, 8, gain, "2025-12-31") for day in ("a","b","c")
            for industry,gain in [("汽车",20),("医药",10),("零售",-20)]]
    result = rotation.rotation(rows)
    assert not result["b"]
    assert [r["name"] for r in result["c"]] == ["汽车产业","医药健康","大消费"]
    more = rotation.rotation(rows + [("d","汽车",10,0,-10,"2025-12-31")])
    assert more["c"] == result["c"] and more["d"][0]["state"] == "转弱"
    group = [dict(code=c,sector="汽车",ratio=.6,distance=.2,amount=a,change=0)
             for c,a in [("600001",1),("600002",2)]]
    _, _, leaders = rotation.rank_day(group,result["c"],{})
    assert len(leaders)==1 and leaders[0]["code"]=="600002" and leaders[0]["peers"]==2


def test_news_first_seen_and_alias_veto():
    stamp = "2026-12-17T14:00:00+08:00"
    article = dict(title="智能驾驶获批",published=stamp,first_seen=stamp,channel="测试",link="a")
    risk = dict(article, title="汽车下跌",link="b",first_seen="2026-12-17T15:01:00+08:00")
    count, evidence = rotation.news_at("2026-12-17",[article,risk])
    assert count == 1 and evidence["汽车产业"]["positive"]
    assert rotation.news_at("2026-12-18",[article,risk])[1]["汽车产业"]["risk"]
    assert not rotation.news_at("2026-12-17",[dict(article,title="汽车预计增长")])[1]


def test_rolling_labels_and_same_quota(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"research/experiments_v3"))
    import rolling_rotation as study
    from youzi_quant.services.model_strategies import DAILY_PLANS

    days = [(date(2022,8,18)+timedelta(days=i)).isoformat() for i in range(503)]
    rows = [dict(code="a"),dict(code="b")]
    outcomes = [(d,[1.,2.],1.) for d in days]
    orders = {key:{} for _,key,_ in DAILY_PLANS}
    class DummyModel:
        def model_to_string(self):
            return "测试"
        def predict(self, matrix, **kwargs):
            return [.5 if matrix.shape[1]==1 else 1., .75]
    def fit(samples):
        assert len(samples)==500
        assert samples[0][0] == days[2] and samples[-1][0] == days[-2]
        return DummyModel()
    monkeypatch.setattr(study,"fit_return",fit)
    day = days[-1]
    latest, proof = study.rolling(days, {day:rows}, outcomes, {day:[]}, orders, 1, lambda r,t:[1.,2.])
    assert latest["selected"] == 1 and len(proof["predictions"])==2
    assert orders["consensus"][day] == [rows[1]]
    assert orders["daily_matched"][day] == [rows[0]]


def test_independent_horizons_and_order_quota(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"research/experiments_v3"))
    from rotation_model import labels
    from rolling_rotation import choose

    days = [f"2026-04-{i+1:02}" for i in range(7)]
    first = dict(code="600001", day=days[0], sector=None, score=None, price=5., change=0,
                 amount=1, ratio=.7, risk=3, swing=1., support=4.95, pressure=5., distance=0,
                 short1=.8, short3=.2)
    second = dict(first,code="600002", short1=.3,short3=.9)
    tape = {(day, first["code"]):(5,5+i/100,5+(i-1)/100,1,0,100) for i,day in enumerate(days[1:],1)}
    pool = {days[0]:[first]}
    outcomes = [labels(days,pool,tape,{days[0]:[]},hold)[0] for hold in (1,3,5)]
    assert [r[0] for r in outcomes] == [days[2],days[4],days[6]]
    assert outcomes[0][2] < outcomes[1][2] < outcomes[2][2]
    assert choose([first,second],1)["short1"] == [first]
    assert choose([first,second],3) == {"short3":[second],"short3_matched":[first]}


def test_archive_and_revision(tmp_path):
    (tmp_path/"ashare_pit.duckdb").touch()
    path = tmp_path/pullback_model.FILE
    path.write_bytes(b"{}")
    assert pullback_model.needs_update(tmp_path)
    current = json.dumps(dict(revision=pullback_model.REVISION,report={})).encode()
    for payload in (b"{}",current,current):
        archive(tmp_path,payload,"2026-12-17")
    path.write_bytes(current)
    assert not pullback_model.needs_update(tmp_path)
    items = list((tmp_path/"training-history").glob("*.gz"))
    assert len(items)==2 and {gzip.decompress(p.read_bytes()) for p in items}=={b"{}",current}
