"""核对应用按日读取的末季强势排名与历史实验，不使用今天的在市名单。"""
import json
from pathlib import Path

import numpy as np

from desk_study import prepare
from eligible_rank import train
from leader_features import load_snapshots
from speed_train import DATA, END
from strength_rank import STRONG_FIELDS, strong_inputs
from strength_retrain import START, rerank
from youzi_quant.services import strength_preview


def verify(root: Path) -> dict:
    """重算每个信号日全部正式强势分数，弱市额外观察分不作回测。"""
    sample = prepare(root)
    raw = sample.tape.raw
    days = raw["days"]
    snaps, mapping = load_snapshots(root / "ashare_pit.duckdb", raw["codes"], END)
    daily = json.loads(Path(__file__).with_name("strength_59.json").read_bytes())["daily"]
    rows, x = strong_inputs(sample, snaps, mapping, daily)
    times = sample.times[rows]
    values, meta = train(days, times, x, sample.known[rows], sample.growth[rows], fields=STRONG_FIELDS)
    if meta != json.loads(Path(__file__).with_name("strength_rank_60.json").read_bytes())["training"]:
        raise ValueError("原版训练摘要不同")
    choices = rerank(sample, rows, values)
    count = firsts = sessions = 0
    for t in np.flatnonzero(days >= START):
        day = str(days[t])
        # 只取历史该日有记录的证券，停牌、风险等继续由应用的历史截面过滤。
        listed = set(raw["codes"][raw["status"][t] != 0])
        _, board = strength_preview.preview(root, day, listed)
        expected = {str(raw["codes"][sample.stocks[rows[i]]]): values[i] for i in np.flatnonzero(times == t)}
        actual = board.items if board.breadth > .5 else []
        if set(expected) != {row.code for row in actual} or len(expected) != len(actual):
            raise ValueError(f"{day} 模型入选范围不同")
        if actual:
            if actual[0].code != choices[day][0]["code"]:
                raise ValueError(f"{day} 首名不同")
            np.testing.assert_allclose([row.score for row in actual], [expected[row.code] for row in actual],
                                       atol=1e-12, rtol=0)
            firsts += 1
        sessions += 1
        count += len(actual)
    if count != meta["folds"][-1]["test"]:
        raise ValueError("末季评分条数未核对完毕")
    return dict(end=END, sessions=sessions, signal_days=firsts, scores=count)


if __name__ == "__main__":
    print(json.dumps(verify(DATA)))
