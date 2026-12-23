"""每日排名的独立边界测试，构造数据仅用于测试。"""

import hashlib

import numpy as np
import pytest
from youzi_quant.services import daily_strength
from youzi_quant.services.flow_features import CORE
from youzi_quant.services.flow_selection import FlowCandidate


def test_active_group_and_stable_ties():
    codes = np.array(["600004", "600002", "600001", "600003"])
    x = np.zeros((len(codes), len(CORE)))
    x[:, CORE.index("active_days")] = 2
    x[:, CORE.index("up_amount_share")] = [0.5, 0.6, 0.6, 0.6]
    x[:, CORE.index("amount")] = [3, 1, 1, 2]
    scores = np.array([0.9, 0.3, 0.3, 0.3])
    order, active = daily_strength.rank(codes, x, scores)
    assert active.tolist() == [False, True, True, True]
    assert order.tolist() == [3, 2, 1, 0]
    assert daily_strength.rank(codes, x, scores, prefer_active=False)[0].tolist() == [
        0,
        3,
        2,
        1,
    ]
    scores[1] = np.nan
    with pytest.raises(ValueError, match="输入"):
        daily_strength.rank(codes, x, scores)


def test_fingerprint_quarter_and_display_limit(tmp_path, monkeypatch):
    path = tmp_path / daily_strength.MODEL
    path.write_bytes(b"test")
    with pytest.raises(ValueError, match="当季"):
        daily_strength.preview(tmp_path, "2027-01-04", [])
    with pytest.raises(ValueError, match="校验"):
        daily_strength.preview(tmp_path, "2026-12-18", [])
    monkeypatch.setattr(
        daily_strength, "DIGEST", hashlib.sha256(path.read_bytes()).hexdigest()
    )

    class Booster:
        def __init__(self, model_str):
            assert model_str == "test"

        def feature_name(self):
            return list(CORE)

        def predict(self, x, num_threads):
            return np.arange(len(x))

    monkeypatch.setattr(daily_strength.lgb, "Booster", Booster)
    rows = [
        FlowCandidate.model_construct(
            code=str(600001 + i),
            name="测试股",
            price=4.0,
            change=0.01,
            state="filtered",
            daily_features=[0.0] * len(CORE),
        )
        for i in range(6)
    ]
    board = daily_strength.preview(tmp_path, "2026-12-18", rows)
    assert [r["rank"] for r in board] == [1, 2, 3, 4, 5]
    assert board[0]["code"] == "600006" and "相对领先" in board[0]["reason"]
    assert "daily_features" not in rows[0].model_dump()
    rows[0].state = "eligible"
    with pytest.raises(ValueError, match="正式入选"):
        daily_strength.preview(tmp_path, "2026-12-18", rows)
