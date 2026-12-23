"""强势周回看不得删除空仓、跨周拼接或按五日累计冒充每日达标。"""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from youzi_quant.repositories.rotation_history import index_extension
from youzi_quant.services.daily_target import measure, strong_weeks
from youzi_quant.services.market_source import refresh_index

DATES = [(date(2024,1,8)+timedelta(days=i)).isoformat() for i in range(5)]
TOPICS = {day:[{"breadth":60 if i<3 else 40}] for i,day in enumerate(DATES)}


def test_strong_week_needs_index_and_breadth():
    index = {d:1.01 for d in DATES}
    assert len(strong_weeks(DATES,index,TOPICS)["weeks"]) == 1
    assert strong_weeks(DATES[:-1],index,TOPICS)["complete"] == 0
    assert not strong_weeks(DATES,index,{**TOPICS,DATES[0]:[dict(breadth=59)]})["weeks"]
    index[DATES[-1]] = .91
    assert not strong_weeks(DATES,index,TOPICS)["weeks"]
    del index[DATES[-1]]
    assert strong_weeks(DATES,index,TOPICS)["missing"] == 1


@pytest.mark.parametrize("rates,low,high",[
    ([8,8,8,8,0],0,0), ([5,5,5,5,1.9999],0,0), ([2]*5,1,0), ([5]*5,1,1)
])
def test_all_five_days_required(rates, low, high):
    ledger = []
    value = Decimal("40000")
    for day, rate in zip(DATES,rates,strict=True):
        before = value
        value *= 1+Decimal(str(rate))/100
        ledger.append(dict(day=day,before=float(before),nav=float(value)))
    market = strong_weeks(DATES,dict.fromkeys(DATES,1.01),TOPICS)
    data = measure(ledger,market)
    assert data["strong"]["days"] == 5 and data["strong"]["flat"] == rates.count(0)
    assert data["floor"] == low and data["goal"] == high
    if not rates[-1]:
        assert data["best"] > 27.63
    assert measure(ledger,{"weeks":[]})["strong"]["average"] is None


def test_index_extension_stops_on_gap():
    rows = [[DATES[0],"sh.000001","101","100"],[DATES[1],"sh.000001","109","100"]]
    assert index_extension(rows,DATES,100) == {DATES[0]:1.01}
    assert not index_extension(rows,DATES[1:],100)


def test_no_overwrite_when_index_changes(tmp_path):
    class Response:
        error_code = "0"
        def query_history_k_data_plus(self,*args,**kwargs):
            self.rows = iter([["2026-09-24","sh.000001","100","99"],
                              ["2026-09-25","sh.000001",self.price,"100"]])
            return self
        def next(self):
            self.current = next(self.rows,None)
            return self.current is not None
        def get_row_data(self):
            return self.current

    bs = Response()
    bs.price = "102"
    refresh_index(tmp_path/"raw",bs,"2026-09-25")
    data = tmp_path/"sh000001.json"
    previous = data.read_bytes()
    bs.price = "104"
    with pytest.raises(ValueError):
        refresh_index(tmp_path/"raw",bs,"2026-09-25")
    assert data.read_bytes() == previous
