"""同股票日、同一结算时界，对比量价与行业信息。"""

import hashlib
import json
from pathlib import Path

import numpy as np
from coil_train import rank
from period_rank import event_labels
from recovery_inputs import FIELDS, GROUPS, factors, pool, volumes
from speed_train import DATA
from start_exit_train import REFERENCE, frozen, save
from strength_timing import rolling

FILE = "recovery-train-v1.json"
MODEL = "research-recovery-2026Q4.txt"


def train(root: Path) -> dict:
    """不依赖未来能否入场构建候选，已知时界由原撮合实际退出决定。"""
    _, tape = frozen(root)
    raw = tape.raw
    days = raw["days"]
    print("核对历史成交量", flush=True)
    raw["volume"] = volumes(root, raw)
    t, c, x = pool(raw)
    print("股票日", len(t), "代码", len(np.unique(c)), flush=True)
    matrix = factors(root, raw, t, c, x)
    calendar = days.tolist()
    labels = [
        event_labels(tape, calendar, i, j)
        for i, j in zip(t.tolist(), c.tolist(), strict=True)
    ]
    known, _, _, growth = map(np.asarray, zip(*labels, strict=True))
    if not np.array_equal(known < len(days), np.isfinite(growth)):
        raise ValueError("成熟日期与净增长标签不一致")
    print("已结算", int(np.isfinite(growth).sum()), flush=True)
    daily = {}
    meta = {}
    models = []
    for name, fields in GROUPS.items():
        columns = [FIELDS.index(k) for k in fields]
        scores, stats = rolling(
            days,
            t,
            matrix[:, columns],
            known,
            growth,
            fields,
            last_models=models if name == "joint" else None,
        )
        if len(stats["folds"]) != 32 or (
            meta and stats["folds"] != meta["base"]["folds"]
        ):
            raise ValueError("季度样本未对齐")
        meta[name] = stats
        choice = rank(days, t, raw["codes"][c], x, scores)
        daily["amount"] = choice["amount"]
        daily[name] = choice["model"]
        daily[name + "_positive"] = choice["positive"]
        print(name, stats["folds"][-1], len(choice["positive"]), flush=True)
    payload = models[0].encode()
    save(root / MODEL, payload)
    outside = days[t] >= "2019"
    return {
        "source": REFERENCE,
        "meta": meta,
        "daily": daily,
        "digest": hashlib.sha256(payload).hexdigest(),
        "features_sha256": hashlib.sha256(matrix.tobytes()).hexdigest(),
        "rows": len(t),
        "tested": int(outside.sum()),
        "codes": len(np.unique(c[outside])),
        "unknown": int((known == len(days)).sum()),
        "missing_peers": int((outside & np.isnan(matrix[:, -1])).sum()),
    }


if __name__ == "__main__":
    result = train(DATA)
    save(
        DATA / FILE,
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
