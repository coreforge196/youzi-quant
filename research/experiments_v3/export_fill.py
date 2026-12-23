"""导出已核对的实验 82 末季模型，只写入本地数据目录。"""

import hashlib
import json
import sys
from pathlib import Path

from period_sector import reproduce
from speed_train import DATA
from youzi_quant.services import flow_score, strength_preview


def export(root: Path, target: Path) -> str:
    """训练摘要、逐季分数指纹和各窗口账本全部一致后才允许发布。"""
    saved = []
    result, _, _, _ = reproduce(root, last_models=saved)
    reference = json.loads(Path(__file__).with_name("period_sector_82.json").read_bytes())
    if json.loads(json.dumps(result, allow_nan=False)) != reference or len(saved) != 2:
        raise ValueError("实验 82 未复现")
    allocation = json.loads(Path(__file__).with_name("strength_switch_70.json").read_bytes())["allocation"]
    version = "2026Q4"
    folds = [result["training"][k]["folds"][-1] for k in ("week", "month")]
    if allocation[version] != {"source": "learned", "through": "2026-09-30"} or any(
        f["start"] != "2026-10-01" or f["last"] >= f["start"] for f in folds
    ):
        raise ValueError("当季来源或时界不符")
    pack = {
        "revision": "period-sector-82",
        "quarter": version,
        "source": allocation[version]["source"],
        "through": allocation[version]["through"],
        "trained_through": max(f["last"] for f in folds),
        "flow": flow_score.DIGESTS[version],
        "strength": strength_preview.PACKAGES[version],
        "week": saved[0],
        "month": saved[1],
    }
    blob = json.dumps(pack, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    with target.open("xb") as out:
        out.write(blob)
    return hashlib.sha256(blob).hexdigest()


if __name__ == "__main__":
    print(export(DATA, Path(sys.argv[1])))
