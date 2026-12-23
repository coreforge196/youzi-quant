"""冻结评分必须拒绝不连续的日期、跨季标签和来源变动。"""
import importlib

import numpy as np
import pytest
from youzi_quant.config import ROOT


@pytest.fixture
def forward(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    return importlib.import_module("forward_speed")


def test_frozen_increment_survives_new_publications(forward, tmp_path, monkeypatch):
    import hashlib

    assert forward.prior_increment(tmp_path) == tmp_path / "increment" / "daily.sqlite"
    prior = tmp_path / "forward-speed" / f"prior-{forward.END}.sqlite"
    prior.parent.mkdir()
    prior.write_bytes(b"frozen")
    monkeypatch.setattr(forward, "PRIOR_HASH", hashlib.sha256(prior.read_bytes()).hexdigest())
    assert forward.prior_increment(tmp_path) == prior
    prior.write_bytes(b"changed")
    with pytest.raises(ValueError, match="指纹"):
        forward.prior_increment(tmp_path)


def test_frozen_quarter(forward):
    fold = {"start": "2026-10-01", "last": "2026-09-30"}
    forward.check_dates(fold, "2026-12-18")
    for day in ("2026-12-17", "2026-12-21", "2027-01-04"):
        with pytest.raises(ValueError, match="冻结边界"):
            forward.check_dates(fold, day)
    for invalid in (dict(fold, last="2026-10-01"), dict(fold, start="2026-07-01", last="2026-06-30")):
        with pytest.raises(ValueError, match="冻结边界"):
            forward.check_dates(invalid, "2026-12-18")


def test_unverified_or_stale_snapshot(forward, tmp_path):
    audit = {"ready": True, "day": forward.DAY}
    raw = {"days": np.array([forward.END, forward.DAY])}
    with pytest.raises(ValueError, match="未通过核验"):
        forward.score(raw, dict(audit, ready=False), tmp_path)
    for days in ([forward.END], [forward.DAY, forward.END, forward.DAY], [forward.END, "2026-12-21"]):
        with pytest.raises(ValueError, match="未通过核验"):
            forward.score({"days": np.array(days)}, audit, tmp_path)
    (tmp_path / forward.FILE).write_bytes(b"invalid")
    with pytest.raises(ValueError, match="模型摘要不符"):
        forward.score(raw, audit, tmp_path)
