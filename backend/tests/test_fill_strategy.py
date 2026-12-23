"""逆势补位的行业边界、版本约束和事前记录。"""

import json

import pytest
from youzi_quant.services import fill_strategy
from youzi_quant.services.forward_review import recorded


def test_exception_boundaries():
    assert fill_strategy.allowed(0.3, 0.65)
    assert fill_strategy.allowed(0.45, 0.65)
    assert fill_strategy.allowed(0.50, 0.70)
    assert not fill_strategy.allowed(0.29, 1.0)
    assert not fill_strategy.allowed(0.50, 0.699)
    assert not fill_strategy.allowed(0.51, 1.0)
    assert not fill_strategy.allowed(0.40, 0.649)


def test_package_fail_closed(tmp_path):
    with pytest.raises(ValueError, match="不完整"):
        fill_strategy.load(tmp_path, "2026Q4")
    for name in ("fill", "strength"):
        (tmp_path / f"{name}-2026Q4.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="指纹"):
        fill_strategy.load(tmp_path, "2026Q4")
    with pytest.raises(ValueError, match="当季"):
        fill_strategy.load(tmp_path, "2027Q1")


def test_new_snapshot_takes_priority_and_weak_gate_is_verified():
    day = "2026-12-21"
    data = {
        "model": "flow",
        "quarter": "2026Q4",
        "day": day,
        "trained_through": "2026-09-30",
        "eligible": 1,
        "breadth": 0.4,
        "strategy": "fill",
        "branch": "sector",
        "pick": {"code": "600002", "price": 5.0, "growth": 0.01, "score": 0.01, "sector": 0.65},
    }
    row = {
        "day": day,
        "created": day + "T19:30:00+08:00",
        "result": json.dumps(data),
        "model_digest": fill_strategy.DIGESTS["2026Q4"],
    }
    other = dict(row, model_digest="legacy")
    for rows in ([row, other], [other, row]):
        assert recorded(rows, "2026-12-22")[day][1].pick.code == "600002"
    data["pick"]["sector"] = 0.60
    assert recorded([dict(row, result=json.dumps(data))], "2026-12-22")[day] is None
