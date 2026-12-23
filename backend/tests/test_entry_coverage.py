"""不同首名的历史覆盖不能重复计算共识，不能提前读取退出结果。"""
from youzi_quant.config import ROOT


def test_consensus_overlap_and_unmatured_are_not_model_specific(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    from entry_coverage import coverage

    signal = dict(day="2024-01-03", code="600001", bucket=0, quarter="2024-01-01",
                  models=["flow"], retained=True, exit=None)
    old = dict(signal, day="2023-12-01", quarter="2023-10-01", exit="2023-12-08")
    other = dict(old, models=["wide"])
    history = [old, dict(old, models=["flow", "wide"]), dict(other, retained=False),
               dict(other, exit="2024-01-01"), signal]
    row, = coverage(history, "2024-01-01")
    assert row["events"] == 2 and row["second"] == 0
    row, = coverage(history + [other], "2024-01-01")
    assert row["events"] == 3 and row["second"] == 1


def test_group_evidence_excludes_the_current_stock(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    from entry_coverage import coverage

    signal = dict(day="2024-01-03", code="600000", bucket=2, quarter="2024-01-01",
                  models=["flow"], retained=True, exit=None)
    old = dict(signal, day="2023-12-01", quarter="2023-10-01", exit="2023-12-07")
    history = [dict(old, code=f"600{i % 30:03}", models=[key])
               for key in ("wide", "growth") for i in range(120)]
    row, = coverage(history + [signal], "2024-01-01")
    assert not row["supported"]
    row, = coverage(history + [dict(signal, code="600111")], "2024-01-01")
    assert row["supported"]
