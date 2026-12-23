"""对齐冻结首名与成熟标签，逐季训练情绪和强股阶段模型。"""

import hashlib
import json
from pathlib import Path

import numpy as np
from cycle_phase import MOOD, STAGE, environment, stages
from fill_factor_inputs import FILENAME
from fill_factor_study import admitted, select
from fill_factors import LEADER, START, activity, leadership
from first_board_inputs import EXAMPLES
from leader_features import load_snapshots
from period_rank import INPUTS
from speed_train import DATA, END
from start_exit_train import REFERENCE, frozen, save
from strength_timing import rolling

FILE = "cycle-phase-train-v1.json"
MODEL = "research-cycle-phase-2026Q4.txt"
BASE = INPUTS + START


def train(root: Path) -> dict:
    """四组使用相同股票日、结算日期和回归目标，只改变输入列。"""
    ref, tape = frozen(root)
    raw = tape.raw
    path = root / FILENAME
    if hashlib.sha256(path.read_bytes()).hexdigest() != ref["digest"]:
        raise ValueError("冻结输入变化")
    with np.load(path, allow_pickle=False) as archive:
        data = dict(archive)
    t, c, x = data["times"], data["stocks"], data["matrix"]
    if np.isin(raw["codes"][c], list(EXAMPLES)).any():
        raise ValueError("原研究样本含留出股")
    snaps, mapping = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    pools = admitted(raw, data, json.loads(str(data["fill"])), snaps, mapping)
    _, launch = activity(raw, t, c)
    base = np.column_stack((x, launch))
    phase, market = environment(raw)
    stage = stages(raw, t, c)
    if not np.isfinite(stage).all():
        raise ValueError("训练阶段日线不可比")
    stock = np.column_stack((leadership(raw, t, c, snaps, mapping), stage))
    training = {}
    daily = {"official": ref["daily"]["official"]}
    models = []
    for name, fields, inputs in (
        ("start_rank", BASE, base),
        ("mood", BASE + MOOD, np.column_stack((base, market[t]))),
        ("leader", BASE + LEADER + STAGE, np.column_stack((base, stock))),
        (
            "joint",
            BASE + MOOD + LEADER + STAGE,
            np.column_stack((base, market[t], stock)),
        ),
    ):
        scores, meta = rolling(
            raw["days"],
            t,
            inputs,
            data["known"],
            data["target"],
            fields,
            last_models=models if name == "joint" else None,
        )
        if len(meta["folds"]) != 32 or (
            training and meta["folds"] != training["start_rank"]["folds"]
        ):
            raise ValueError("季度样本未对齐")
        picks, _ = select(pools, raw["codes"][c], x[:, 0], scores)
        chosen = {d: r[0]["code"] for d, r in picks.items()}
        if name == "start_rank" and (
            meta["scores_sha256"] != ref["training"]["start"]["scores_sha256"]
            or chosen != ref["daily"][name]
            or len(chosen) != 646
        ):
            raise ValueError("原启动排序或评分未复现")
        training[name] = meta
        daily[name] = chosen
        print(
            name,
            meta["tested"],
            meta["folds"][-1],
            sum(chosen[d] != daily["start_rank"][d] for d in picks),
            flush=True,
        )
    blob = models[0].encode()
    save(root / MODEL, blob)
    return {
        "source": REFERENCE,
        "digest": hashlib.sha256(blob).hexdigest(),
        "training": training,
        "daily": daily,
        "phase": phase.tolist(),
        "admitted": {
            d: raw["codes"][c[indices]].tolist() for d, indices in pools.items()
        },
    }


if __name__ == "__main__":
    save(
        DATA / FILE,
        json.dumps(train(DATA), ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
