"""实验 26。验证亏损风险分是否改善三日加速选股。"""
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from entry_exit import END, save
from loss_train import RISK_FILE, SOURCE
from speed_study import evaluate, rank
from speed_train import DATA, FILE, dataset, inputs

PREVIOUS = "84219b49ee717ae3b66aa2270cf928edb30a16ceeaee01adf9d18a3e613d8314"


def qualifies(rows: list) -> bool:
    """两段都降低大额亏损占比且保留加速盈利能力。"""
    for year in ("2017", "2024"):
        group = {(r["key"], r["stress"]): r for r in rows if r["start"].startswith(year)}
        main = group["adjusted", False]
        base = group["joint", False]
        n, m = main["closed"], base["closed"]
        if (n < 40 or not m or main["total"] <= max(0, base["total"]) or main["drawdown"] < -30
                or min(group["adjusted", True]["paths"]) <= 0
                or (year == "2024" and main["years"]["2026"] <= 0)
                or main["losses"] * m >= base["losses"] * n
                or main["acceleration"]["won"] * m < base["acceleration"]["won"] * n):
            return False
    return True


def study(root: Path) -> dict:
    """载入冻结模型及原始账本，复核信号日和所有对照交易。"""
    payload = gzip.decompress((root / "training-history" / f"{END}-{PREVIOUS}.json.gz").read_bytes())
    if hashlib.sha256(payload).hexdigest() != PREVIOUS:
        raise ValueError("实验 25 账本校验失败")
    prior = json.loads(payload)
    if hashlib.sha256((root / FILE).read_bytes()).hexdigest() != SOURCE or prior["model"] != SOURCE:
        raise ValueError("实验 25 模型不匹配")
    raw = dataset(root)
    ids, x = inputs(raw)
    with np.load(root / FILE, allow_pickle=False) as model, np.load(root / RISK_FILE, allow_pickle=False) as loss:
        np.testing.assert_equal(model["ids"], ids)
        np.testing.assert_equal(model["days"], raw["days"][raw["t"][ids]])
        np.testing.assert_equal(model["codes"], raw["codes"][raw["c"][ids]])
        folds = json.loads(str(loss["folds"]))
        if str(loss["source"]) != SOURCE or any(f["last"] >= f["start"] for f in folds):
            raise ValueError("风险模型来源或时界不正确")
        risk = np.column_stack((loss["scores"], loss["rates"]))
        plans, lookup = rank(raw, ids, x, model["scores"], model["rates"], risk)
        labels = {key: model[key] for key in ("known", "stage")}
    if plans["joint"].keys() != plans["adjusted"].keys() or plans["wide"].keys() != plans["growth"].keys():
        raise ValueError("重排不得改变观察日")
    changed = {}
    for key, baseline in (("adjusted", "joint"), ("wide", "growth")):
        changed[key] = sum(rows[0]["code"] != plans[baseline][d][0]["code"] for d, rows in plans[key].items())
    rows, records = evaluate(plans, lookup, Tape(raw), labels, prior)
    return dict(revision="loss-26", source=PREVIOUS, end=END, folds=folds,
                model=hashlib.sha256((root / RISK_FILE).read_bytes()).hexdigest(), changed=changed,
                qualified=qualifies(rows), plans=plans, results=rows, records=records)


if __name__ == "__main__":
    save(study(DATA), DATA)
