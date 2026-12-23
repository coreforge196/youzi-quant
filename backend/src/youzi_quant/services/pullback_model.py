"""独立子进程训练，完整验证后发布研究结果。模型不连接交易逻辑。"""
from collections.abc import Callable
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory

from youzi_quant.config import BASELINE, ROOT
from youzi_quant.repositories.training_archive import archive
from youzi_quant.services.model_strategies import STRATEGIES
from youzi_quant.services.weekly_performance import MONTH_TARGET, TARGET, monthly_performance, period_goals

LABELS = ["收盘价", "当日涨幅", "五日涨幅", "成交额", "五日均额", "成交额相对均额"]
SCRIPT = ROOT / "research" / "experiments_v3" / "train_pullback.py"
FILE = "pullback-v1.json"
CUTOFF = "2026-09-24"
REVISION = "rolling-12"


def needs_update(root: Path) -> bool:
    """只读文件头检测完整历史库上的模型升级，避免调度器不断加载全量模型。"""
    path = root / FILE
    if not path.exists():
        return True
    if not (root / "ashare_pit.duckdb").exists():
        return False
    with path.open("rb") as source:
        return not source.read(128).startswith(f'{{"revision": "{REVISION}",'.encode())


def features(price: float, change: float, five: float, amount: float, average: float) -> list[float]:
    """训练与后续观察共用，涨幅按百分点，金额按亿元。"""
    return [price, change, five, amount, average, amount/average]


def attach_periods(info: dict) -> None:
    """旧版连续账户用保存到分的净值曲线补月度统计，不修改历史归档或预测。"""
    full = info.get("full") or {}
    windows = [info, info.get("recent")]
    for period in [*full.get("periods", []), full.get("exploration")]:
        if period:
            windows.extend((period.get("history"), period.get("recent")))
    for window in windows:
        for row in (window or {}).get("results", []):
            if "goals" not in row:
                row.pop("reached", None)
    for key in ("account", "rotation"):
        account = full.get(key) or {}
        for row in account.get("results", []):
            if "monthly" not in row:
                prior = row["opening"]
                ledger = []
                for day, nav in zip(account["days"], row["curve"], strict=True):
                    ledger.append(dict(day=day, before=prior, nav=nav))
                    prior = nav
                row["monthly"] = monthly_performance(ledger)
            row["goals"] = period_goals(row["weekly"], row["monthly"])


def validate_account(account: dict, data_end: str, expected: int = 11) -> None:
    """确认训练标签、连续本金、逐周结果和整段损益一致才发布。"""
    if account["days"][-1] != data_end or any(f["last_label"] and f["last_label"] >= f["start"] for f in account["folds"]):
        raise ValueError("净收益模型的时点不一致")
    results = account["results"]
    normal = {r["strategy"] for r in results if not r["stress"]}
    stressed = {r["strategy"] for r in results if r["stress"]}
    if len(results) != expected*2 or len(normal) != expected or normal != stressed:
        raise ValueError("缺少账户对照")
    for row in results:
        weekly = row["weekly"]
        monthly = row["monthly"]
        periods = monthly["months"] + ([monthly["pending"]] if monthly["pending"] else [])
        if (weekly["target"] != TARGET or monthly["target"] != MONTH_TARGET
                or monthly["count"] != len(monthly["months"])
                or monthly["hits"] != sum(m["reached"] for m in monthly["months"])
                or sum(m["days"] for m in periods) != len(account["days"])
                or abs(sum(m["profit"] for m in periods) - row["profit"]) > .01
                or row["goals"] != period_goals(weekly, monthly)):
            raise ValueError("账户周月目标与净值不一致")
        complete = weekly["weeks"]
        periods = complete + ([weekly["pending"]] if weekly["pending"] else [])
        if weekly["count"] != len(complete) or weekly["hits"] != sum(w["reached"] for w in complete):
            raise ValueError("周收益达标统计不一致")
        if len(row["curve"]) != len(account["days"]) or sum(w["days"] for w in periods) != len(account["days"]):
            raise ValueError("账户净值交易日不完整")
        if abs(row["profit"] - row["realized"] - row["floating"]) > .01:
            raise ValueError("账户净损益不一致")
        if abs(sum(w["profit"] for w in periods) - row["profit"]) > .01:
            raise ValueError("每周净损益无法还原账户净值")


