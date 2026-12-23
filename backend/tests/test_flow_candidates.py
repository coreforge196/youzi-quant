"""在临时日线库验证量价候选，禁用真实调度与外部行情。"""
import datetime as dt
import hashlib
import json
import os
from types import SimpleNamespace

import lightgbm as lgb
import numpy as np
import pytest
from fastapi.testclient import TestClient

from youzi_quant.api import routes
from youzi_quant.main import create_app
from youzi_quant.repositories import active_desks
from youzi_quant.screening import quotes
from youzi_quant.services import fill_strategy, flow_score, strength_preview
from youzi_quant.services.flow_features import CORE, FLOW

DAY = "2026-12-18"
URL = "/api/v1/flow/candidates"


def test_historical_holdouts_only_apply_to_frozen_period():
    model = {"exclude": ["002467", "600719", "600001"]}
    assert flow_score.exclusions(model, "2026-12-17") == model["exclude"]
    assert flow_score.exclusions(model, DAY) == ["600001"]
    assert len(model["exclude"]) == 3


@pytest.fixture
def pool(tmp_path, monkeypatch):
    """只替换特征与模型输入，复用真实排名、校验、账户报价与快照库。"""
    client = TestClient(create_app(tmp_path))
    service = client.app.state.lab.flow
    market = service.desk.store.market
    package = tmp_path / "flow-2026Q4.json"
    package.write_bytes(b"fixture")
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    monkeypatch.setattr(fill_strategy, "START", "2027-01-01")  # 冻结原版测试环境
    monkeypatch.setattr(flow_score, "DIGESTS", {"2026Q4": digest})
    codes = np.array([f"60000{i}" for i in range(1, 8)])
    names = {str(c): f"样本{i}" for i, c in enumerate(codes)}
    market.prepare([DAY])
    market.publish(dict(day=DAY, ready=True), [
        (DAY, str(c), names[c], "2010-01-01", 5., 5.2, 4.9, 5., 5., 10000, 50000, 1, 0)
        for c in codes
    ], [])
    clock = dt.datetime(2026, 12, 21, 9, 30, tzinfo=quotes.CN)
    model = dict(quarter="2026Q4", trained_through="2026-09-30", anchor="2026-09-24", models=[], exclude=[])
    close = np.tile(np.arange(400, 520, 5)[:, None], (1, len(codes)))
    close[:, 5:] = 500
    low = close - 2
    low[-1, 1] = close[-1, 1] - 1
    bars = dict(close=close, high=close + 1, low=low, prev=np.vstack((close[0], close[:-1])),
                amount=np.full(close.shape, 1e8), valid=np.ones(close.shape, dtype=bool))
    raw = bars, {"length": np.array([60, 60, 60, 60, 60, 60, 22])}, codes, np.array([1, 1, 1, 1, 0, 1, 1])
    matrix = np.zeros((len(codes), len(CORE + FLOW)), dtype=np.float32)
    matrix[:, CORE.index("industry")] = [.65, .65, .65, .50, np.nan, .65, .65]
    matrix[:, CORE.index("price")] = 5.
    matrix[:, CORE.index("change")] = .012
    matrix[1, CORE.index("r5")] = -.013
    matrix[:, CORE.index("multiple")] = .85
    matrix[:, CORE.index("dry")] = .90
    matrix[:, CORE.index("amount")] = np.arange(len(codes))
    strong = np.array([True, True, True, True, True, False, False])
    values = np.array([[.2, .03, .1, .3], [.2, .02, .2, .7], [.1, 0., .1, .8]])
    data = SimpleNamespace(client=client, service=service, names=names, matrix=matrix, strong=strong,
                           breadth=.50, digest=digest, clock=clock, package=package, predictions=[])
    monkeypatch.setattr(routes, "dt", SimpleNamespace(datetime=SimpleNamespace(now=lambda _: data.clock)))
    monkeypatch.setattr(flow_score, "prepare", lambda *args: (model, names, raw))

    def features(*args):
        matrix[:, CORE.index("breadth")] = data.breadth
        return codes, matrix, strong, data.breadth

    def predict(models, x):
        data.predictions.append(x.copy())
        return values[x[:, CORE.index("amount")].astype(int)]

    monkeypatch.setattr(flow_score, "features", features)
    monkeypatch.setattr(flow_score, "predictions", predict)
    return data


