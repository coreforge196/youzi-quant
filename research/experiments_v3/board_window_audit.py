"""首板验证后的样本时界诊断。保留首轮研究文件与失败结果。"""

import hashlib
import json
from pathlib import Path

import numpy as np
from anticipate import Tape
from board_window_study import observable, study
from board_window_train import OUTPUT, event
from desk_replay import replay_desk
from fill_factor_inputs import FILENAME
from fill_factor_study import admitted, select
from fill_factors import START, activity
from leader_features import load_snapshots
from period_rank import INPUTS, WINDOWS
from speed_train import DATA, END
from start_exit_study import orders
from start_exit_train import frozen, save
from strength_timing import rolling


def supplement(
    t: np.ndarray, end: np.ndarray, target: np.ndarray, events: np.ndarray, n: int
) -> dict:
    """只在原成交期内可确认的首板加权，卖出以后的价格不能改变原结算日标签。"""
    offset, _, caught = events.T
    confirmed = (offset > 0) & (t + offset <= end) & (caught > 0) & (end < n)
    weighted = target + ((target > 0) & confirmed)
    delayed = np.minimum(n, np.maximum(end, t + 3))
    return {
        "delay": (delayed, target),
        "retain": (end, weighted),
        "retain_delay": (delayed, weighted),
    }


def train(root: Path) -> dict:
    """相同输入下检查样本数量变化，末季模型不进入应用。"""
    ref, tape = frozen(root)
    path = root / FILENAME
    if hashlib.sha256(path.read_bytes()).hexdigest() != ref["digest"]:
        raise ValueError("补充训练输入异常")
    with np.load(path, allow_pickle=False) as archive:
        data = dict(archive)
    raw = tape.raw
    t, c, x = data["times"], data["stocks"], data["matrix"]
    snapshots, mapping = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    pools = admitted(raw, data, json.loads(str(data["fill"])), snapshots, mapping)
    _, launch = activity(raw, t, c)
    matrix = np.column_stack((x, launch))
    events = np.array(
        [event(tape, i, j) for i, j in zip(t.tolist(), c.tolist(), strict=True)],
        dtype=int,
    )
    extra, training = {}, {}
    cases = supplement(t, data["known"], data["target"], events, len(raw["days"]))
    for name, (known, target) in cases.items():
        scores, meta = rolling(raw["days"], t, matrix, known, target, INPUTS + START)
        selected, _ = select(pools, raw["codes"][c], x[:, 0], scores)
        extra[name] = {d: r[0]["code"] for d, r in selected.items()}
        training[name] = meta
        print(name, meta["folds"][-1], flush=True)
    if (
        training["retain"]["folds"] != ref["training"]["start"]["folds"]
        or training["delay"]["folds"] != training["retain_delay"]["folds"]
    ):
        raise ValueError("额外对照未匹配相同训练样本")
    return {"daily": extra, "training": training}


def attribute(
    tape: Tape, days: list[str], plan: dict, observations: dict, row: dict
) -> dict:
    """按成交汇总人民币损益，未持有到首板的各类交易统一放在其余组。"""
    run = replay_desk(days, plan, tape, record_actions=True)
    if run["trades"] != row["trades"]:
        raise ValueError("账户交易不一致")
    holding = {r["day"] for r in run["ledger"] if r["holding"]}
    captured = set()
    for i, d in enumerate(days):
        if d in plan:
            record = observations[d][plan[d][0]["code"]]
            if record["caught"] and observable(record, len(days) - i - 1):
                captured.add(d)
    closed = {t["signal"] for t in run["trades"]}
    blocked = captured & holding
    pending = captured - closed - blocked
    if (
        len(pending) > run["remaining"]
        or len(captured & closed) != row["events"]["account"]
        or blocked & closed
    ):
        raise ValueError("捕捉与仓位未对平")
    gains = [t["profit"] for t in run["trades"] if t["signal"] in captured]
    return {
        "blocked": len(blocked),
        "pending": len(pending),
        "won": sum(p > 0 for p in gains),
        "profit": round(sum(gains), 2),
        "other": round(run["realized"] - sum(gains), 2),
    }


def audit(root: Path) -> dict:
    """复现首轮，再核对所有账户可捕捉却未结的信号。"""
    trained = train(root)
    result = study(root, trained["daily"])
    original = json.loads((root / "board-window-results-v1.json").read_bytes())
    data = json.loads((root / OUTPUT).read_bytes())
    data["daily"].update(trained["daily"])
    _, tape = frozen(root)
    for window, start, stop in WINDOWS:
        days = [d for d in tape.raw["days"].tolist() if start <= d < stop]
        for method, row in result["windows"][window].items():
            if (
                method not in trained["daily"]
                and row != original["windows"][window][method]
            ):
                raise ValueError("首轮未复现")
            plan = orders(tape, data["daily"][method])
            row["attribution"] = attribute(tape, days, plan, data["observations"], row)
    result["supplement"] = trained
    return result


if __name__ == "__main__":
    result = audit(DATA)
    save(
        DATA / "board-window-audit-v1.json",
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    print(result["passed"])
