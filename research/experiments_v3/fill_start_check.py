"""启动组仅在本地独立试算。复核季度排序，不注册模型或修改正式信号。"""
from datetime import date
import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np

from fill_factor_inputs import FILENAME
from fill_factor_study import select
from fill_factors import START, activity
from period_rank import INPUTS
from speed_train import DATA, dataset
from strength_timing import rolling
from youzi_quant.repositories.increment import Increment
from youzi_quant.services import fill_strategy, flow_score
from youzi_quant.services.flow_features import features
from youzi_quant.services.flow_selection import quarter


def rebuild(root: Path, reference: dict) -> bytes:
    """只保存与研究时逐季模型和所有预测摘要完全相同的末季模型。"""
    raw = dataset(root)
    source = root / FILENAME
    if hashlib.sha256(source.read_bytes()).hexdigest() != reference["digest"]:
        raise ValueError("样本与原对照不一致")
    with np.load(source,allow_pickle=False) as data:
        t = data["times"]
        _, launch = activity(raw,t,data["stocks"])
        matrix = np.column_stack((data["matrix"],launch))
        last = []
        _, meta = rolling(raw["days"],t,matrix,data["known"],data["target"],INPUTS+START,last_models=last)
    if json.loads(json.dumps(meta)) != reference["training"]["start"] or len(last) != 1:
        raise ValueError("启动训练或季度预测未复现")
    return last[0].encode()


def check_day(root: Path, day: str, model: lgb.Booster) -> tuple[str | None,str | None]:
    """使用当日已核验的主板、行业、在市状态和当时正式入围逻辑。"""
    if quarter(day) != "2026Q4" or model.feature_name() != list(INPUTS+START):
        raise ValueError("季度或因子不适用")
    pack, names, raw = flow_score._prepare(root,day)
    scope = {code for code,name in names.items() if name and "退" not in name}
    signal, items = fill_strategy.evaluate(root,day,scope)
    if not signal["pick"]:
        return None, None
    eligible = np.array([x["code"] for x in items if x["state"] == "eligible"])
    if len(eligible) != signal["eligible"] or eligible[0] != signal["pick"]["code"]:
        raise ValueError("原正式入口与候选不一致")
    codes, matrix, _, _ = features(*raw,pack["exclude"])
    x = matrix[np.searchsorted(codes,eligible)]
    bars, _, universe, _ = raw
    t = np.full(len(x),len(bars["close"])-1)
    _, launch = activity(dict(bars,status=bars["valid"]),t,np.searchsorted(universe,eligible))
    stamp = date.fromisoformat(day)
    prediction = model.predict(np.column_stack((x,np.full(len(x),stamp.weekday()),
                                                np.full(len(x),stamp.day),launch)),num_threads=2)
    study, _ = select({day:np.arange(len(x))},eligible,x[:,0],prediction)
    return str(eligible[0]),study[day][0]["code"]


def verify(root: Path) -> None:
    """先检查研究末段信号和对照，再保存独立文件。"""
    report = json.loads((root / "fill-factors-v1.json").read_bytes())
    blob = rebuild(root, report)
    model = lgb.Booster(model_str=blob.decode())
    market = Increment(root/"ashare_pit.duckdb")
    days, _ = market.window(date(2026,12,17),21)
    days.reverse()
    if len(days) != 21 or days[-1] != "2026-12-17":
        raise ValueError("末段日线不完整")
    for day in days:
        result = check_day(root,day,model)
        expected = tuple(report["daily"][key].get(day) for key in ("official","start_rank"))
        if result != expected:
            raise ValueError(f"{day} 首名复核不符")
        if result[0]:
            print(day, *result, flush=True)
    print("对齐日数",len(days))
    target = root/"research-fill-start-2026Q4.txt"
    if not target.exists():
        with target.open("xb") as out:
            out.write(blob)
    elif target.read_bytes() != blob:
        raise ValueError("已有不同的研究模型，保留原件")
    current = market.active_universe()
    if current and quarter(current[0]) == "2026Q4":
        print("最新核验日", current[0], check_day(root,current[0],model))


if __name__ == "__main__":
    verify(DATA)
