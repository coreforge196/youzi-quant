"""独立核对全部展示股票的表现，避免用首名账户代表其余股票。"""
import json
from statistics import mean

import numpy as np

from anticipate import Tape
from desk_replay import MissingExitError, replay_desk
from period_rank import event_labels
from speed_train import DATA, dataset
from wave_study import rankings, rolling, samples
from youzi_quant.services import wave


def stats(outcomes: list[float | str]) -> dict:
    """只按实际已结算交易计算事件胜率和均值，单列未买与未结原因。"""
    nets = [n for n in outcomes if isinstance(n, float)]
    return dict(hits=len(outcomes), closed=len(nets), skipped=outcomes.count("skipped"),
                open=outcomes.count("open"), missing=outcomes.count("missing"),
                win=100*sum(n > 0 for n in nets)/len(nets) if nets else None,
                average=mean(nets) if nets else None)


def outcome(days: list[str], tape: Tape, order: dict) -> float | str:
    """信号后缺失或暂未结算不当作空仓。"""
    if len(days) < 2:
        return "open"
    try:
        for end in (12, len(days)):
            run = replay_desk(days[:end], {days[0]: [order]}, tape)
            if run["trades"]:
                return float(run["trades"][0]["net"])
            if not run["remaining"]:
                return "skipped"
    except MissingExitError:
        return "missing"
    return "open"


def compare() -> dict:
    """按原时界复算每日模型排名，各股票日的独立成交仅核算一次。"""
    raw = dataset(DATA)
    t, c, x = samples(raw)
    days, codes = raw["days"], raw["codes"][c]
    calendar = days.tolist()
    tape = Tape(raw)
    labels = [event_labels(tape, calendar, i, j) for i,j in zip(t.tolist(), c.tolist(), strict=True)]
    known, _, _, y = map(np.asarray, zip(*labels, strict=True))
    scores, _, _ = rolling(days, t, known, y, x)
    picks = rankings(days, codes, t, x, scores)
    report = {}
    for start, stop in (("2019","2024"), ("2024","2027")):
        indices = np.flatnonzero((days[t] >= start) & (days[t] < stop))
        end = int(np.searchsorted(days, stop))
        results = {}
        for i in indices:
            order = dict(day=str(days[t[i]]), code=str(codes[i]), price=round(float(x[i,0]),2), risk=3)
            results[i] = outcome(calendar[t[i]:end], tape, order)
        groups = {}
        for k, name in enumerate((*wave.NAMES, "并集")):
            pool = indices[x[indices,k-3]>0] if k < 3 else indices
            others = [i for i in pool if picks[name]["model"][days[t[i]]][0]["code"] != codes[i]]
            groups[name] = dict(all=stats([results[i] for i in pool]), others=stats([results[i] for i in others]))
        report[start] = groups
    return report


if __name__ == "__main__":
    print(json.dumps(compare(), ensure_ascii=False, indent=2, allow_nan=False))
