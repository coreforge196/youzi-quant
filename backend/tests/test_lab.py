"""冻结 R 样例对照、接口、归档边界与后续表现回归。"""
import datetime as dt
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.config import SAMPLE as EXAMPLE
from youzi_quant.services.lab import evaluate, follow, quotes

HEADERS = {"X-Lab": "local"}


@pytest.mark.skipif(not EXAMPLE.exists(), reason="未安装本地 R 样例")
def test_snapshot() -> None:
    """样例缺少开高低和成交量，只核对真实存在的字段。"""
    pack = json.loads((EXAMPLE / "snapshot.json").read_text("utf8"))
    expected = json.loads((EXAMPLE / "summary.json").read_text("utf8"))
    assert evaluate(pack) == dict(expected, missing=[])
    for bars in pack["bars"].values():
        bars["2026-12-16"] = [1, 2, 3]
    assert evaluate(pack) == dict(expected, missing=[])


def test_quote_fields(monkeypatch) -> None:
    """使用公开接口实际返回的一条未复权记录。"""
    day = "2026-12-15"
    row = [day, "8.18", "8.28", "-0.10", "-1.19%", "7.87", "8.35", "420833", "34093.59"]
    monkeypatch.setattr(quotes, "get", lambda url: [
        {"code":"cn_605366", "status":0, "hq":[row]}])
    date = quotes.dt.date.fromisoformat(day)
    assert quotes.history("cn_605366", date, 5, detailed=True)[day] == [
        828, 838, 34093.59, 818, 835, 787, 420833]
    row[5] = "8.99"
    with pytest.raises(ValueError):
        quotes.history("cn_605366", date, 5, detailed=True)


def test_follow() -> None:
    calendar = list("abcdefg")
    records = [{"date":"a", "picks":[{"code":"001234"}]}]
    bars = {"001234": {d:[101,100,10] for d in calendar}}
    moves = follow(records, calendar, bars)
    assert [m[2] for m in moves] == [1,3,5]
    assert moves[-1][3] == pytest.approx(100*(1.01**5-1))
    del bars["001234"]["c"]
    assert follow(records, calendar, bars) == moves[:1]
    assert follow(records, calendar[:1], bars) == []


@pytest.mark.skipif(not EXAMPLE.exists(), reason="未安装本地 R 样例")
def test_api(tmp_path: Path, monkeypatch) -> None:
    app = create_app(tmp_path)
    client = TestClient(app)
    lab = app.state.lab
    base = "/api/v1/"
    assert client.get(base+"records").json()[0]["id"] == "example"
    assert client.get(base+"chart/example/605366").json()[-1] == ["2026-12-15", 8.28]
    assert client.post(base+"jobs/collect").status_code == 422
    with lab.lock:
        assert client.post(base+"jobs/select", headers=HEADERS).status_code == 409
    assert client.get(base+"chart/example/bad").status_code == 422

    # 仅在临时测试库构造单股边界夹具，使用原快照实际收盘、昨收和金额。
    pack = json.loads((EXAMPLE / "snapshot.json").read_text("utf8"))
    code = "605366"
    pack["bars"] = {code: {d:[p,pc,amt,p,p,p,1] for d,(p,pc,amt) in pack["bars"][code].items()}}
    pack["pools"] = {d: {code:pool[code]} if code in pool else {} for d,pool in pack["pools"].items()}
    monkeypatch.setattr(quotes, "cutoff", lambda now: quotes.dt.date(2026,12,15))
    monkeypatch.setattr(quotes, "trading", lambda end: pack["days"])
    monkeypatch.setattr(quotes, "check_dates", lambda days,end: None)
    monkeypatch.setattr(quotes, "collect", lambda *args,**kwargs: pack)
    monkeypatch.setattr(quotes, "confirm", lambda codes,day: pack["names"])
    for kind in ["collect", "select", "collect", "select"]:
        assert client.post(base+"jobs/"+kind, headers=HEADERS).status_code == 202
        assert client.get(base+"status").json()["jobs"][0]["state"] == "success"
    history = client.get(base+"records").json()
    assert len(history) == 1
    row = history[0]
    assert row["picks"][0]["code"] == code
    assert row["picks"][0]["moves"] == [None,None,None]
    chart = client.get(base+"chart/"+row["id"]+"/"+code).json()
    assert len(chart) == len(pack["bars"][code])
    assert chart[-1][0] == row["date"]
    from io import BytesIO
    from zipfile import ZipFile
    assert code in client.get(base+"report").text
    bundle = client.get(base+"report?download=true")
    with ZipFile(BytesIO(bundle.content)) as archive:
        assert set(archive.namelist()) == {"report.html", "summary.json", "candidates.csv", "excluded.csv"}
        assert json.loads(archive.read("summary.json"))["picks"][0]["code"] == code
    # 收盘日已归档，自动检查不重复运行。
    lab.check_daily(dt.datetime(2026,12,15,18,30,tzinfo=quotes.CN))
    assert len(lab.repo.status()["jobs"]) == 4
    assert not lab.lock.locked()

    monkeypatch.setattr(quotes, "confirm", lambda codes,day: {})
    client.post(base+"jobs/collect", headers=HEADERS)
    restored = TestClient(create_app(tmp_path))
    assert restored.get(base+"status").json()["jobs"][0]["state"] == "failed"
    assert restored.get(base+"records").json() == history

    # 下一交易日必须先更新，失败不能重算昨日并宣称成功。
    monkeypatch.setattr(quotes, "cutoff", lambda now: dt.date(2026,12,16))
    restored.post(base+"jobs/select", headers=HEADERS)
    assert restored.get(base+"status").json()["jobs"][0]["state"] == "failed"
    assert restored.get(base+"records").json() == history


