"""首板回踩的信号隔离、模型训练截止日与利润拆分。"""
import duckdb
import pytest

from youzi_quant.config import ROOT
from youzi_quant.services.pullback_model import trade_summary


@pytest.fixture()
def trial(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"research/experiments_v3"))
    import rebound
    return rebound


@pytest.mark.parametrize("close,expected", [(5.45,1),(5.25,0),(5.9,0)])
def test_direct_never_uses_later_rebound(trial,close,expected):
    with duckdb.connect() as db:
        db.execute("""
            CREATE TABLE universe AS SELECT k, p, pc, round(p*100)::BIGINT cents,
                round(pc*100)::BIGINT prev, true AS ok, '600001' AS c,
                2e8 AS amt, '汽车' AS sector, 5 AS o, 5 AS l, 6 AS h, k AS d
            FROM (VALUES (1,5,5),(2,5.5,5),(3,5.3,5.5),(4,?,5.3)) t(k,p,pc)
        """,[close])
        db.execute("CREATE TABLE sessions_v2 AS SELECT k,d FROM universe")
        direct,pools = trial.candidates(db)
        assert list(direct) == ["2"] and direct["2"][0]["price"] == 5.5
        assert len(pools["4"]) == expected


def test_quarterly_cutoff_and_same_quota(trial,monkeypatch):
    days = ["2024-01-02"]
    pool = [dict(score=.5,direction=.8),dict(score=.6,direction=.5),dict(score=.9,direction=.7)]
    selected = trial.select(pool)
    assert selected["joint"] == [pool[2]]
    assert selected["matched"] == pool[:2]
    assert selected["model"] == pool[1:][::-1]
    samples = [("2023-12-29",[1],1)]*119+[("2024-01-01",[1],1)]
    monkeypatch.setattr(trial,"labels",lambda *args,**kwargs:samples)
    folds = trial.forecast(days,{days[0]:pool},{},{},{})
    assert folds[0]["train"] == 119 and folds[0]["last_label"] == "2023-12-29"


def test_breakdown_keeps_break_even_trades():
    assert trade_summary([])["per_trade"] is None
    result = trade_summary([dict(profit=v) for v in [6,9,-3,0]])
    assert result == dict(wins=2,losses=1,average_win=7.5,average_loss=-3,per_trade=3)
