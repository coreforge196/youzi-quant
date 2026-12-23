"""正式推荐与模拟首名的一致性检查，行情为测试构造。"""

import pytest

from youzi_quant.services.flow_selection import FlowCandidate, official_ranking


def candidate(rank: int | None, code: str) -> FlowCandidate:
    """仅填充排名核验所需的字段。"""
    return FlowCandidate.model_construct(
        code=code, rank=rank, state="eligible" if rank else "watch", price=5.0, score=0.01
    )


def test_only_official_rows_in_frozen_order():
    signal = {"eligible": 2, "pick": {"code": "600001", "price": 5.0, "score": 0.01}}
    rows = [candidate(2, "600002"), candidate(None, "600003"), candidate(1, "600001")]
    assert [r["code"] for r in official_ranking(signal, rows)] == ["600001", "600002"]
    assert official_ranking({"eligible": 0, "pick": None}, [rows[1]]) == []
    for invalid in ([rows[0]], [rows[0], rows[0]], [rows[2], candidate(3, "600002")],
                    [rows[0], candidate(1, "600004")], [rows[0], candidate(1, "600002")]):
        with pytest.raises(ValueError, match="排名"):
            official_ranking(signal, invalid)