def test_schedule(tmp_path, monkeypatch) -> None:
    """18:30 前不提前执行，互斥、重试间隔和重启补查可核对。"""
    lab = create_app(tmp_path).state.lab
    start = dt.datetime(2026,12,16,18,30,tzinfo=quotes.CN)
    attempts = []

    def unavailable(end):
        attempts.append(end)
        raise ValueError("未更新")

    monkeypatch.setattr(quotes, "trading", unavailable)
    lab.check_daily(start - dt.timedelta(minutes=1))
    with lab.lock:
        lab.check_daily(start)
    assert attempts == []
    lab.check_daily(start)
    lab.check_daily(start + dt.timedelta(minutes=59))
    assert attempts == [start.date()]
    lab.check_daily(start + dt.timedelta(hours=1))
    assert attempts == [start.date()] * 2
    lab.check_daily(start + dt.timedelta(hours=14))
    assert attempts == [start.date()] * 3
    assert not lab.lock.locked()


def test_archive(tmp_path) -> None:
    from youzi_quant.repositories.archive import INPUTS
    if not (INPUTS / "signals.csv.gz").exists():
        pytest.skip("未安装原研究切片")
    client = TestClient(create_app(tmp_path))
    records = []
    for year in range(2021,2027):
        result = client.get("/api/v1/archive", params={"year":year}).json()
        records.extend(result["rows"])
    assert len(records) == 4148
    assert len({r["date"] for r in records}) == 1387
    assert len({(r["date"],r["code"]) for r in records}) == len(records)
    assert all(len(r["code"]) == 6 and 1 <= r["rank"] <= 3 for r in records)
    last = result["rows"][0]
    assert last["date"] == "2026-09-24"
    assert last["moves"] == [None] * 3
    assert client.get("/api/v1/archive?code=1").status_code == 422
    assert client.get("/api/v1/archive?year=2020").json()["rows"] == []


def test_source_only(tmp_path, monkeypatch) -> None:
    """公开源码不带私有数据时仍能启动。"""
    from youzi_quant import main
    monkeypatch.setattr(main, "INPUTS", tmp_path / "no-inputs")
    monkeypatch.setattr(main, "SAMPLE", tmp_path / "web")
    client = TestClient(create_app(tmp_path))
    assert client.get("/api/v1/archive").json()["total"] == 0
    assert client.get("/api/v1/records").json() == []
    assert client.get("/api/v1/status").json()["latest"] is None
    assert client.get("/openapi.json").json()["info"]["title"] == "YouziQuant"
    assert client.get("/api/v1/coverage").json() == {"full":False, "downloaded":0}
    assert client.get("/api/v1/archive/600127/2026-09-24").status_code == 404


def test_download_integrity(tmp_path, monkeypatch) -> None:
    """不完整或错误文件绝不作为可用历史库发布。"""
    import hashlib
    from youzi_quant.services import download_history as source
    monkeypatch.setattr(source, "CHUNK", 4)
    monkeypatch.setattr(source, "SIZE", 7)
    monkeypatch.setattr(source, "SHA256", hashlib.sha256(b"1234567").hexdigest())
    parts = tmp_path / "parts"
    parts.mkdir()
    (parts / "0000.bin").write_bytes(b"1234")
    (parts / "0001.bin").write_bytes(b"568")
    with pytest.raises(ValueError):
        source.download(tmp_path)
    dest = tmp_path / "ashare_pit.duckdb"
    assert not dest.exists()
    (parts / "0001.bin").write_bytes(b"567")
    source.download(tmp_path)
    assert dest.read_bytes() == b"1234567"
    source.download(tmp_path)


def test_historical_chart() -> None:
    """对安装的真实历史库验证信号日收盘、成交量以及时间边界。"""
    from youzi_quant.repositories.archive import chart, coverage
    from youzi_quant.config import ROOT
    market = ROOT / "data/ashare_pit.duckdb"
    if not market.is_file():
        pytest.skip("尚未安装完整历史日线")
    summary = coverage(market)
    assert summary["bars"] > 14000000
    day = dt.date(2026,9,24)
    rows = chart(market, "600127", day)
    assert rows[-1][0] == day
    assert float(rows[-1][1]) == pytest.approx(16.49)
    assert all(d <= day and low <= min(o,c) <= max(o,c) <= high and v > 0
               for d,c,o,high,low,v,_ in rows)
