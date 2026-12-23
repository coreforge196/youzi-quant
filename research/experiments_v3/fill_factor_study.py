"""实验 82 正式入选池的三组因子对照。仅离线研究，保留全部通过和失败组合。"""
import hashlib
import json
from pathlib import Path

import numpy as np

from anticipate import Tape
from fill_factor_inputs import FILENAME
from fill_factors import LEADER, MONEY, START, activity, leadership
from leader_features import load_snapshots
from period_rank import INPUTS, evaluate
from speed_train import DATA, END, dataset
from strength_timing import rolling
from weak_sector import DIGESTS, exception
from youzi_quant.services.flow_score import rank
from youzi_quant.services.flow_selection import quarter
from youzi_quant.services.flow_strength import measure


def admitted(raw: dict, sample: dict, official: dict, snaps: np.ndarray, mapping: np.ndarray) -> dict:
    """按季初已经确定的来源恢复当日候选。只允许在原名单内选择。"""
    allocation = json.loads(Path(__file__).with_name("strength_switch_70.json").read_bytes())["allocation"]
    t, c, x = sample["times"], sample["stocks"], sample["matrix"]
    tags = raw["codes"][c]
    pools = {}
    for i in np.unique(t[raw["days"][t] >= "2019"]):
        day = str(raw["days"][i])
        lo, hi = np.searchsorted(t, [i, i+1])
        indices = np.arange(lo, hi)
        breadth = np.float32(x[lo, INPUTS.index("breadth")])
        if breadth <= .5:
            allowed = exception(breadth, x[indices, INPUTS.index("industry")].astype(np.float32))
            indices = indices[allowed & (sample["weak"][indices] > 0)]
            learned = False
        else:
            indices = indices[sample["original"][indices,1] > 0]
            learned = allocation[quarter(day)]["source"] == "learned"
            if learned and indices.size:
                slot = np.searchsorted(snaps, day, side="left") - 1
                if slot < 0:
                    raise ValueError("缺少早于信号的行业快照")
                window = slice(i-19, i+1)
                bars = {k:raw[k][window] for k in ("close","prev","amount")}
                bars["valid"] = raw["status"][window] == 1
                evidence = measure(bars, mapping[slot], c[indices])
                indices = indices[[r["matched"] for r in evidence]]
        if not indices.size:
            continue
        if day not in official:
            raise ValueError(f"{day} 新增了不应存在的信号")
        order, = official[day]
        if order["size"] != len(indices) or order["code"] not in tags[indices]:
            raise ValueError(f"{day} 还原名单数量或首名不符")
        if not learned:
            values = sample["original"][indices].copy()
            if breadth <= .5:
                values[:, 1] = values[:, 3] = sample["weak"][indices]
            winner = rank(tags[indices], x[indices], values)[0]
            if tags[indices[winner]] != order["code"]:
                raise ValueError(f"{day} 原排序不符")
        first = indices[tags[indices] == order["code"]]
        others = indices[tags[indices] != order["code"]]
        pools[day] = np.concatenate((first, others))
    if pools.keys() != official.keys():
        raise ValueError("正式首名覆盖日历发生变化")
    return pools


def select(pools: dict, codes: np.ndarray, prices: np.ndarray, scores: np.ndarray) -> tuple[dict, dict]:
    """首名同分保留原股，其他同分按代码，确认组拒绝后不补位。"""
    ranked, confirmed = {}, {}
    for day, ix in pools.items():
        if not np.isfinite(scores[ix]).all():
            raise ValueError("当日预测缺失")
        chosen = ix[np.lexsort((codes[ix], ix != ix[0], -scores[ix]))[0]]
        for plan, row in ((ranked,chosen), (confirmed,ix[0])):
            if plan is confirmed and scores[row] <= 0:
                continue
            plan[day] = [dict(day=day, code=str(codes[row]), price=round(float(prices[row]),2),risk=3)]
    return ranked, confirmed


def failed(row: dict, controls: list[dict]) -> list[str]:
    """每段按同一条件判定，不能用另一段的收益抵消失败。"""
    reasons = []
    if row["closed"] < 30:
        reasons.append("平仓不足30笔")
    if row["stress"] <= 0 or row["trimmed"] <= 0:
        reasons.append("压力测试未通过")
    for field, label in (("total","累计净收益"),("win","胜率"),("drawdown","最大回撤")):
        if row[field] is None or any(row[field] <= other[field] for other in controls):
            reasons.append(label+"未改善")
    return reasons