def validate_full(info: dict) -> None:
    """全量及增量各自核对预测边界、对照数量和全部单笔分母。"""
    full = info["full"]
    validate_account(full["account"], info["data_end"])
    validate_account(full["rotation"], info["data_end"], expected=len(STRATEGIES))
    rotation = full["rotation"]
    if sum(f["test"] for f in rotation["folds"]) != rotation["total"]:
        raise ValueError("启动前模型验证样本不完整")
    indicators = rotation["technical"]
    if not 0 < indicators["valid"] <= indicators["total"] or any(
        f["last_label"] >= f["start"] or f["train"] < f["short"] for f in indicators["folds"]
    ):
        raise ValueError("扩展历史训练边界或指标覆盖异常")
    selection = rotation["selection"]
    window = selection["window"]
    if (window["day"] != info["data_end"] or window["last_label"] >= window["day"]
            or selection["end"] >= "2026-01-01" or len(selection["audit"]) != len(STRATEGIES)):
        raise ValueError("五日到期标签或优选区间不符")
    daily = rotation["daily"]
    if daily["day"] != info["data_end"] or not daily["last_label"] or daily["last_label"] >= daily["day"]:
        raise ValueError("逐日模型使用了错误的训练截止日")
    if [w["hold"] for w in daily["horizons"]] != [3, 1] or any(
        w["day"] != daily["day"] or not w["last_label"] or w["last_label"] >= w["day"]
        for w in daily["horizons"]
    ):
        raise ValueError("短线逐日模型标签越界")
    if [p["hold"] for p in full["periods"]] != [1, 3]:
        raise ValueError("持有期验证不完整")
    if full["exploration"]["hold"] != 5:
        raise ValueError("缺少单笔四成探索")
    for period in [*full["periods"], full["exploration"]]:
        current = period["current"]
        if current["day"] != info["data_end"] or current["last_label"] >= current["day"]:
            raise ValueError("全候选末日标签不符合时点约束")
        for name in ("history", "recent"):
            if name == "recent" and info["data_end"] == info["end"]:
                continue
            window = period[name]
            expected = 6 if period["hold"] == 5 else 10
            if len(window["results"]) != expected or any(f["last_label"] >= f["start"] for f in window["folds"]):
                raise ValueError("滚动验证缺少对照或标签越界")
            if any(g["between"]+g["above"] != len(g["hits"]) for g in window["results"]):
                raise ValueError("组合达标单笔无法核对")
            count = sum(f["test"] for f in window["folds"])
            events = full["events"][name]
            if [e["hold"] for e in events] != [1, 3, 5]:
                raise ValueError("单笔观察缺少持有期")
            for event in events:
                if event["closed"]+event["skipped"]+event["pending"]+len(event["missing"]) != count:
                    raise ValueError("单笔观察与候选总量不符")
                if event["between"]+event["above"] != len(event["hits"]):
                    raise ValueError("单笔达标明细与统计不符")


def rolling_predictions(artifact: dict) -> list[list]:
    """按固定顺序核对五日双模型、三日和一日的全部历史预测。"""
    proof = artifact["rotation_evidence"]
    return [proof["daily"]["predictions"], proof["daily"]["direction"], proof["technical"]["predictions"],
            proof["expiry"]["predictions"],
            *(proof["short"][h]["predictions"] for h in ("3", "1"))]