@pytest.mark.parametrize("unavailable", [False, True])
def test_paused_review_never_promotes_or_changes_frozen_rank(pool, monkeypatch, unavailable):
    """大盘不足三成只试算行业和趋势交集，试算失败不能影响正式信号。"""
    monkeypatch.setattr(fill_strategy, "START", DAY)
    monkeypatch.setattr(fill_strategy, "load", lambda *_: {"through": "2026-09-30"})
    pool.breadth = .23
    pool.matrix[1, CORE.index("industry")] = .60
    calls = []

    def review(pack, day, x):
        calls.append(x[:, CORE.index("amount")].tolist())
        if unavailable:
            raise ValueError("试算失败")
        return np.array([.1, -.2]), [None, None]

    monkeypatch.setattr(fill_strategy, "weak_scores", review)
    signal = pool.service.latest(pool.clock)
    assert signal["eligible"] == 0 and signal["pick"] is None and signal["ranking"] == []
    assert calls == []
    frozen = pool.service.history.snapshots()
    board = pool.client.get(URL).json()
    assert board["ready"] and board["sector_paused"] and board["sector_floor"] == .65
    assert calls == [[0, 2]]
    rows = board["items"]
    paused = [row for row in rows if row["sector_stage"] == "paused"]
    assert [row["code"] for row in paused] == ["600001", "600003"]
    assert all(row["state"] == "watch" and "主板上涨不足" in row["reason"] for row in paused)
    assert [row["review_positive"] for row in paused] == ([None, None] if unavailable else [True, False])
    assert rows[1]["sector_stage"] == "outside" and "低于补位要求" in rows[1]["reason"]
    assert all(row["rank"] is row["score"] is row["growth"] is row["attribution"] is None for row in rows)
    assert all("review_features" not in row and "daily_features" not in row for row in rows)
    assert pool.service.history.snapshots() == frozen and pool.service.latest(pool.clock) == signal


def test_weak_watch_can_relax_sector_without_entering_the_account(pool, monkeypatch):
    """行业仅过半的收强股单独复核，观察排序和正式排名彼此隔离。"""
    monkeypatch.setattr(fill_strategy, "START", DAY)
    monkeypatch.setattr(fill_strategy, "load", lambda *_: {"through": "2026-09-30"})
    monkeypatch.setattr(fill_strategy, "weak_scores", lambda *_: (np.array([-.1, .1, .1]), [None] * 3))
    pool.breadth = .23
    pool.matrix[1, CORE.index("industry")] = .60
    pool.matrix[:, CORE.index("location")] = .75
    pool.matrix[:, CORE.index("up_amount_share")] = .55
    result = pool.service.candidates(pool.clock)
    assert result.ready and result.sector_paused
    observed = [row for row in result.items if row.weak_watch]
    assert [row.weak_watch.position for row in observed] == [3, 2, 1]
    assert [row.review_positive for row in observed] == [False, True, True]
    assert observed[1].sector_stage == "outside" and "低于补位要求" in observed[1].reason
    assert all(row.rank is None and row.score is None and row.state != "eligible" for row in observed)
    signal = pool.service.latest(pool.clock)
    assert signal["pick"] is None and signal["ranking"] == []


