"""检验预筛只使用样本外预测、整日成熟、原始模型对照及通过条件。"""
import json
from pathlib import Path

import numpy as np
import pytest

import eligible_rank as study


def test_admission_uses_positive_out_of_sample_growth_only():
    dates = np.array(["2016-12-30", "2017-01-03", "2017-01-03", "2017-01-03", "2018-02-01"])
    scores = np.array([[1, -1, 0, 1], [0, 0, 1, 1], [0, .1, 1, -2], [1, 3, 0, 0]])
    np.testing.assert_array_equal(study.admitted(dates, scores), [3, 4])
    with pytest.raises(ValueError, match="未对齐"):
        study.admitted(dates, np.vstack((scores[0], scores)))
    with pytest.raises(ValueError, match="乱序"):
        study.admitted(dates[::-1], scores)


def test_complete_groups_before_quarter_only_and_singleton_still_scored(monkeypatch):
    days = np.array(["2017-01-03", "2017-01-04", "2018-01-02", "2018-01-03",
                     "2018-12-27", "2018-12-28", "2019-01-02", "2019-01-03"])
    times = np.array([0, 0, 2, 4, 4, 6])
    known = np.array([1, 1, 3, 5, 6, 8])
    growth = np.array([-2., 0., 2., 4., 8., np.nan])
    matrix = np.arange(6.).reshape(-1, 1)

    def fit(history, rows, target, weights, fields, test):
        np.testing.assert_array_equal(history, matrix[:5])
        np.testing.assert_array_equal(rows, [0, 1])
        np.testing.assert_array_equal(target, [-1., 1.])
        assert weights[0] == weights[1]
        assert fields == study.FIELDS
        np.testing.assert_array_equal(test, matrix[5:])
        return np.array([.25]), "训练回读测试"

    monkeypatch.setattr(study, "fit_regression", fit)
    monkeypatch.setattr(study, "TEST_QUARTERS", ("2019-01-01",))
    result, stats = study.train(days, times, matrix, known, growth)
    assert np.isnan(result[:-1]).all() and result[-1] == .25
    assert stats["folds"][0]["last"] == "2017-01-04"
    assert stats["folds"][0]["dates"] == stats["tested"] == 1


def test_verdict_requires_strict_gain_on_each_path_and_preserves_hit_rate():
    base = dict(total=5., stress=-2., trimmed=3., win=60., drawdown=-10., closed=100, accelerated=10)
    trial = dict(base, total=6., stress=1., trimmed=4., closed=50, accelerated=5)
    assert study.verdict(base, trial) == []
    weaker = dict(trial, total=5., stress=0., trimmed=3., win=59.9, drawdown=-11., closed=51)
    assert study.verdict(base, weaker) == [
        "标准净收益", "压力净收益", "去三笔净收益", "胜率未达60%", "胜率下降", "回撤扩大", "加速盈利占比下降"
    ]


def test_quarter_coverage_control_accounts_and_month_counts():
    folder = Path(__file__).parent
    report = json.loads((folder / "eligible_54.json").read_text(encoding="utf-8"))
    history = json.loads((folder / "loss_46.json").read_text(encoding="utf-8"))
    training = report["training"]
    assert training["quarters"] == len(training["folds"]) == 32
    assert tuple(r["start"] for r in training["folds"]) == study.TEST_QUARTERS
    assert all(r["last"] < r["start"] for r in training["folds"])
    assert sum(r["test"] for r in training["folds"]) == training["tested"]
    for year, months in (("2019", 60), ("2024", 35), ("2026", 11)):
        segment = report["segments"][year]
        base, trial = segment["flow"], segment["eligible"]
        assert base["signals"] == trial["signals"] >= segment["changes"]
        for row in (base, trial):
            assert row["months"] == months
            assert row["month_rate"] == pytest.approx(100 * row["hits"] / months)
            assert row["bought"] == row["closed"] + row["remaining"]
            assert row["signals"] == sum(row[k] for k in ("bought", "blocked", "missed", "pending"))
            assert row["accelerated_rate"] == pytest.approx(100 * row["accelerated"] / row["closed"])
        if year != "2019":
            for key in ("total", "stress", "trimmed"):
                assert base[key] == history["segments"][year][key]
        if year != "2026":
            assert report["failed"][year] == study.verdict(base, trial)
    assert set(report["failed"]) == {"2019", "2024"}
    assert report["passed"] == (not any(report["failed"].values()))