def train(root: Path, report: Callable[[str],None]) -> tuple[str,str]:
    """冻结切片和全候选在同一临时目录验证通过后原子发布。"""
    if not all((BASELINE/"inputs"/f).is_file() for f in ("calendar.csv","signals.csv.gz","tape.csv.gz")):
        raise ValueError("缺少本机第二轮冻结输入，不能训练")
    report("训练 LightGBM，核对持有期、单笔净收益和组合对照")
    with TemporaryDirectory(dir=root) as tmp:
        target = Path(tmp)/FILE
        subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), str(target.resolve()), str(root.resolve())],
                       cwd=tmp, timeout=1200, check=True)
        payload = target.read_bytes()
        artifact = json.loads(payload)
        info = artifact["report"]
        if len(info["results"]) != 6 or len(info["folds"]) != 3:
            raise ValueError("训练验证不完整，已保留原模型")
        if info["end"] != CUTOFF:
            raise ValueError("历史样本截止日期与冻结版本不一致")
        if (root/"ashare_pit.duckdb").is_file():
            validate_full(info)
            if artifact.get("revision") != REVISION:
                raise ValueError("训练版本不一致")
            forecasts = rolling_predictions(artifact)
            if any(len(rows) != info["full"]["rotation"]["total"] for rows in forecasts):
                raise ValueError("逐日预测缺失")
        if (root/FILE).exists():
            previous = (root/FILE).read_bytes()
            prior = json.loads(previous)
            old = prior["report"]
            if old.get("full") and not info.get("full"):
                raise ValueError("全候选数据缺失，保留之前的模型")
            if old.get("data_end",old["end"]) > info["data_end"]:
                raise ValueError("可核验日期回退，保留之前的模型")
            archive(root, previous, old.get("data_end", old["end"]))
            if prior.get("revision") == REVISION and old.get("full"):
                for recorded, current in zip(rolling_predictions(prior), forecasts, strict=True):
                    if recorded != [r for r in current if r[0] <= old["data_end"]]:
                        raise ValueError("历史逐日预测发生变化，已保留上次结果，请核对数据或训练版本")
        archive(root, payload, info["data_end"])
        target.replace(root/FILE)
    message = f"模型训练完成，{info['train']} 个已退出样本，已核验至 {info['data_end']}"
    if info.get("full"):
        message = f"已核验至 {info['data_end']}，全候选 {info['full']['samples']} 条，完成 KDJ、MACD、五日到期及长历史分组验证"
        groups = [r for r in info["full"]["rotation"]["results"] if not r["stress"]]
        passed = sum(r["goals"]["passed"] for r in groups)
        message += f"，周≥{TARGET}%且月≥{MONTH_TARGET}%全部达标 {passed}/{len(groups)} 组（标准费用）"
        if not info["full"]["rotation"].get("boards"):
            message += "，本期连板检验不可用"
    elif not info["results"][1]["reached"]:
        message += "，历史周月目标未同时达标，仅供研究"
    return message, info["data_end"]


def trade_summary(trades: list[dict]) -> dict:
    """用完整的已平仓账本拆解单笔盈亏，持仓浮动另计。"""
    gains = [t["profit"] for t in trades if t["profit"] > 0]
    losses = [t["profit"] for t in trades if t["profit"] < 0]
    return dict(wins=len(gains), losses=len(losses),
                average_win=sum(gains)/len(gains) if gains else None,
                average_loss=sum(losses)/len(losses) if losses else None,
                per_trade=sum(t["profit"] for t in trades)/len(trades) if trades else None)


def ema_summary(root: Path, end: str) -> dict | None:
    """仅读取离线回踩实验指标，不向浏览器返回逐笔训练数据。"""
    path = root / "ema-14.json"
    if not path.is_file():
        return None
    try:
        experiment = json.loads(path.read_bytes())
        if experiment["revision"] != "ema-14" or experiment["end"] > end:
            return None
        rows = experiment["results"]
        if len(rows) != 24 or any(f["last_label"] and f["last_label"] >= f["start"] for f in experiment["folds"]):
            return None
        keys = ("key","strategy","stress","start","end","closed","win","total","annual","drawdown","fees")
        return dict(end=experiment["end"], total=experiment["total"], folds=len(experiment["folds"]),
                    weeks=len(experiment["market"]["weeks"]),
                    results=[dict({k:r[k] for k in keys}, floor=r["daily"]["floor"] if r["daily"] else None,
                                  goal=r["daily"]["goal"] if r["daily"] else None) for r in rows])
    except (ValueError, OSError, TypeError, KeyError):
        return None


