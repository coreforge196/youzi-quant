"""加速训练、持仓退出、观察日排序与时间边界的回归测试。"""
import numpy as np
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def speed(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "research/experiments_v3"))
    import speed_study
    import speed_train
    return speed_train, speed_study


def sample(n=8):
    """构造信号日之前横盘的测试序列。"""
    raw = dict(codes=np.array([f"600{i:03}" for i in range(n)]), days=np.array([f"{i:02}" for i in range(32)]),
               t=np.full(n, 21), c=np.arange(n), x=np.zeros((n, 22)))
    for field in ("opening", "close", "high", "low", "prev"):
        raw[field] = np.full((32, n), 500, dtype=np.int32)
    raw["status"] = np.ones((32, n), dtype=np.int32)
    raw["amount"] = np.full((32, n), 1e8)
    raw["x"][:, 4] = 1
    return raw


def test_training_uses_only_known_exit_and_tradable_close(speed):
    train, _ = speed
    raw = sample()
    raw["opening"][22, 0] = 505
    raw["close"][22:, 1] = 525
    raw["prev"][23:, 1] = 525
    raw["close"][22, 2] = 525
    raw["prev"][23, 2] = 525
    raw["close"][23:, 2] = 490
    raw["prev"][24:, 2] = 490
    raw["close"][25:, 3] = 530
    raw["prev"][26:, 3] = 530
    raw["status"][27:, 4] = 2
    raw["close"][22, 5] = 480
    raw["prev"][23, 5] = 480
    raw["close"][23, 5] = 530
    raw["status"][22, 6] = 2
    raw["t"][7] = 31
    result = train.labels(raw, np.arange(8))
    assert result["stage"].tolist() == [0, 3, 2, 1, -1, 1, 0, -1]
    assert result["known"].tolist() == [22, 30, 27, 30, 32, 23, 22, 32]
    assert result["growth"][1] > 0 > result["growth"][2]
    assert result["growth"][0] == 0 and np.isnan(result["growth"][4])


def test_features_and_selection_ignore_later_candles(speed):
    train, _ = speed
    raw = sample(3)
    raw["close"][16, 1] = 470
    raw["x"][2, 12] = 0.01
    raw["close"][10, 0] = 520
    ids, values = train.inputs(raw)
    assert ids.tolist() == [0]
    assert values[0, train.COLUMNS.index("active_age")] == 11
    raw["amount"][22:] = 0
    raw["close"][22:] = 750
    assert np.array_equal(train.inputs(raw)[1], values)


def test_ranking_rejects_weak_sector_missing_trend_or_negative_growth(speed):
    train, study = speed
    x = np.zeros((6, len(train.COLUMNS)))
    x[:, 19] = 0.7
    x[:, 21] = [0.6, np.nan, 0.5, 0.8, 0.7, 0.7]
    x[:, 4] = [2, 9, 6, 5, 4, 3]
    scores = np.array([[0.2, 1], [0.8, 1], [0.7, 1], [0.6, 1], [0.3, -1], [0.1, 2]])
    rates = np.full(6, 0.1)
    strong = np.array([True, True, True, False, True, True])
    assert study.choose(x, scores, rates, strong, np.arange(6)) == {
        "joint": 0, "speed": 4, "growth": 5, "amount": 4,
    }
    scores[0, 0] = 0.19
    assert set(study.choose(x, scores, rates, strong, np.arange(6))) == {"speed", "growth"}


def test_quarter_training_blocks_late_results(speed):
    train, _ = speed
    t = np.repeat([0, 1, 2], [200, 10, 1])
    days = np.array(["2016-12-29", "2016-12-30", "2017-01-03"])
    target = dict(known=np.repeat([1, 2, 3], [200, 10, 1]), stage=np.arange(len(t)) % 4,
                  growth=np.ones(len(t)))
    x = np.zeros((len(t), len(train.COLUMNS)))
    scores, rates, folds, models = train.train(days, t, x, target)
    assert len(models) == 2
    assert folds[0]["count"] == 200 and folds[0]["last"] == "2016-12-30"
    assert rates[-1] == 0.25
    assert scores[-1] == pytest.approx([0.25, 1.0])
    assert np.isnan(scores[:-1]).all()


def test_unresolved_and_out_of_period_are_not_misses(speed):
    _, study = speed
    days = ["01", "02", "03"]
    picks = {d: [{"code": "600001"}] for d in days}
    lookup = {(d, "600001"): i for i, d in enumerate(days)}
    labels = dict(known=np.array([1, 2, 4]), stage=np.array([0, 2, 3]))
    assert study.signal_stats(picks, days, 2, lookup, labels) == dict(
        signals=3, missed=1, unknown=1, slow=0, reversal=1, kept=0)


def test_risk_ranking_does_not_replace_rejected_first(speed):
    train, study = speed
    x = np.zeros((2, len(train.COLUMNS)))
    x[:, [19, 21]] = 0.6
    scores = np.array([[0.30, 1], [0.25, 2]])
    risk = np.array([[0.5, 0.2], [0.1, 0.2]])
    winners = study.choose(x, scores, np.full(2, 0.1), np.ones(2, bool), np.arange(2), risk)
    assert winners == dict(joint=0, growth=1, adjusted=1, wide=1)
    risk[0, 0] = 0.2
    assert study.choose(x, scores, np.full(2, 0.1), np.ones(2, bool), np.arange(2), risk)["reject"] == 0


def test_loss_fit_uses_net_account_and_excludes_unfinished(speed):
    train, _ = speed
    t = np.repeat([0, 1], [200, 1])
    days = np.array(["2016-12-30", "2017-01-03"])
    target = dict(known=np.repeat([0, 1], [200, 1]), growth=np.zeros(201))
    target["growth"][:100] = 100 * np.log(0.97)
    target["growth"][-1] = np.nan
    x = np.zeros((201, len(train.COLUMNS)))
    scores, rates, folds, models = train.train(days, t, x, target, loss_only=True)
    assert len(models) == 1 and folds[0]["positives"] == 100
    assert scores[-1, 0] == pytest.approx(0.5) and rates[-1] == 0.5


def test_independent_audit_enforces_position_and_limit(speed):
    train, _ = speed
    from growth_check import paired
    from loss_audit import verify_trade
    raw = sample(2)
    tape = train.Tape(raw)
    days = raw["days"].tolist()[21:]
    order = dict(day="21", code="600000", price=5, risk=3)
    picks = {"21": [order]}
    run = train.replay(picks, False, days, tape, 5, account=train.RULES)
    trade, = run["trades"]
    assert verify_trade(tape, picks, trade, 40000) == pytest.approx(run["cash"])
    with pytest.raises(ValueError, match="数量"):
        verify_trade(tape, picks, dict(trade, shares=100), 40000)
    raw["opening"][22, 0] = 505
    cases = dict(joint=picks, matched=picks)
    assert paired(days, tape, cases, account=train.RULES)["mean"] == [0.0, 0.0]
    assert paired(days, tape, cases)["mean"][0] < 0


def test_risk_gate_requires_reduction_in_each_window(speed):
    from loss_study import qualifies
    rows = [dict(start=year, key=name, stress=stress, closed=40, drawdown=-20, years={"2026": 1},
                 total=20 if name == "adjusted" else 1, losses=8 if name == "adjusted" else 10,
                 acceleration={"won": 10}, paths=[1.0] * 6)
            for year in ("2017", "2024") for name in ("joint", "adjusted") for stress in (False, True)]
    assert qualifies(rows)
    rows[2]["losses"] = 10
    assert not qualifies(rows)
