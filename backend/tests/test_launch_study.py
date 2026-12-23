"""启动前模型、账户执行和最终观察名单的回归测试。"""
import json

import pytest

from youzi_quant.config import ROOT
from youzi_quant.services.short_portfolio import AccountRules, budget_divisor, replay


@pytest.fixture
def study(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"research/experiments_v3"))
    import launch_study
    return launch_study


def test_three_day_launch_needs_complete_path(study):
    row = dict(code="A",price=5,pressure=5.1)
    days = ["1","2","3"]
    tape = {(d,"A"):(5,p,prev,1,0,1e8) for d,p,prev in
            zip(days,[5.15,5.1,5],[5,5.15,5.1])}
    assert study.breakout(row,days,tape)==1
    assert study.breakout(row,days[:2],tape) is None
    assert study.breakout(dict(row,pressure=5.15),days,tape)==0
    tape["3","A"] = (5,5,4.9,1,0,1e8)
    assert study.breakout(row,days,tape) is None


def test_leader_uses_whole_industry_not_one_candidate(study):
    row = dict(base=.6,flow=.7,sector=.8,launch=.3,topic=None,peers_all=[.6,.5,1,.55,0])
    weak = dict(row,peers_all=[.1,.9,1,.8,0])
    groups = study.select([weak,row])
    assert groups["leader"]==[row] and groups["matched"]==[weak]
    assert not study.is_leader(dict(row,topic="强势",peers_all=[None]*5))
    assert not study.select([dict(row,launch=.299)])["confirm"]


def test_flow_missing_and_compression(study):
    from launch_inputs import compression
    bars = [[5.2,4.8,5,5,100,1e8]]*5+[[5.1,4.9,5,5,100,1e8]]*5
    assert compression(bars)[0] == pytest.approx(.5)
    assert compression(bars[:-1])==[None]*5


def test_budget_uses_only_last_five():
    good = [{"profit":1}]*5
    assert budget_divisor(None,good)==12
    assert budget_divisor(39,good)==12
    assert budget_divisor(60,good[:4])==6
    assert budget_divisor(60,[{"profit":-100}]+good)==4
    assert budget_divisor(70,good+[{"profit":-10}])==12


def account(prices, rules, blocked=False):
    days = [str(i) for i in range(len(prices)+1)]
    orders = {"0":[dict(day="0",code="A",price=5,risk=3,breadth=35)]}
    tape = {(str(i),"A"):(5 if i==1 else prev,p,prev,1,0,1e8)
            for i,(prev,p) in enumerate(zip([5]+prices,prices),1)}
    if blocked:
        tape["2","A"] = (4.23,4.7,4.7,1,0,1e8)
    return replay(orders,False,days,tape,5,account=rules)


def test_extension_and_trailing_following_open(study):
    from exit_study import rules
    prices = [5.1,5.2,5.3,5.4,5.4,5.45,5.5,5.5,5.6]
    assert account(prices,rules("fixed"))["trades"][0]["held"]==5
    trade = account(prices,rules("both"))["trades"][0]
    assert trade["held"]==8 and trade["extended"] and trade["divisor"]==12
    trade = account(prices[:5]+[5.2,5.3],rules("trailing"))["trades"][0]
    assert (trade["reason"],trade["trigger"],trade["exit"])==("跟踪止盈","6","7")
    assert account(prices[:6],rules("trailing"))["remaining"]==1
    with pytest.raises(ValueError):
        account(prices,AccountRules(extend_winners=True))


def test_target_strict_and_stop_delayed(study):
    from exit_study import rules
    prices = [5.25,5.30,5.35,5.4]
    assert account(prices,rules("target5"))["trades"][0]["exit"]=="3"
    assert account(prices,rules("target6"))["trades"][0]["exit"]=="4"
    trade = account([4.7,4.7,4.7],rules("target6"),True)["trades"][0]
    assert trade["trigger"]=="1" and trade["exit"]=="3"


def test_shortlist_deduplicates_and_requires_both_periods(study):
    from exit_study import shortlist
    rows = [dict(source=key,key=key,annual=n,drawdown=-3,total=2,closed=60,start=year,stress=stress)
            for key,n in (("probe",4),("joint",2),("public",9),("flow",5))
            for year in ("2017","2024") for stress in (False,True)]
    assert shortlist(rows)==["flow","probe"]
    rows[0]["closed"]=59
    rows[-1]["total"]=-1
    assert shortlist(rows)==["joint"]


def test_summary_does_not_leak_or_accept_incomplete_results(tmp_path):
    from youzi_quant.services.pullback_model import shortlist_summary
    def rows(count):
        return [dict(key=str(i),strategy="缩量",source="flow",start=y,end="2026",stress=s,total=3,
                     win=50,annual=1,closed=70,drawdown=-4,profit=1200,floor=0,goal=0,
                     extended=0,reduced=0,enlarged=0,year_return=-1,without_five=-100,private="hidden")
                for i in range(count) for y in ("2017","2024") for s in (False,True)]
    data = dict(revision="exit-16",weeks=19,total=500,quarters=40,end="2026",cutoff="2025",
                results=rows(21),launch=rows(9),chosen=["1"],journals=[1])
    path = tmp_path/"exit-16.json"
    path.write_text(json.dumps(data))
    assert shortlist_summary(tmp_path,"2025") is None
    result = shortlist_summary(tmp_path,"2026")
    assert result["results"][0]["year_return"]==-1
    assert result["results"][0]["without_five"]==-100
    assert "journals" not in result and "private" not in result["results"][0]
    data["results"].pop()
    path.write_text(json.dumps(data))
    assert shortlist_summary(tmp_path,"2026") is None