def train_versions(raw: dict, data: dict, original: dict, pools: dict, extra: dict) -> tuple[dict, dict]:
    """固定标签、训练时界、日期权重和策略参数，单组及合并各训练 32 季。"""
    t, c, x = data["times"], data["stocks"], data["matrix"]
    controls = {"official":original}
    versions = {"control":(), "money":(MONEY,), "leader":(LEADER,),
                "start":(START,), "combined":(MONEY,LEADER,START)}
    training = {}
    expected = json.loads(Path(__file__).with_name("period_sector_82.json").read_bytes())
    for name, groups in versions.items():
        matrix = np.column_stack([x] + [extra[key] for key in groups])
        fields = INPUTS + sum(groups, ())
        scores, meta = rolling(raw["days"], t, matrix, data["known"], data["target"], fields)
        if meta["folds"] != expected["training"]["week"]["folds"]:
            raise ValueError("训练或预测行数、时界不符")
        training[name] = meta
        ranked, confirmed = select(pools, raw["codes"][c], x[:,0], scores)
        controls[name+"_rank"] = ranked
        controls[name+"_confirm"] = confirmed
        print(name, meta["tested"], len(ranked), len(confirmed), flush=True)
    return controls, training


def study(root: Path) -> dict:
    """全部信号先生成，再做有限资金回放。"""
    blob = root / FILENAME
    digest = hashlib.sha256(blob.read_bytes()).hexdigest()
    if digest != "9a3f7812b504c0d8e428071e3e10568dacc401813ee851d9b9183b0cf9928f61":
        raise ValueError("实验 82 输入与首次复核的版本不同")
    with (root / "anticipate-19.npz").open("rb") as src:
        if hashlib.file_digest(src,"sha256").hexdigest() != DIGESTS["anticipate-19.npz"]:
            raise ValueError("实验 19 时点行情已变化")
    with np.load(blob,allow_pickle=False) as saved:
        data = dict(saved)
    original = json.loads(str(data.pop("fill")))
    raw = dataset(root)
    snaps, mapping = load_snapshots(root/"ashare_pit.duckdb", raw["codes"], END)
    pools = admitted(raw, data, original, snaps, mapping)
    print("正式池复核", len(pools), sum(map(len,pools.values())), flush=True)
    t, c = data["times"], data["stocks"]
    money, launch = activity(raw, t, c)
    leader = leadership(raw, t, c, snaps, mapping)
    plans, training = train_versions(raw, data, original, pools, {MONEY:money, START:launch, LEADER:leader})
    windows = evaluate(Tape(raw), plans)
    benchmark = json.loads(Path(__file__).with_name("period_sector_82.json").read_bytes())
    failures = {}
    for window, results in windows.items():
        if results["official"] != benchmark["windows"][window]["fill"]:
            raise ValueError("原正式账户回放不一致")
        if window == "full":
            continue
        failures[window] = {}
        for name, report in results.items():
            if name == "official":
                continue
            ctrl = [results["official"]["summary"]]
            if not name.startswith("control"):
                ctrl.append(results["control_"+name.split("_")[1]]["summary"])
            failures[window][name] = failed(report["summary"], ctrl)
    passed = {key:all(not segment[key] for segment in failures.values()) for key in failures["early"]}
    swaps = {k:sum(v[d][0]["code"] != original[d][0]["code"] for d in v) for k,v in plans.items()}
    return dict(revision="fill-factors-v1", digest=digest,
                samples=len(t), missing_sector=int(np.isnan(leader[:,0]).sum()),
                candidates=sum(map(len,pools.values())), multi=sum(len(v)>1 for v in pools.values()),
                swaps=swaps, training=training, windows=windows, failures=failures, passed=passed,
                daily={name:{day:orders[0]["code"] for day,orders in plan.items()} for name,plan in plans.items()})


if __name__ == "__main__":
    report = study(DATA)
    payload = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2).encode()
    path = DATA / "fill-factors-v1.json"
    if not path.exists():
        with path.open("xb") as out:
            out.write(payload)
    elif path.read_bytes() != payload:
        raise ValueError("已有不同研究结果，保留原件")
    print(report["passed"])
