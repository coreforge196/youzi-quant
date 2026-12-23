"""验证参考账户的可见范围、时间对齐和换季边界。"""

import json
from pathlib import Path

import numpy as np
import pytest

from strength_switch import choose, switch


def test_quarter_choice_ignores_future_and_does_not_replace_empty_signal():
    days = [str(d) for d in np.busday_offset("2024-01-01", np.arange(270))]
    base = [{"day": d, "before": 100, "nav": 100} for d in days]
    learned = [row.copy() for row in base]
    first = days.index("2025-01-01")
    assert choose(base, learned, first) == "base"
    learned[first - 1]["nav"] = 101
    assert choose(base, learned, first) == "learned"
    learned[first]["nav"] = 1
    assert choose(base, learned, first) == "learned"
    history = {"base": base, "learned": learned}
    plans = {"base": {days[first]: ["原"]}, "learned": {days[first + 2]: ["新"]}}
    picks, allocation = switch(days, history, plans)
    assert picks == {days[first + 2]: ["新"]}
    assert allocation["2025Q1"] == {"source": "learned", "through": "2024-12-31"}
    assert allocation["2024Q4"] == {"source": "base", "through": None}
    assert choose(base, learned, first, guard=True) == "learned"
    learned[first - 1]["nav"] = 99
    assert choose(base, learned, first, guard=True) == "cash"
    guarded, allocation = switch(days, history, plans, guard=True)
    assert not guarded and allocation["2025Q1"]["source"] == "cash"
    assert choose(base, learned, 1, guard=True) == "base"
    with pytest.raises(ValueError):
        switch(days[:-1], history, plans)


def test_annual_balances_reconcile_and_guard_only_skips_quarters():
    """两个账户的年度结转、区间收益、复合年化与选择记录应能互相核对。"""
    base = json.loads(Path(__file__).with_name("strength_switch_70.json").read_bytes())
    guard = json.loads(Path(__file__).with_name("strength_guard_71.json").read_bytes())
    assert len(base["allocation"]) == len(guard["allocation"]) == 32
    for q, decision in guard["allocation"].items():
        assert decision["source"] == "cash" or decision == base["allocation"][q]
    for key, window in guard["windows"].items():
        for name, stats in (("switch", base["windows"][key]), ("guard", window)):
            balance = 40000
            for year in window[name]["years"]:
                balance *= 1 + year["total"] / 100
                assert balance == pytest.approx(year["balance"])
            assert 100 * (balance / 40000 - 1) == pytest.approx(stats["summary"]["total"])
            annual = 100 * ((balance / 40000) ** (242 / stats["days"]) - 1)
            assert annual == pytest.approx(stats["annual"])
    assert base["windows"]["recent"]["annual"] > 60
    assert base["windows"]["recent"]["summary"]["win"] < 60
    assert not base["passed"] and not guard["passed"]
