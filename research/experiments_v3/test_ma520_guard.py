"""用合成成交测试单仓保护、同股排名和权益归因。"""

import numpy as np
import pytest
from desk_replay import replay_desk
from golden_study import orders
from ma520_guard_sensitivity import events, scenarios
from ma520_guard_study import audit, choose, protect, streak
from ma520_guard_train import PANEL, history, inputs
from test_ma520_hold import fixture


def test_same_stock_mean_and_rank_direction():
    codes = np.array([0, 0, 1, 2])
    amount = np.array([500, 100, 200])
    pred = {
        "simple": np.array([7, 1, 3, 3]),
        "growth": np.array([8, 0, 5, 2]),
        "loss": np.array([0.1, 0.3, 0.1, 0.6]),
    }
    assert choose(codes, amount, pred) == {
        "simple": 0,
        "growth_score": 1,
        "safe": 1,
        "blend": 1,
    }
    pred["loss"] = np.array([0.1, 0.1, 0.2, 0.6])
    assert choose(codes, amount, pred)["blend"] == 1
    pred["loss"][0] = np.nan
    with pytest.raises(ValueError, match="缺失"):
        choose(codes, amount, pred)


def test_rank_ties_use_amount_then_code():
    pred = {k: np.ones(3) for k in ("simple", "growth", "loss")}
    assert set(choose(np.array([2, 1, 0]), np.array([1, 5, 5]), pred).values()) == {1}


def test_losses_update_only_on_exit_and_no_switch_while_holding():
    days, tape, _ = fixture()
    plan = orders(tape, {days[i]: "600001" for i in (0, 3, 6, 12)})
    backup = orders(tape, {days[12]: "600002"})
    seen = []

    def route(day, nav, peak, losses):
        seen.append((day, nav, peak, losses))
        return protect(backup)(day, nav, peak, losses)

    run = replay_desk(days[:19], plan, tape, entry_switch=route)
    assert [(d, n) for d, _, _, n in seen] == [
        (days[0], 0),
        (days[6], 1),
        (days[12], 2),
    ]
    assert seen[-1][1] == round(run["ledger"][12]["nav"] * 100)
    assert [t["code"] for t in run["trades"]] == ["600001", "600001", "600002"]
    assert audit(run, plan)["replacements"] == 1
    states = history(run)
    assert states[days[5]][3] == 0 and np.isnan(states[days[5]][4])
    assert states[days[6]][3] == 1 and states[days[6]][4] == run["trades"][0]["net"]
    assert states[days[12]][3] == 2
    tape.raw["opening"][13, 1] = 510
    rejected = replay_desk(days[:19], plan, tape, entry_switch=protect(backup))
    assert len(rejected["trades"]) == 2 and rejected["skipped"] == 2
    with pytest.raises(ValueError, match="空仓"):
        replay_desk(days, plan, tape, entry_switch=route, rotate_close=True)


def test_drawdown_boundary_and_no_replacement_for_removed_signal():
    days, tape, plan = fixture()
    switch = protect(plan)
    assert switch(days[20], 3600001, 4000000, 1) is None
    assert switch(days[20], 3600000, 4000000, 0) == plan[days[20]]
    result = scenarios(tape, days[20:], plan, switch)
    assert result["base"] > result["stress"] > 40000
    assert result["delay"] == result["trimmed"] == 40000


def test_peak_reconciliation_and_streak():
    days, tape, plan = fixture()
    # 控制第二笔涨幅低于延长持仓阈值，保证峰后第三笔能开仓。
    tape.raw["close"][27:, 1] = 510
    tape.raw["prev"][28:, 1] = 510
    tape.raw["opening"][28:, 1] = 510
    plan.update(orders(tape, {days[26]: "600002", days[32]: "600002"}))
    run = replay_desk(days, plan, tape)
    report = audit(run, plan)
    assert report["peak_day"] == days[27]
    assert report["new_closed"] == 1 and report["new_profit"] < 0
    assert report["peak"] + report["prior_change"] + report["floating"] + report[
        "new_profit"
    ] == pytest.approx(report["final"])
    assert streak([{"profit": v} for v in (-2, 0, -1, -3, 1)]) == 2
    assert streak([]) == 0


def test_events_exclude_whole_unsettled_day(tmp_path):
    days = np.array(["2024-01-02", "2024-01-03", "2024-01-04"])
    np.savez(
        tmp_path / PANEL,
        days=days,
        codes=["甲", "乙"],
        t=[0, 0, 1, 1, 2, 2],
        c=[0, 1] * 3,
        net=[np.nan, -3, 1, 2, -4, np.nan],
        known=[1, 1, 2, 2, 2, 3],
    )
    plans = {s: {d: [{"code": s}] for d in days} for s in ("甲", "乙")}
    report = events(tmp_path, plans)
    assert report["days"] == 2
    assert report["results"]["甲"] == {
        "closed": 1,
        "unfilled": 1,
        "win": 100,
        "loss": 0,
    }
    assert report["results"]["乙"]["loss"] == 50


def test_price_break_resets_technical_features():
    days, tape, _ = fixture()
    context = np.zeros((len(days), 1))
    before = inputs(tape, context, 22, 0, 2)
    assert before[7] == pytest.approx(0.02) and before[8] == pytest.approx(0.02)
    tape.raw["close"][24, 0] = 960
    assert inputs(tape, context, 22, 0, 2) == before
    tape.raw["prev"][17, 0] = 498
    after = inputs(tape, context, 22, 0, 2)
    assert after[7] == pytest.approx(0.02) and np.isnan(after[8])
