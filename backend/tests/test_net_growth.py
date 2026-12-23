"""净收益标签和事前单股排序的边界。"""
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def growth(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"research/experiments_v3"))
    import net_growth
    return net_growth


def test_exits_reflect_limit_delay_and_no_fill(growth):
    b = dict(days=np.arange(9),t=np.array([0,0,0,5]),c=np.arange(4))
    for name,number in (("close",500),("prev",500),("opening",500),("status",1),("amount",1e7)):
        b[name] = np.full((9,4),number)
    b["close"][6,0] = 450
    b["prev"][7,0] = 450
    b["close"][7,0] = 465
    b["opening"][1,1] = 515
    b["status"][5:,2] = 0
    exits,y = growth.outcomes(b,np.arange(4))
    assert list(exits)==[7,1,5,9]
    assert y[0]==pytest.approx(100*np.log(.93*.9987/1.0008))
    assert y[1]==0 and y[2]==-100 and np.isnan(y[3])
    known,rel = growth.centered(b["t"],exits,y)
    assert list(known)==[7,7,7,9]
    assert rel[:3].sum()==pytest.approx(0)
    assert np.isnan(rel[3])


def test_sort_ignores_future_prices(growth):
    from net_growth_study import plans
    b = dict(days=np.array(["2024-01-02","2024-01-03"]),t=np.array([0,0,0]),
             c=np.arange(3),codes=np.array(["600001","600002","600003"]),
             close=np.full((2,3),500),x=np.zeros((3,22)))
    b["x"][:,4] = [2,3,1]
    scores = np.array([[.7,.1],[.9,-.2],[.5,.6]])
    picks = plans(b,np.arange(3),scores)
    assert picks["joint"]["2024-01-02"][0]["code"]=="600001"
    assert picks["absolute"]["2024-01-02"][0]["code"]=="600002"
    assert picks["matched"]==picks["amount"]
    b["close"][1,1] = 555
    assert plans(b,np.arange(3),scores)==picks