def shortlist_summary(root: Path, end: str) -> dict | None:
    """只返回同日完整对照的统计，避免试验结果冒用主模型日期。"""
    path = root / "exit-16.json"
    if not path.is_file():
        return None
    try:
        report = json.loads(path.read_bytes())
        if report["revision"] != "exit-16" or not report["cutoff"] <= report["end"] <= end:
            return None
        chosen = report["chosen"]
        if not isinstance(chosen, list) or len(chosen)>3 or len(set(chosen))!=len(chosen):
            return None
        fields = ("key", "strategy", "start", "end", "stress", "total", "win", "annual",
                  "closed", "drawdown", "profit", "floor", "goal", "extended", "reduced", "enlarged")
        summary = {k:report[k] for k in ("end","cutoff","weeks","chosen","total","quarters")}
        for section, size in (("results",84),("launch",36)):
            rows = report[section]
            identities = {(r["key"],r["start"][:4],r["stress"]) for r in rows}
            if len(rows)!=size or len(identities)!=size:
                return None
            summary[section] = [
                dict({k:r[k] for k in fields}, source=r.get("source"), mode=r.get("mode"),
                     hit_rate=r.get("hit_rate"), year_return=r.get("year_return"),
                     without_five=r.get("without_five")) for r in rows
            ]
        for key in chosen:
            group = [r for r in summary["results"] if r["key"]==key]
            if len(group)!=4 or any(r["source"] not in ("joint","probe","flow") or
                                    r["total"]<=0 or r["closed"]<60 for r in group):
                return None
        return summary
    except (ValueError, TypeError, KeyError, OSError):
        return None


def read(root: Path, record: dict | None) -> dict:
    """只返回报告与研究评分，完整的模型文件与资金流水留在本机。"""
    path = root/FILE
    if not path.is_file():
        return dict(report=None, observations=[])
    artifact = json.loads(path.read_text("utf-8"))
    info = artifact["report"]
    attach_periods(info)
    result = dict(report=info, observations=[])
    early = root / "early-check.json"
    rotation = (info.get("full") or {}).get("rotation") or {}
    selection = rotation.get("selection")
    journals = artifact.get("rotation_evidence", {}).get("journals", [])
    if rotation and info.get("data_end"):
        result["ema"] = ema_summary(root, info["data_end"])
        result["shortlist"] = shortlist_summary(root, info["data_end"])
    if selection and journals:
        for group, trades in zip(rotation["results"], journals, strict=True):
            if len(trades) == group["closed"]:
                group["breakdown"] = trade_summary(trades)
    if selection and early.is_file():
        try:
            rows = json.loads(early.read_bytes())
            selection["early"] = [
                {key: row[key] for key in ("strategy", "stress", "total", "win", "drawdown", "closed")}
                for row in rows if row["start"] == "2017-01-03" and row["end"] == "2023-12-29"
            ]
        except (OSError, ValueError, KeyError, TypeError):
            selection["early"] = []
    if not record or record["date"]<=max(info["last_label"],info["end"]):
        return result
    items = [r for r in record["picks"] if 2<=r["price"]<=10]
    if not items:
        return result
    import lightgbm as lgb
    import numpy as np
    model = lgb.Booster(model_str=artifact["model"])
    x = np.array([features(r["price"],r["r"],r["r5"],r["amount"],r["avg"]) for r in items])
    values = model.predict(x, pred_contrib=True, num_threads=2)
    result["day"] = record["date"]
    for row, contributions in zip(items, values):
        top = int(np.argmax(np.abs(contributions[:-1])))
        result["observations"].append(dict(code=row["code"], name=row["name"], rank=row["rank"],
            score=float(100/(1+np.exp(-contributions.sum()))), factor=LABELS[top],
            contribution=float(contributions[top]), extended=row["rank"]>3))
    return result
