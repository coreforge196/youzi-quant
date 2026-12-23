"""实验 51 的同池、日期边界、截断标签与通过门槛。"""
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from rank_audit import comparison, draw, failures, independent, paired


def test_draw_without_outcomes_or_substitution():
    pools = {"b": {"x": 3}, "a": {"z": 1, "y": 2}}
    sample = draw(pools)
    assert sample == draw({"a": {"y": 2, "z": 1}, "b": {"x": 3}})
    assert len(sample["a"]) == 1000 and {o[0] for o in sample["a"]} == {1, 2}
    assert sample["b"] == [[3]] * 1000
    with pytest.raises(ValueError):
        draw({"a": {}})


def test_paired_averages_by_day_and_excludes_incomplete_sessions():
    sizes = dict(a=2, b=3, c=2, d=1)
    pools = {day: dict.fromkeys(range(n)) for day, n in sizes.items()}
    picks = {day: [dict(code=0)] for day in pools}
    rates = dict(a=(2., 0.), b=(0., 6., 3.), c=(1., 2.), d=(9.,))
    labels = {(day, i): (4, rate) for day, values in rates.items() for i, rate in enumerate(values)}
    labels["c", 1] = (5, None)
    result = paired(pools, picks, labels, 4)
    assert result == dict(days=4, compared=2, single=1, pending=1, mean=-1., median=-1.,
                          better=1, worse=1, equal=0)
    with pytest.raises(ValueError):
        paired(pools, picks, labels, 5)


def test_replay_recovers_terminal_writeoff_beyond_log_clip():
    days = ["a", "b", "c"]
    bar = (5., 5., 5., True, False, 1000.)
    tape = SimpleNamespace(raw={"days": np.array(days)}, days=dict(a=0, b=1, c=2),
                           get={("b", "x"): bar}.get)
    pools = {"a": {"x": dict(day="a", code="x", price=5., risk=3)}}
    result = independent(tape, pools, {("a", "x"): (2, -100.)})
    assert -100 < result["a", "x"][1] < -95
    with pytest.raises(ValueError):
        independent(tape, pools, {("a", "x"): (2, -95.)})


def test_controls_ties_are_not_wins_and_summary_agrees_with_account():
    cmp = comparison(dict(total=1.), [dict(total=value) for value in (1., 0., 2.)])
    assert cmp["ahead"] == cmp["equal"] == 1
    folder = Path(__file__).parent
    result = json.loads((folder / "rank_51.json").read_bytes())
    previous = json.loads((folder / "discount_49.json").read_bytes())
    for key, segment in result["segments"].items():
        ref = previous["annual" if key == "2026" else "segments"][key]["flow"]
        base = segment["standard"]["flow"]
        assert all(base[k] == ref[k] for k in ("win", "total", "closed", "months", "hits"))
        assert segment["stress"]["flow"]["total"] == ref["stress"]
        days = segment["paired"]
        assert days["days"] == days["single"] + days["pending"] + days["compared"]
        assert days["better"] + days["worse"] + days["equal"] == days["compared"]
    assert result["failed"] == failures(result["segments"])
