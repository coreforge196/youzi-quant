"""实验 52 的日期去重、占仓重叠、跨期截断和冻结结果核对。"""
import json
from pathlib import Path

import pytest

from launch_funnel import breakdown


def test_multiple_hits_and_blocked_rank_miss_are_counted_only_once():
    pool = {
        "甲": [(5, 0), (6, 3), (7, 3)],
        "乙": [(6, 3), (7, 3)],
        "丙": [(7, 1), (8, 3)],
        "丁": [(7, 2), (9, 3)],
        "戊": [(8, 3)],
        "己": [(9, 3)],
    }
    result = breakdown(pool, 9, {"丙", "丁", "戊"}, {"甲", "乙"}, {"戊"})
    assert result["opportunities"] == 6
    assert result["rank_first"] == dict(unfilled=1, slow=1, reversal=1, first_hits=3, blocked_hits=1)
    assert result["account_first"] == dict(occupied=2, free_rank_miss=2, free_unfilled_hit=1, captured=1)
    assert not result["ranking_main"]


def test_crossing_exit_and_unknown_signal_exclude_the_whole_day():
    pool = {
        "甲": [(6, 3), (8, 1)],
        "乙": [(9, -1)],
        "丙": [(7, 0)],
        "丁": [(7, 1), (6, 2)],
        "戊": [(7, 0), (7, 3)],
    }
    result = breakdown(pool, 7, {"甲"}, set(), {"甲"})
    assert (result["complete"], result["incomplete"]) == (3, 2)
    assert (result["none_buyable"], result["buyable_no_hit"], result["opportunities"]) == (1, 1, 1)
    assert result["account_first"]["captured"] == 0
    assert result["ranking_main"]


def test_missing_or_inconsistent_results_do_not_pass():
    with pytest.raises(ValueError, match="未知结局"):
        breakdown({"甲": [(3, -1)]}, 4, set(), set(), set())
    with pytest.raises(ValueError, match="实际命中"):
        breakdown({"甲": [(3, 3)]}, 4, {"甲"}, set(), set())
    with pytest.raises(ValueError, match="账户状态冲突"):
        breakdown({"甲": [(3, 1)]}, 4, {"甲"}, {"甲"}, set())


def test_summary_matches_original_account_and_preserves_both_partitions():
    folder = Path(__file__).parent
    report = json.loads((folder / "funnel_52.json").read_text(encoding="utf-8"))
    history = json.loads((folder / "loss_46.json").read_text(encoding="utf-8"))
    assert report["end"] == history["end"] == "2026-12-17"
    assert set(report["segments"]) == {"2017", "2024", "2026"}
    for year, row in report["segments"].items():
        original = history["segments"][year]
        account = row["account"]
        assert account["total"] == original["total"]
        assert account["closed"] == original["trades"]["closed"]
        assert account["win"] == original["trades"]["win"]
        assert sum(account[k] for k in ("bought", "blocked", "missed", "pending")) == row["signals"]
        assert row["complete"] + row["incomplete"] == row["signals"]
        assert row["none_buyable"] + row["buyable_no_hit"] + row["opportunities"] == row["complete"]
        assert sum(row["account_first"].values()) == row["opportunities"]
        rank = row["rank_first"]
        assert sum(rank[k] for k in ("unfilled", "slow", "reversal", "first_hits")) == row["opportunities"]
        assert row["account_first"]["captured"] <= account["hits"]
