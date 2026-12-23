"""比较股池、排名与时间边界，使用独立测试夹具。"""
import numpy as np

from wave_study import rankings, rolling, wave
from wave_events import outcome, stats
from test_macd_520 import sample
from anticipate import Tape


def test_all_events_distinguish_unsettled_and_unfilled():
    raw = sample([500]*16)
    tape = Tape(raw)
    days = raw["days"].tolist()
    order = dict(day=days[0], code="000001", price=5., risk=3)
    net = outcome(days, tape, order)
    assert isinstance(net, float) and net < 0
    assert outcome(days[:2], tape, order) == "open"
    raw["status"][1,0] = 2
    assert outcome(days, tape, order) == "skipped"
    result = stats([net, "skipped", "open", "missing"])
    assert result["closed"] == 1 and result["hits"] == 4 and result["average"] == net


def test_rank_by_model_and_amount_independently():
    days = np.array(["2024-01-03"])
    codes = np.array(["600001","600002","600003"])
    x = np.zeros((3,len(wave.FIELDS)))
    x[:,4] = [3,1,2]
    x[:,-3] = 1
    x[1,-1] = 1
    p = rankings(days,codes,np.zeros(3,dtype=int),x,np.array([0.,1.,1.]))
    assert p["并集"]["amount"][days[0]][0]["code"] == "600001"
    assert p["并集"]["model"][days[0]][0]["code"] == "600003"
    assert p["主升引擎"]["model"][days[0]][0]["code"] == "600002"


def test_rolling_never_trains_on_unsettled_rows():
    days = np.array(["2018-12-27","2018-12-28"]+[f"{y}-01-02" for y in range(2019,2027)]+["2026-10-09"])
    t = np.arange(len(days))
    x = np.zeros((len(days),len(wave.FIELDS)))
    known = t+1
    _, folds, _ = rolling(days, t, known, t.astype(float), x)
    assert all(f["last"] < f["start"] for f in folds)
    assert folds[0]["samples"] == 1
    assert folds[-1]["samples"] == len(days)-2
