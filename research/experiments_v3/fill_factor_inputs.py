"""先完整复现实验 82，再为三组因子训练导出独立、无成交后筛选的输入。"""
import io
import json
from pathlib import Path

import numpy as np

from period_sector import reproduce
from speed_train import DATA

FILENAME = "fill-factor-inputs-v1.npz"


def prepare(root: Path) -> None:
    """校验原信号与标签时界，允许相同内容复核，不覆盖不同结果。"""
    expected = json.loads(Path(__file__).with_name("period_sector_82.json").read_bytes())
    report, tape, plans, data = reproduce(root, factor_inputs=True)
    if json.loads(json.dumps(report, allow_nan=False)) != expected:
        raise ValueError("实验 82 未复现")
    print("原策略复现通过，核对完整成交标签", flush=True)
    days = tape.raw["days"]
    known, growth = data["known"], data.pop("growth")
    if not np.array_equal(np.isfinite(growth), known < len(days)):
        raise ValueError("未知结局标记异常")
    scores = data.pop("period_scores")
    payload = io.BytesIO()
    np.savez(payload, **data, target=np.sign(growth), weak=np.minimum(scores["week"], scores["month"]),
             fill=json.dumps(plans["fill"], allow_nan=False, sort_keys=True))
    path = root / FILENAME
    if not path.exists():
        with path.open("xb") as out:
            out.write(payload.getvalue())
    elif path.read_bytes() != payload.getvalue():
        raise ValueError("已存在不同输入，不覆盖")
    print("核对完成", len(known), len(plans["fill"]))


if __name__ == "__main__":
    prepare(DATA)
