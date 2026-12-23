"""只用合成行检查收盘边界、行业同伴、补仓冲突及正分门槛。"""

import numpy as np
import pytest
from desk_replay import replay_desk
from recovery_fill import confirm, run
from recovery_forward import forecast
from recovery_inputs import FEATURES, FIELDS, GROUPS, keep, pulse
from recovery_study import CONTROL, common, judge
from test_desk_replay import sample


def setup_rows():
    close = np.full((12, 1), 500)
    close[2:9] = 520
    close[9:11, 0] = [505, 520]
    prev = np.vstack(([500], close[:-1]))
    volume = np.full_like(close, 100)
    volume[9] = 50
    raw = {
        "close": close,
        "prev": prev,
        "volume": volume,
        "amount": np.full_like(close, 100000000),
    }
    x = np.zeros((1, len(FEATURES)), dtype=np.float32)
    x[0, 5] = 100 / 90
    return raw, x


def match(raw, x):
    return keep(raw, np.array([10]), np.array([0]), x)[0]


def test_signal_is_asof_and_alignment():
    raw, x = setup_rows()
    assert match(raw, x)
    raw["close"][11] = 1
    assert match(raw, x)
    raw["volume"][9] = 100
    with pytest.raises(AssertionError):
        match(raw, x)
    x[0, 5] = 1
    assert not match(raw, x)


@pytest.mark.parametrize("index,value", [(2, 0.051), (3, 0.121), (18, np.nan)])
def test_growth_caps_and_warmup(index, value):
    raw, x = setup_rows()
    x[0, index] = value
    assert not match(raw, x)


def test_recent_limit_and_minimum_cash():
    raw, x = setup_rows()
    raw["amount"][2] -= 1
    assert not match(raw, x)
    raw["amount"][2] += 1
    raw["close"][6] = 572
    assert not match(raw, x)


def test_industry_excludes_self_and_requires_five_other_members():
    close = np.full((7, 7), 500)
    close[5, 1:4] = 520
    close[6] = 390
    raw = {
        "close": close,
        "prev": np.full_like(close, 500),
        "amount": np.ones_like(close),
        "status": np.ones_like(close),
    }
    sector = np.array([1, 1, 1, 1, 1, 1, 2])
    chosen = np.array([0, 6])
    raw["amount"][5, 1:6] = 2
    values = pulse(raw, 5, chosen, sector)
    np.testing.assert_allclose(values[0], [0.6, 0.6, 2, 0.6])
    assert np.isnan(values[1]).all()
    close[5, 0] = 540
    raw["amount"][5, 0] = 10000
    np.testing.assert_allclose(values, pulse(raw, 5, chosen, sector))
    raw["status"][1, 1] = 2
    assert np.isnan(pulse(raw, 5, chosen, sector)).all()


def test_confirm_does_not_count_ties_or_unknown_peers():
    m = np.ones((5, len(FIELDS)))
    m[0, FIELDS.index("sector_percentile5")] = 0.75
    m[1, FIELDS.index("peers_change")] = 0
    m[2, FIELDS.index("peers_up")] = np.nan
    m[3, FIELDS.index("rising_cash5")] = 0.5
    m[4, FIELDS.index("sector_percentile5")] = 0.749
    assert confirm(m).tolist() == [True, False, False, False, False]


def test_only_paired_days_include_blocked_trades():
    rows = {
        k: {
            "a": {"offset": 1, "bought": False, "caught": False},
            "b": {"offset": 0, "bought": True, "caught": False},
            "c": {"offset": -1, "bought": False, "caught": False},
        }
        for k in GROUPS
    }
    rows["joint"]["a"] = {"offset": 2, "bought": True, "caught": True}
    paired = common(rows, {"a": 0, "b": 2, "c": 1}, 4)
    assert paired["base"]["count"] == paired["base"]["blocked"] == 1
    assert paired["joint"]["added"] == 1 and paired["joint"]["lost"] == 0
    group = {
        k: {
            "summary": {
                "closed": 31,
                "total": 1,
                "win": 50,
                "drawdown": -2,
                "stress": 1,
                "trimmed": 1,
            }
        }
        for k in (*CONTROL, "joint_positive")
    }
    assert judge(group, paired) == ["收益"]
    group["joint_positive"]["summary"]["total"] = 2
    assert judge(group, paired) == []


def test_supplement_never_overrides_priority_and_counts_displaced_entry():
    days, _, tape = sample("2026-11-23")
    code = "600001"
    main = {days[2]: code}
    normal = replay_desk(
        days, {days[2]: [{"day": days[2], "code": code, "price": 5}]}, tape
    )
    original = {
        "trades": normal["trades"],
        "nav": normal["ledger"][-1]["nav"],
        "summary": {"win": 0, "total": 0, "drawdown": 0, "trimmed": 0, "stress": 0},
    }
    addition = {days[0]: code, days[2]: "600002"}
    result = run(tape, days, main, addition, original)
    assert result["lost"] == [days[2]] and result["bought"] == result["signals"] == 1
    assert result["extra"][0]["signal"] == days[0]
    assert "补充样本" in result["failed"]


def test_forward_rejects_unknown_quarter(tmp_path):
    with pytest.raises(ValueError, match="季度"):
        forecast(tmp_path, "2027-01-04", None, set())