def test_fill_strategy_scores_week_and_month_before_prior_growth_filter(pool,monkeypatch):
    """原增长不为正仍可进入补位评估。按周月共识选首名。"""
    monkeypatch.setattr(fill_strategy,"START",DAY)
    monkeypatch.setattr(fill_strategy,"load",lambda *_:{"through":"2026-09-30"})
    monkeypatch.setattr(fill_strategy,"weak_scores",lambda *_:(np.array([.1,-.2,.4]),[None]*3))
    pool.breadth=.40
    assert pool.service.history.snapshots()==[]
    board=pool.service.candidates(pool.clock)
    assert not any(item.weak_watch for item in board.items)
    assert board.ready and board.items[0].code=="600003" and board.items[0].rank==1
    assert not pool.service.history.snapshots()
    saved=pool.service.latest(pool.clock)
    assert saved["pick"]["code"]==board.items[0].code and saved["eligible"]==2
    assert saved["branch"]=="sector" and saved["strategy"]=="fill"
    assert saved["pick"]["score"]==saved["pick"]["growth"]==.4
    assert pool.service.candidates(pool.clock).ready


def test_market_blocked_scores_only_confirmed_stocks_and_never_freezes(pool):
    response = pool.client.get(URL)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["ready"] and data["day"] == DAY and "空仓" in data["reason"]
    rows = data["items"]
    assert len(rows) == 7 and [r["code"] for r in rows[:2]] == ["600002", "600001"]
    assert [r["state"] for r in rows] == ["watch", "watch"] + ["filtered"] * 5
    assert rows[0]["rank"] == 1 and rows[0]["growth"] == .02 and rows[0]["score"] == .7
    assert rows[0]["change"] == pytest.approx(.012) and rows[0]["sector"] == pytest.approx(.65)
    assert rows[0]["reason"] == "近五日 -1.30%，当日量为前五日均量的 0.85 倍"
    assert not rows[0]["strength"]["matched"] and rows[0]["strength"]["industry_size"] == 6
    assert rows[0]["strength"]["industry_rank"] == 1
    assert all(r["strength"]["public_buy_days"] is None for r in rows)
    assert "近20日强势日不足2次" in rows[0]["strength"]["failed"]
    assert rows[4]["strength"]["industry_rank"] is None
    assert rows[0]["patterns"]["width"] == .02
    assert rows[0]["patterns"]["previous_min"] == .03
    assert rows[0]["patterns"]["prior_close"] == 5.1
    assert rows[0]["patterns"]["ma10"] == 4.925
    assert rows[0]["patterns"]["matched"] == ["nr7", "contraction"]
    assert "nr7" not in rows[1]["patterns"]["matched"]
    assert rows[0]["checks"] == [True] * 4
    assert rows[0]["change5"] == pytest.approx(-.013)
    assert rows[0]["multiple"] == pytest.approx(.85)
    assert rows[5]["checks"] == [False, False, False, True]
    assert rows[6]["checks"] is None
    assert rows[1]["reason"] != rows[0]["reason"]
    assert data["omitted"] == 0
    assert rows[2]["growth"] == 0 and rows[2]["rank"] is None and "净增长" in rows[2]["reason"]
    assert rows[3]["score"] is None and "未过半" in rows[3]["reason"]
    assert rows[4]["sector"] is None and "缺少行业" in rows[4]["reason"]
    assert not rows[5]["trend"] and "三项" in rows[5]["reason"]
    assert "不足 24 日" in rows[6]["reason"]
    inputs, = pool.predictions
    np.testing.assert_equal(inputs[:, CORE.index("breadth")], [.50] * 3)
    assert pool.client.get(URL).json() == data and len(pool.predictions) == 1
    assert pool.service.history.snapshots() == []
    assert pool.client.get("/api/v1/flow").json()["pick"] is None


