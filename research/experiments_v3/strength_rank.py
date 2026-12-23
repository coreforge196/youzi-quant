"""实验 60。只在强势蓄势股中学习同日排序，不向账户发布。"""
from collections import defaultdict
import json
from pathlib import Path

import numpy as np

from balanced_rank import FIELDS
from desk_study import Sample, account, failures, prepare
from eligible_rank import TEST_QUARTERS, WINDOWS, train
from leader_features import load_snapshots
from speed_train import DATA, END
from strength_gate import evidence_by_day
from weak_sector import orders

STRONG_FIELDS = FIELDS + ("burst_days", "amount5_yi", "from_high20", "peer_fraction")


def strong_inputs(sample: Sample, snapshots: np.ndarray, mapping: np.ndarray,
                  reference: dict) -> tuple[np.ndarray, np.ndarray]:
    """逐日核对实验 59 的强势数量及已存在的两个量价因子，不重复加入。"""
    tape = sample.tape
    raw = tape.raw
    pools = defaultdict(list)
    for t, c in zip(sample.times, sample.stocks, strict=True):
        pools[str(raw["days"][t])].append(str(raw["codes"][c]))
    if pools.keys() != reference.keys():
        raise ValueError("信号日未对齐")
    selected, extra = [], []
    offset = 0
    for day, codes, evidence in evidence_by_day(tape, pools, snapshots, mapping):
        if sum(row["matched"] for row in evidence) != reference[day]:
            raise ValueError("强势候选未复现")
        for i, row in enumerate(evidence, offset):
            if not row["matched"]:
                continue
            active = sample.matrix[i, FIELDS.index("active_days")]
            r20 = sample.matrix[i, FIELDS.index("r20")]
            if active != row["active_days"] or abs(float(r20) - row["return20"]) > 1e-6:
                raise ValueError("强势股量价特征未对齐")
            selected.append(i)
            extra.append((row["burst_days"], row["amount5"], row["distance"],
                          row["industry_rank"] / row["industry_size"]))
        offset += len(codes)
    if not selected or offset != len(sample.times) or not np.isfinite(extra).all():
        raise ValueError("强势股因子缺失")
    return np.asarray(selected), np.column_stack((sample.matrix[selected], extra))


def study(sample: Sample, root: Path) -> dict:
    """每季仅传入当时已结算的强势组，复现原排序及两个近段账户。"""
    raw = sample.tape.raw
    days = raw["days"]
    snaps, mapping = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    reference = json.loads(Path(__file__).with_name("strength_59.json").read_text(encoding="utf-8"))
    rows, matrix = strong_inputs(sample, snaps, mapping, reference["daily"])
    times = sample.times[rows]
    scores, training = train(days, times, matrix, sample.known[rows], sample.growth[rows], fields=STRONG_FIELDS)
    test = days[times] >= TEST_QUARTERS[0]
    tested = rows[test]
    dates = days[times[test]]
    codes = raw["codes"][sample.stocks[tested]]
    x = sample.matrix[tested]
    values = sample.scores[tested].copy()
    strong = orders(dates, codes, x, values)[0]["flow"]
    values[:, 3] = scores[test]
    learned = orders(dates, codes, x, values)[0]["flow"]
    if strong.keys() != learned.keys() or any(strong[d][0]["size"] != learned[d][0]["size"] for d in strong):
        raise ValueError("强势股同日入围池改变")
    segments = {}
    for start, stop in WINDOWS:
        cal = days[(days >= start) & (days < stop)].tolist()
        original = account(cal, sample.tape, sample.plan)
        filtered = account(cal, sample.tape, strong)
        ranked = account(cal, sample.tape, learned)
        if start in reference["segments"]:
            prior = reference["segments"][start]["strong"]
            if (filtered["total"] != prior["standard"]["total"] or filtered["stress"] != prior["stress"]["total"]
                    or filtered["trimmed"] != prior["trimmed"]["total"]):
                raise ValueError("强势首名账户未复现")
        failed = failures(original, filtered, ranked, review=False)
        if ranked["accelerated"] * filtered["closed"] < filtered["accelerated"] * ranked["closed"]:
            failed.append("加速盈利占比低于强势池原排序")
        changed = sum(learned[d][0]["code"] != strong[d][0]["code"] for d in cal if d in strong)
        multi = sum(strong[d][0]["size"] > 1 for d in cal if d in strong)
        segments[start] = dict(base=original, strong=filtered, learned=ranked, failed=failed,
                               multi=multi, changed=changed)
    return dict(revision="strength-rank-60", end=END, training=training, segments=segments,
                passed=all(not segments[start]["failed"] for start, _ in WINDOWS[:2]))


if __name__ == "__main__":
    print(json.dumps(study(prepare(DATA), DATA), ensure_ascii=False, allow_nan=False, indent=2))
