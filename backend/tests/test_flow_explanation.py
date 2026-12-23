"""使用小型回归树验证量价归因，不依赖个人模型包或交易记录。"""
import lightgbm as lgb
import numpy as np
import pytest

from youzi_quant.services.flow_explanation import LABELS, candidate_attributions, explain_ranking
from youzi_quant.services.flow_features import CORE, FLOW


@pytest.fixture(scope="module")
def tree():
    fields = CORE + FLOW
    x = np.zeros((64, len(fields)), dtype=np.float32)
    x[:, fields.index("change")] = np.linspace(-.03, .03, len(x))
    x[:, fields.index("amount")] = 1.5
    x[:, fields.index("relative_industry")] = .185
    x[:, fields.index("k")] = np.nan
    data = lgb.Dataset(x, label=(x[:, fields.index("change")] > 0).astype(float),
                       feature_name=list(fields))
    model = lgb.train(dict(objective="regression", min_data_in_leaf=3, num_threads=1, verbosity=-1),
                      data, num_boost_round=4)
    rows = x[[0, -1]]
    return model.model_to_string(), rows, model.predict(rows, num_threads=1)


def test_attribution_uses_only_ranking_tree_and_reconciles_each_score(tree):
    content, rows, scores = tree
    assert set(LABELS) == set(CORE + FLOW)
    results = candidate_attributions(["", "", "", content], np.array([3, 9]), rows, scores)
    assert list(results) == [3, 9]
    for i, entry in enumerate(results.values()):
        assert len(entry.factors) == 34
        assert entry.base + sum(f.contribution for f in entry.factors) == pytest.approx(scores[i])
        assert entry.factors[0].name == "当日涨跌"
        assert entry.factors[0].value == pytest.approx((-3, 3)[i])
        assert entry.factors[0].contribution * (-1, 1)[i] > 0
        by_name = {factor.name: factor for factor in entry.factors}
        assert by_name["行业与主板上涨占比差"].value == pytest.approx(18.5)
        assert by_name["当日成交额"].value == 1.5
        assert by_name["KDJ · K"].value is None


def test_rejects_mismatched_order_or_results_without_affecting_candidates(tree):
    content, rows, scores = tree
    with pytest.raises(ValueError, match="特征列"):
        explain_ranking(content.replace("feature_names=price ", "feature_names=other "), rows, scores)
    with pytest.raises(ValueError, match="还原"):
        explain_ranking(content, rows, scores[::-1])
    assert not candidate_attributions([content] * 4, np.array([3, 9]), rows, scores[::-1])
