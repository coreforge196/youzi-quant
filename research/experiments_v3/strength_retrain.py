"""实验 61。对照冻结的强中择优，只在训练端限制大额正收益。"""
import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from desk_study import Sample, account, failures, prepare
from eligible_rank import TEST_QUARTERS, WINDOWS, train
from leader_features import load_snapshots
from leader_train import fit_regression, relative_targets
from speed_train import DATA, END
from strength_rank import STRONG_FIELDS, strong_inputs
from weak_sector import orders

START = "2026-10-01"
QUARTER = "2026Q4"
CAP = 100 * math.log1p(.05)


def model_package(days: np.ndarray, times: np.ndarray, x: np.ndarray, known: np.ndarray,
                  growth: np.ndarray, scores: np.ndarray, meta: dict) -> bytes:
    """仅导出已核对的实验 60 末季模型，导出过程不访问个人模拟账户。"""
    fold = meta["folds"][-1]
    if fold["start"] != START or fold["last"] >= START or str(days[-1]) != END:
        raise ValueError("强中择优模型不属于核验季度")
    begin = np.searchsorted(days, START)
    left = np.searchsorted(times, begin)
    rows, targets, weights = relative_targets(times[:left], known[:left], growth[:left], begin)
    if fold["count"] != len(rows) or days[known[rows].max()] != fold["last"]:
        raise ValueError("末季训练记录或时界不符")
    predicted, model = fit_regression(x[:left], rows, targets, weights, STRONG_FIELDS, x[left:])
    np.testing.assert_allclose(predicted, scores[left:], rtol=0, atol=1e-12)
    payload = dict(revision="strength-rank-60", quarter=QUARTER, start=START,
                   trained_through=fold["last"], samples=len(rows), dates=fold["dates"], model=model)
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def write_once(path: Path, blob: bytes) -> str:
    """相同文件可复核，不覆盖已存在的另一份模型。"""
    if not path.exists():
        with path.open("xb") as f:
            f.write(blob)
    if path.read_bytes() != blob:
        raise ValueError("本机已有不同内容的强中择优模型")
    return hashlib.sha256(blob).hexdigest()


def rerank(sample: Sample, rows: np.ndarray, scores: np.ndarray) -> dict:
    """仅在相同的强势入围组中改最后一列，其余同分条件不变。"""
    raw = sample.tape.raw
    dates = raw["days"][sample.times[rows]]
    valid = dates >= TEST_QUARTERS[0]
    tested = rows[valid]
    values = sample.scores[tested].copy()
    values[:, 3] = scores[valid]
    codes = raw["codes"][sample.stocks[tested]]
    return orders(dates[valid], codes, sample.matrix[tested], values)[0]["flow"]


def study(root: Path, *, export: bool = False) -> dict:
    """复现两组对照后再核算挑战组，不能靠测试期涨幅决定训练样本。"""
    reference = json.loads(Path(__file__).with_name("strength_rank_60.json").read_bytes())
    daily = json.loads(Path(__file__).with_name("strength_59.json").read_bytes())["daily"]
    sample = prepare(root)
    raw = sample.tape.raw
    days = raw["days"]
    snaps, mapping = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    rows, x = strong_inputs(sample, snaps, mapping, daily)
    times, known, growth = sample.times[rows], sample.known[rows], sample.growth[rows]
    scores, meta = train(days, times, x, known, growth, fields=STRONG_FIELDS)
    if meta != reference["training"]:
        raise ValueError("原模型训练窗口、模型或预测摘要有变化")
    blob = model_package(days, times, x, known, growth, scores, meta)
    trial_scores, trial_meta = train(days, times, x, known, np.minimum(growth, CAP), fields=STRONG_FIELDS)
    if meta["folds"] != trial_meta["folds"]:
        raise ValueError("盈利限幅改变了训练样本")
    results = compare(sample, rows, scores, trial_scores, reference)
    digest = hashlib.sha256(blob).hexdigest()
    if export:
        write_once(root / f"strength-{QUARTER}.json", blob)
    return dict(revision="strength-cap-61", end=END, original_package=digest, training=trial_meta,
                segments=results, passed=all(not results[y]["failed"] for y, _ in WINDOWS[:2]))


def compare(sample: Sample, rows: np.ndarray, scores: np.ndarray, trial_scores: np.ndarray,
            reference: dict) -> dict:
    """各轮沿用同一账户、对照与通过条件。"""
    old = rerank(sample, rows, scores)
    new = rerank(sample, rows, trial_scores)
    if old.keys() != new.keys() or any(old[d][0]["size"] != new[d][0]["size"] for d in old):
        raise ValueError("正式强势池不同")
    days = sample.tape.raw["days"]
    results = {}
    for start, stop in WINDOWS:
        cal = days[(days >= start) & (days < stop)].tolist()
        base = account(cal, sample.tape, sample.plan)
        previous = account(cal, sample.tape, old)
        expected = reference["segments"][start]
        if base != expected["base"] or previous != expected["learned"]:
            raise ValueError("原量价或强中择优账户未对平")
        trial = account(cal, sample.tape, new)
        failed = failures(base, previous, trial, review=False)
        if trial["accelerated"] * previous["closed"] < previous["accelerated"] * trial["closed"]:
            failed.append("加速盈利占比低于强中择优")
        changed = sum(old[d][0]["code"] != new[d][0]["code"] for d in cal if d in old)
        results[start] = dict(base=base, previous=previous, trial=trial, changed=changed, failed=failed)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--export", action="store_true", help="仅导出实验 60 的独立观察模型")
    print(json.dumps(study(DATA, export=parser.parse_args().export), ensure_ascii=False, allow_nan=False, indent=2))
