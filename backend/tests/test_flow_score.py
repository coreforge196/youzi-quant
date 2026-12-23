"""量价推理离线边界与训练口径对照，全部使用测试夹具。"""
import hashlib
import json
import sqlite3

import numpy as np
import pytest

from youzi_quant.config import ROOT
from youzi_quant.repositories.flow_bars import read
from youzi_quant.repositories.increment import Increment
from youzi_quant.services import flow_score
from youzi_quant.services.flow_features import CORE, FLOW, HISTORY, features, indicators


def test_bad_package_and_quarter_do_not_read_quotes(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="尚未核验"):
        flow_score.score(tmp_path, "2027-01-05")
    with pytest.raises(ValueError, match="缺少"):
        flow_score.score(tmp_path, "2026-12-18")
    path = tmp_path / "flow-2026Q4.json"
    path.write_bytes(b"broken")
    with pytest.raises(ValueError, match="校验失败"):
        flow_score.score(tmp_path, "2026-12-18")
    bundle = dict(quarter="2026Q4", anchor="2026-09-24", trained_through="2026-10-01", start="2026-10-01")
    path.write_text(json.dumps(bundle), encoding="utf8")
    monkeypatch.setitem(flow_score.DIGESTS, "2026Q4", hashlib.sha256(path.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="训练日期"):
        flow_score.score(tmp_path, "2026-12-18")


def test_signal_day_is_closed_and_gaps_cannot_be_skipped(tmp_path):
    store = Increment(tmp_path / "ashare_pit.duckdb")
    folder = store.folder / "raw"
    folder.mkdir(parents=True)
    days = ["2026-12-16", "2026-12-17", "2026-12-18"]
    calendar = dict(fields=["calendar_date", "is_trading_day"], rows=[[d, "1"] for d in days])
    (folder / "calendar-2026-12-16-2026-12-18.json").write_text(json.dumps(calendar), encoding="utf8")
    store.prepare(days[:1] + days[2:])
    for day in days[::2]:
        audit = dict(day=day, ready=True, expected=1, received=1, missing=0, conflicts=0, star=0, growth=0)
        store.publish(audit, [(day, "600001", "测试股票", "2011-10-10", 5., 6., 4., 5., 5., 10, 50, 1, 0)], [])
    rows, names = read(tmp_path, "2026-12-15", days[0])
    assert rows["day"].tolist() == days[:1] and names == {"600001": "测试股票"}
    with pytest.raises(ValueError, match="登记"):
        read(tmp_path, "2026-12-15", days[2])
    store.prepare(days[1:2])
    with pytest.raises(ValueError, match="未通过"):
        read(tmp_path, "2026-12-15", days[2])
    with sqlite3.connect(store.path) as db:
        db.execute("DELETE FROM prices WHERE day=?", (days[0],))
    with pytest.raises(ValueError, match="缺失"):
        read(tmp_path, "2026-12-15", days[0])


def test_rolling_inputs_reproduce_training_and_reset_at_gap(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    from anticipate_inputs import build
    from leader_features import pressure
    from speed_train import inputs
    from stock_methods import trend

    n = 100
    codes = np.array(["600001", "600002", "600003", "600004"])
    t = np.arange(n, dtype=np.int32)[:, None]
    close = 450 + np.array([0, 15, 25, 50], dtype=np.int32) + t + t % 7
    close[-1] = close[-2] - 1
    prev = np.vstack((close[0] - 1, close[:-1]))
    status = np.ones_like(close)
    status[60, 1] = 2
    status[90, 2] = 3
    bars = dict(close=close, prev=prev, high=close + 6, low=close - 5, opening=close - 3,
                status=status, valid=status == 1, volume=np.full(close.shape, 1e7),
                amount=np.full(close.shape, 1e8), industry=np.zeros(close.shape), codes=codes)
    bars["amount"][-1, 3] = 1e7
    raw = {**bars, **build(bars)}
    ids, core = inputs(raw)
    today = raw["t"][ids] == n - 1
    selected = ids[today]
    stocks = raw["c"][selected]
    flow = pressure(raw, raw["t"][selected], stocks)
    original = np.column_stack((core[today], flow))
    warm = indicators({k: v[:75] for k, v in bars.items()})
    window = {k: v[75-HISTORY:] for k, v in bars.items()}
    state = indicators(window, warm)
    fresh = indicators(bars)
    for key in fresh:
        np.testing.assert_array_equal(fresh[key], state[key])
    symbols, matrix, strong, breadth = features(window, state, codes, np.ones(4, dtype=int), [])
    assert len(symbols) == 2 and breadth == 0 and np.isnan(matrix[1, CORE.index("k")])
    np.testing.assert_equal(symbols, codes[stocks])
    np.testing.assert_equal(matrix, original)
    np.testing.assert_equal(strong, trend(raw, n - 1, stocks))
    chosen, *_ = features(window, state, codes, np.ones(4, dtype=int), ["600001"])
    assert chosen.tolist() == ["600002"]


def test_rank_and_exclusion_keep_the_first_winner(monkeypatch):
    codes = np.array(["600001", "600002", "600003", "600004", "600005"])
    matrix = np.zeros((5, len(CORE + FLOW)), dtype=np.float32)
    matrix[:, CORE.index("amount")] = [1., 2., 2., 5., 9.]
    matrix[:, CORE.index("industry")] = .6
    matrix[:, CORE.index("price")] = 5.
    matrix[:, CORE.index("breadth")] = .6
    scores = np.array([[.3, .1, .1, .4], [.3, .2, .1, .4], [.3, .2, .1, .4],
                       [.3, .5, .2, .4], [.5, 0., .1, .7]])
    np.testing.assert_equal(flow_score.rank(codes, matrix, scores), [1, 2, 0, 3])
    model = dict(quarter="2026Q4", trained_through="2026-09-30", anchor="2026-09-24", models=[])
    strong = np.ones(5, dtype=bool)
    names = {c: c for c in codes}
    args = model, "2026-12-18", codes, matrix, strong
    assert flow_score.select(*args, .5, names)["pick"] is None
    strong[:] = False
    assert flow_score.select(*args, .6, names)["pick"] is None
    strong[:] = True
    monkeypatch.setattr(flow_score, "predictions", lambda models, x: scores)
    result = flow_score.select(*args, .6, names)
    assert result["eligible"] == 4 and result["pick"]["code"] == "600002"
    names["600002"] = "退市测试"
    assert flow_score.select(*args, .6, names)["pick"] is None
    scores[:, 1] = -.1
    assert flow_score.select(*args, .6, names)["eligible"] == 0
