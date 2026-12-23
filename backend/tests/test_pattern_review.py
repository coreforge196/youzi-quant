"""检查脱敏回放摘要的版本、覆盖和输出字段。"""
import json

from fastapi.testclient import TestClient

from youzi_quant.main import create_app
from youzi_quant.repositories import pattern_review

URL = "/api/v1/flow/pattern-review"


def test_published_summary_is_isolated_and_does_not_write_signals(tmp_path, monkeypatch):
    path = tmp_path / "published.json"
    monkeypatch.setattr(pattern_review, "REPORT", path)
    client = TestClient(create_app(tmp_path))
    assert client.get(URL).json() is None
    metrics = dict(total=1.4, stress=.1, trimmed=-.1, drawdown=-3.2, win=51., closed=10,
                   signals=15, candidates=30, internal="内部信息")
    data = dict(revision="community-44", end="2026-12-17", segments={
        year: {key: dict(metrics) for key in ("flow", "nr7", "contraction", "pullback")}
        for year in ("2017", "2024")
    })
    path.write_text(json.dumps(data), encoding="utf-8")
    published = client.get(URL).json()
    assert published["segments"]["2017"]["nr7"]["drawdown"] == -3.2
    assert published["latest_year"] is None and published["strength"] is None
    assert "internal" not in published["segments"]["2024"]["flow"]
    data["segments"]["2017"]["nr7"]["signals"] = 2
    path.write_text(json.dumps(data), encoding="utf-8")
    assert client.get(URL).json() is None
    path.write_bytes(b"missing")
    assert client.get(URL).json() is None
    assert client.app.state.lab.flow.history.snapshots() == []


def test_strength_report_is_pinned_separate_and_limited_to_account_fields(tmp_path, monkeypatch):
    """强势对照单独核验，旧报告、模拟账户及首名记录不受新文件损坏影响。"""
    base = tmp_path / "community_44.json"
    path = tmp_path / "strength_rank_60.json"
    original = json.loads(pattern_review.REPORT.read_bytes())
    payload = pattern_review.REPORT.with_name(path.name).read_bytes().replace(b"\r\n", b"\n")
    source = json.loads(payload)
    base.write_text(json.dumps(dict(original, strength=source["segments"])), encoding="utf-8")
    monkeypatch.setattr(pattern_review, "REPORT", base)
    client = TestClient(create_app(tmp_path))
    reference = client.get(URL).json()
    assert reference["strength"] is None and reference["segments"] and not path.exists()
    path.write_bytes(payload)
    published = client.get(URL).json()
    groups = published["strength"]
    assert set(groups) == {"2019", "2024", "2026"}
    fields = {"total", "stress", "trimmed", "win", "drawdown", "closed", "remaining",
              "accelerated", "hits", "months", "realized", "floating", "trimmed_realized",
              "trimmed_floating", "top3"}
    learned = groups["2026"]["learned"]
    assert (learned["realized"], learned["floating"]) == (33724.37, 7010.03)
    assert (learned["trimmed_realized"], learned["trimmed_floating"]) == (-3364.47, 3472.26)
    for year, rows in groups.items():
        assert set(rows) == {"base", "strong", "learned"}
        for key, row in rows.items():
            assert row == {field: source["segments"][year][key][field] for field in fields}
    assert groups["2026"]["learned"]["total"] == 101.836
    assert groups["2026"]["learned"]["remaining"] == 1
    assert groups["2026"]["learned"]["closed"] == 20
    assert path.read_bytes() == payload
    path.write_bytes(payload.replace(b"\n", b"\r\n"))
    assert client.get(URL).json() == published
    # 即使字段类型、区间和日期仍正确，只要一项收益遭修改也拒绝发布。
    changed = payload.replace(b"101.836", b"101.835")
    assert changed != payload
    for broken in (changed, b"{}", b"not-json"):
        path.write_bytes(broken)
        assert client.get(URL).json() == reference
    assert client.app.state.lab.flow.history.snapshots() == []


def test_latest_year_requires_separate_matching_summary_and_fails_independently(tmp_path, monkeypatch):
    """仅发布同级年度汇总。年度文件异常时两段对照仍可访问。"""
    comparison = tmp_path / "community_44.json"
    annual = tmp_path / "loss_46.json"
    monkeypatch.setattr(pattern_review, "REPORT", comparison)
    client = TestClient(create_app(tmp_path))
    metrics = dict(total=45., stress=35., trimmed=15., drawdown=-12., win=50., closed=20,
                   signals=50, candidates=900)
    source = dict(revision="community-44", end="2026-12-17", annual={"2026": {"flow": 3.}},
                  latest_year={"year": "2026", "total": 999.}, segments={
                      year: {key: metrics for key in ("flow", "nr7", "contraction", "pullback")}
                      for year in ("2017", "2024")
                  })
    comparison.write_text(json.dumps(source), encoding="utf-8")
    reference = client.get(URL).json()
    assert reference["latest_year"] is None and not annual.exists()

    trades = dict(win=50., closed=18, payoff=1.1, top3_share=52., net=1200., internal="不发布",
                  streak=dict(count=3, loss=3600.))
    row = dict(total=3., stress=-1., trimmed=-12., fees=900., floating=0.,
               drawdown=dict(percent=-18., internal="仅内部使用"), trades=trades)
    summary = dict(revision="flow-loss-46", end="2026-12-17", segments={"2026": row, "2024": {"total": 45.}})
    annual.write_text(json.dumps(summary), encoding="utf-8")
    before = comparison.read_bytes(), annual.read_bytes()
    published = client.get(URL).json()
    assert published["latest_year"] == dict(
        year="2026", total=3., stress=-1., trimmed=-12., drawdown=-18., win=50., closed=18,
        payoff=1.1, fees=900., top3_share=52., streak=3, streak_loss=3600.,
    )
    assert published["segments"] == reference["segments"]
    assert (comparison.read_bytes(), annual.read_bytes()) == before

    for invalid in (
        dict(summary, revision="other"), dict(summary, end="2026-12-16"),
        dict(summary, segments={}), dict(summary, segments={"2026": []}),
        dict(summary, segments={"2026": row, "2024": {"total": 5.}}),
        dict(summary, segments={"2026": dict(row, total=45.)}),
        dict(summary, segments={"2026": dict(row, fees=float("nan"))}),
        dict(summary, segments={"2026": dict(row, trades=dict(trades, closed=2))}),
        dict(summary, segments={"2026": dict(row, trades=dict(trades, net=500.))}),
        dict(summary, segments={"2026": dict(row, trades=dict(trades, win=101.))}),
    ):
        annual.write_text(json.dumps(invalid), encoding="utf-8")
        assert client.get(URL).json() == reference
    annual.write_bytes(b"invalid")
    assert client.get(URL).json() == reference

    annual.write_text(json.dumps(summary), encoding="utf-8")
    for unrelated in ({}, {"2026": {"flow": 45.}}, {"2026": {"flow": "3.0"}}):
        comparison.write_text(json.dumps(dict(source, annual=unrelated)), encoding="utf-8")
        assert client.get(URL).json() == reference
    assert client.app.state.lab.flow.history.snapshots() == []
