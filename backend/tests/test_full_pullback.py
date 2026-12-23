"""全候选实验的日历、成交、费用和样本隔离。数值均为独立测试夹具。"""
import duckdb
import pytest

from youzi_quant.repositories.pullback_history import history
from youzi_quant.services.short_portfolio import (
    MissingExitError, available, event, extremes, outcome, replay,
)


DAYS = [f"2025-01-{d:02d}" for d in range(1, 9)]
CODE = "600001"


def test_large_gain_uses_fifth_exit_after_fees():
    tape = {(d,CODE): (5,5,5,1,0,100) for d in DAYS}
    for j, close in enumerate((5.45,5.95,6.50,6.90,7.00), start=2):
        prev = tape[DAYS[j-1],CODE][1]
        tape[DAYS[j],CODE] = (prev,close,prev,1,0,100)
    assert outcome(DAYS,0,CODE,tape,5) == (DAYS[6],1)
    assert outcome(DAYS,0,CODE,tape,5,large_gain=True) == (DAYS[6],0)
    tape[DAYS[6],CODE] = (6.9,7.1,6.9,1,0,100)
    assert outcome(DAYS,0,CODE,tape,5,large_gain=True) == (DAYS[6],1)
    assert outcome(DAYS[:6],0,CODE,tape,5,large_gain=True) == ("9999",None)
    result = replay({DAYS[0]:[dict(day=DAYS[0],code=CODE,price=5)]}, False, DAYS, tape, 5)
    assert result["between"] == 1 and result["best"]["held"] == 5


def test_net_intervals_and_no_trades():
    result = extremes([dict(net=v) for v in (39.999, 40, 80, 80.001, -5)])
    assert (result["between"], result["above"], result["closed"]) == (2, 1, 5)
    assert result["worst"] == -5
    assert extremes([])["best"] is None


def test_limit_delay_and_fees_agree_between_event_and_portfolio():
    tape = {(day, CODE): (5,5,5,1,0,100) for day in DAYS}
    tape[DAYS[4], CODE] = (5,4.5,5,1,0,100)
    tape[DAYS[5], CODE] = (0,4.5,4.5,0,0,0)
    tape[DAYS[6], CODE] = (4.5,4.9,4.5,1,0,100)
    orders = {DAYS[0]: [dict(day=DAYS[0], code=CODE, price=5)]}
    assert outcome(DAYS[:6],0,CODE,tape,3) == ("9999", None)
    assert outcome(DAYS,0,CODE,tape,3) == (DAYS[6], 0)
    item = event(DAYS,0,CODE,tape,3)
    assert item["held"] == 5 and item["entry"] == DAYS[1]
    assert item["net"] == pytest.approx(100*(4.9*.9987/(5*1.0008)-1))
    for stress in (False,True):
        result = replay(orders, stress, DAYS, tape, 3)
        assert result["closed"] == 1 and result["annual"] is None and result["win"] == 0
        assert result["best"]["held"] == 5
        if stress:
            assert result["best"]["net"] < item["net"]
        else:
            assert result["best"]["net"] == pytest.approx(item["net"])
    del tape[DAYS[5], CODE]
    with pytest.raises(MissingExitError):
        event(DAYS,0,CODE,tape,3)
    assert outcome(DAYS,0,CODE,tape,3) == ("9999", None)
    with pytest.raises(ValueError, match="持仓行情缺失"):
        replay(orders,False,DAYS,tape,3)


@pytest.mark.parametrize("quote", [None,(5.5,5.5,5,1,0,100),(5,5,5,1,1,100),(5,5,5,0,0,0)])
def test_not_available(quote):
    assert not available(quote)


def test_full_pool_uses_only_prior_industry_and_keeps_delisted_symbols(tmp_path):
    path = tmp_path/"test.duckdb"
    days = [f"2021-01-{i:02d}" for i in range(1,13)]
    with duckdb.connect(str(path)) as db:
        db.execute("""
            CREATE TABLE security_master AS
            SELECT i AS security_id, (600000+i)::VARCHAR AS symbol, '2019-01-01'::DATE AS list_date,
                   '2021-01-18'::DATE AS delist_date FROM range(1,7) r(i);
            CREATE TABLE industry AS
            SELECT security_id, '2020-12-31'::DATE AS snap_date, '旧分类' AS industry FROM security_master
            UNION ALL SELECT security_id, '2021-01-10'::DATE, symbol FROM security_master;
            CREATE TABLE bars AS
            SELECT security_id, '2020-12-31'::DATE+i::INT AS trade_date, 5.0::DOUBLE AS open,
                   5.6::DOUBLE AS high, 4.9::DOUBLE AS low,
                   CASE WHEN i=8 THEN 5.5 WHEN i=9 THEN 5.55 WHEN i=10 THEN 5.4 ELSE 5 END::DOUBLE AS close,
                   CASE WHEN i=9 THEN 5.5 WHEN i=10 THEN 5.55 ELSE 5 END::DOUBLE AS preclose,
                   2e8 AS amount, 100 AS volume, 1 AS tradestatus,
                   (security_id=6 AND i=10)::INT AS isST
            FROM security_master CROSS JOIN range(1,13) r(i)
        """)
    rows, _ = history(path, days, days[-1])
    assert len(rows) == 5 and all(str(row[0]) == days[9] for row in rows)
    assert rows[0][-2] == 0 and rows[0][-1] == pytest.approx(5.4/5.55-1)
    with duckdb.connect(str(path)) as db:
        db.execute("UPDATE bars SET close=7 WHERE trade_date>'2021-01-10'")
    changed, _ = history(path, days, days[-1])
    assert changed == rows
    with pytest.raises(ValueError, match="交易日缺失"):
        history(path, days[1:], days[-1])
