"""实验 61～62 的标签、时间分组、汇总一致性和模型保护。"""
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

import strength_retrain as cap
import strength_years as years
from youzi_quant.services.strength_preview import FIELDS, PACKAGES


def test_training_cap_does_not_replace_losses_or_missing_labels():
    values = np.array([-80., 0., 4., 8., np.nan])
    np.testing.assert_allclose(np.minimum(values, cap.CAP), [-80., 0., 4., 100 * np.log(1.05), np.nan])
    assert FIELDS == cap.STRONG_FIELDS


def test_export_protects_existing_model(tmp_path):
    file = tmp_path / "model.json"
    for _ in range(2):
        assert cap.write_once(file, b"v1") == hashlib.sha256(b"v1").hexdigest()
    with pytest.raises(ValueError, match="已有"):
        cap.write_once(file, b"v2")
    assert file.read_bytes() == b"v1"


def test_median_excludes_whole_years_and_immature_groups(monkeypatch):
    days = np.array(["2017-01-10","2017-01-11","2018-01-11","2018-01-12","2018-12-31","2019-01-03"])
    times = np.array([0, 0, 2, 2, 4, 4, 5])
    known = np.array([1, 1, 3, 3, 5, 5, 6])
    growth = np.array([-2., 0., -1., 1., 0., 40., np.nan])
    seen = []

    def fit(matrix, rows, target, weights, fields, test):
        seen.append(rows.tolist())
        assert test.shape == (1, 38)
        assert len(matrix) == 6
        np.testing.assert_allclose(target, [-1., 1.])
        np.testing.assert_allclose(weights, [1., 1.])
        return np.array([len(seen) * .1]), "训练测试"

    monkeypatch.setattr(years, "fit_regression", fit)
    monkeypatch.setattr(years, "TEST_QUARTERS", ("2019-01-01",))
    x = np.zeros((len(times), 38))
    scores, meta = years.consensus(days, times, x, known, growth)
    assert seen == [[2, 3], [0, 1]]
    assert np.isnan(scores[:-1]).all() and scores[-1] == pytest.approx(.15)
    assert meta["folds"][0]["last"] == "2018-01-12"
    known[:2] = 5
    with pytest.raises(ValueError, match="年份不足"):
        years.consensus(days, times, x, known, growth)


@pytest.mark.parametrize("filename", ["strength_cap_61.json", "strength_years_62.json"])
def test_costed_controls_and_labels_match_frozen_strategy(filename):
    root = Path(__file__).parent
    result = json.loads((root / filename).read_bytes())
    old = json.loads((root / "strength_rank_60.json").read_bytes())
    assert result["passed"] is False
    if "original_package" in result:
        assert result["original_package"] == PACKAGES["2026Q4"]
    assert len(result["training"]["folds"]) == 32
    for fold, original in zip(result["training"]["folds"], old["training"]["folds"], strict=True):
        assert fold["last"] < fold["start"]
        assert all(fold[k] == original[k] for k in ("count","start","last","test"))
    for start, data in result["segments"].items():
        assert data["base"] == old["segments"][start]["base"]
        assert data["previous"] == old["segments"][start]["learned"]
        assert data["trial"]["signals"] == data["previous"]["signals"]
        row = data["trial"]
        assert row["realized"] + row["floating"] == pytest.approx(400 * row["total"])
        assert row["trimmed_realized"] + row["trimmed_floating"] == pytest.approx(400 * row["trimmed"])