def test_public_days_require_all_twenty_files_and_never_alter_rank_or_freeze(pool, monkeypatch):
    """仅当前查看时的旁证。任何一天异常都撤回天数，不把资料缺失算成零。"""
    monkeypatch.setattr(active_desks, "download", lambda *_: pytest.fail("明细禁止下载榜单"))
    monkeypatch.setattr(active_desks, "collect", lambda *_: pytest.fail("明细禁止写入榜单"))
    last = dt.date.fromisoformat(DAY)
    dates = [last - dt.timedelta(days=i) for i in reversed(range(28))]
    days = [d.isoformat() for d in dates if d.weekday() < 5]
    market = pool.service.desk.store.market
    market.prepare(days[:-1])
    for day in days[:-1]:
        market.publish(dict(day=day, ready=True), [], [])
    folder = pool.service.root / "cache" / "public-buy"
    folder.mkdir(parents=True)
    written = (pool.clock - dt.timedelta(hours=3)).timestamp()

    def save(day, body, stamp=written):
        path = folder / f"{day}.json"
        path.write_text(body, encoding="utf-8")
        os.utime(path, (stamp, stamp))
        return path

    def daily(day):
        base = dict(TRADE_DATE=day, SECURITY_CODE="600002", OPERATEDEPT_CODE="1",
                    OPERATEDEPT_NAME="示例营业部", EXPLANATION="日换手率", BUY=1e5)
        rows = [dict(base, SECURITY_CODE=code) for code in ("600002", "600003", "600004")]
        rows += [dict(base, SECURITY_CODE="600001", EXPLANATION="连续三个交易日"),
                 dict(base, SECURITY_CODE="600001", OPERATEDEPT_NAME="机构专用"), base]
        return rows

    for day in days[:-1]:
        save(day, json.dumps(daily(day)))
    unknown = pool.client.get(URL).json()
    assert unknown["ready"] and all(item["strength"]["public_buy_days"] is None for item in unknown["items"])
    latest = save(DAY, json.dumps(daily(DAY)))
    # 不能读取信号日之后的记录，也不能因原明细缓存命中而忽视刚补齐的榜单。
    save("2026-12-21", "[]")
    before = {file.name: file.read_bytes() for file in folder.iterdir()}
    complete = pool.client.get(URL).json()
    rows = complete["items"]
    assert rows[0]["code"] == "600002" and rows[0]["strength"]["public_buy_days"] == 20
    assert rows[1]["code"] == "600001" and rows[1]["strength"]["public_buy_days"] == 0
    for item in rows:
        item["strength"]["public_buy_days"] = None
    assert complete == unknown
    assert {file.name: file.read_bytes() for file in folder.iterdir()} == before

    for body in ("{", "[]", json.dumps(daily(days[0])), json.dumps([dict(daily(DAY)[0], BUY="无效")]),
                 json.dumps([dict(daily(DAY)[0], BUY=float("nan"))])):
        save(DAY, body)
        assert pool.client.get(URL).json() == unknown
    # 截至本次请求还未写入的文件不得用于提前展示。
    save(DAY, json.dumps(daily(DAY)), pool.clock.timestamp() + 1)
    assert pool.client.get(URL).json() == unknown
    latest.unlink()
    assert pool.client.get(URL).json() == unknown
    assert len(pool.predictions) == 1
    assert pool.service.history.snapshots() == []


def test_all_eligible_share_original_winner_and_scores(pool):
    pool.breadth = .6
    original = pool.client.get("/api/v1/flow").json()
    before = [tuple(row) for row in pool.service.history.snapshots()]
    rows = pool.client.get(URL).json()["items"]
    passed = [row for row in rows if row["state"] == "eligible"]
    assert len(passed) == original["eligible"] == 2
    assert [row["rank"] for row in passed] == [1, 2]
    for key in ("code", "name", "price", "score", "growth"):
        assert passed[0][key] == original["pick"][key]
    assert [tuple(row) for row in pool.service.history.snapshots()] == before


def test_filtered_kept_but_risk_delisted_and_funds_never_shown(pool):
    pool.strong[:] = False
    pool.names.update({"600001": "＊ＳＴ样本", "600002": "样本退", "600003": "样本基金", "600004": "样本ETF"})
    del pool.names["600005"]
    result = pool.client.get(URL).json()
    assert result["omitted"] == 5
    rows = result["items"]
    assert [r["code"] for r in rows] == ["600006", "600007"]
    assert all(r["state"] == "filtered" and r["rank"] is None for r in rows)
    assert pool.predictions == []


