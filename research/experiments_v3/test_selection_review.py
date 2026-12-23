"""极端年份和单段亮眼表现不应导致模型被误选。"""

from selection_review import choose, robustness


def test_concentration():
    segments = [
        {"total": 40, "stress": 10, "trimmed": 1, "drawdown": -10, "closed": 30}
    ] * 2
    row = robustness([500, 1, 1, 1, 1, -20, -20, -20], segments)
    assert row["segments_pass"] and row["positive"] == 5 and not row["annual_pass"]
    segments[0]["trimmed"] = -1
    assert not robustness([10] * 8, segments)["segments_pass"]


def test_challenger_must_win_both():
    def model(early: int, recent: int) -> dict:
        return {
            "segments_pass": True,
            "annual_pass": True,
            "floor": early,
            "drawdown": -10,
            "segments": [
                {"total": v, "win": v, "drawdown": v - 80} for v in (early, recent)
            ],
        }

    rows = {"official": model(20, 20), "other": model(30, 15)}
    assert choose(rows) == "official"
    rows["third"] = model(21, 22)
    assert choose(rows) == "third"