def test_cached_candidates_reject_frozen_conflict_stale_day_and_wrong_digest(pool):
    assert pool.client.get(URL).json()["ready"]
    pool.service.history.clock = lambda: pool.clock
    pool.service.history.freeze(dict(day=DAY, reason="同日存在不同版本"), pool.digest)
    conflict = pool.client.get(URL).json()
    assert not conflict["ready"] and not conflict["items"] and "首次记录不一致" in conflict["reason"]
    pool.package.write_bytes(b"changed")
    assert "指纹" in pool.client.get(URL).json()["reason"]
    pool.clock += dt.timedelta(days=1)
    stale = pool.client.get(URL).json()
    assert not stale["ready"] and stale["day"] == DAY and not stale["items"] and "仅核验至" in stale["reason"]


def test_no_market_data_cannot_return_candidates(tmp_path):
    data = TestClient(create_app(tmp_path)).get(URL).json()
    assert not data["ready"] and data["day"] is None and not data["items"]


def test_strength_preview_is_read_only_and_not_a_copy_of_flow_rank(pool, monkeypatch):
    """用真实小树验证观察分、同分规则、特征归因与模型隔离。"""
    url = "/api/v1/flow/strength"
    before = pool.client.get(URL).json()
    assert not pool.client.get(url).json()["ready"]
    x = np.zeros((60, 38))
    x[:30, 34] = 1
    x[30:, 34] = 3
    tree = lgb.train(dict(objective="regression", num_threads=1, verbosity=-1),
                     lgb.Dataset(x, label=x[:, 34], feature_name=list(strength_preview.FIELDS)),
                     num_boost_round=3)
    pack = dict(quarter="2026Q4", revision="strength-rank-60", start="2026-10-01",
                trained_through="2026-09-30", samples=60, model=tree.model_to_string())
    path = pool.package.with_name("strength-2026Q4.json")

    def install():
        path.write_text(json.dumps(pack), encoding="utf-8")
        monkeypatch.setattr(strength_preview, "PACKAGES", {"2026Q4": hashlib.sha256(path.read_bytes()).hexdigest()})

    install()
    assert not pool.client.get(url).json()["items"]
    measure = flow_score.flow_strength.measure

    def strength(bars, sectors, indices):
        return [dict(row, matched=True, failed=[], burst_days=3 if i == 0 else 1,
                     industry_size=12, industry_rank=2) for i, row in enumerate(measure(bars, sectors, indices))]

    monkeypatch.setattr(flow_score.flow_strength, "measure", strength)
    response = pool.client.get(url)
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["ready"] and data["breadth"] == .5 and data["strong"] == 7
    assert len(data["items"]) == 2 and "空仓" in data["reason"]
    top, other = data["items"]
    assert top["rank"] == 1 and top["flow_rank"] == 2 and top["score"] > other["score"]
    assert top["code"] == "600001" and other["code"] == "600002"
    attr = top["attribution"]
    assert len(attr["factors"]) == 38 and attr["factors"][0]["name"] == "近十五日放量强势日"
    assert abs(attr["base"] + sum(r["contribution"] for r in attr["factors"]) - top["score"]) < 1e-8
    assert pool.client.get(URL).json() == before
    pool.breadth = .65
    assert pool.client.get(url).json()["items"][0]["flow_rank"] == 2
    path.write_bytes(b"changed")
    broken = pool.client.get(url).json()
    assert not broken["ready"] and not broken["items"] and "校验失败" in broken["reason"]
    pack["trained_through"] = "2026-10-01"
    install()
    assert "时界" in pool.client.get(url).json()["reason"]
    assert pool.service.history.snapshots() == []
