"""收盘 R 离线滚动实验。只读基线，独立进程运行，写入调用方指定的暂存文件。"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

import lightgbm as lgb
import numpy as np

from youzi_quant.services.short_portfolio import CASH, available, replay
from youzi_quant.services.pullback_model import features, LABELS
from youzi_quant.repositories.increment import Increment
from youzi_quant.services.model_samples import daily_samples

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "baseline"))
import engine
import factors

CN = timezone(timedelta(hours=8))
START = "2024-01-01"
THRESHOLD = 55
GROUPS = ("原规则", "模型筛选", "同名额原排序")


def samples() -> list[dict]:
    result = []
    for r in engine.read("signals.csv.gz"):
        if r["model"] != "R" or not 2 <= float(r["close"]) <= 10:
            continue
        day, code = r["d"], r["c"]
        x = features(float(r["close"]), float(r["r"])*100, float(r["r5"])*100,
                     float(r["amount"]), float(r["avg"]))
        index = factors.idx[day] + 1
        target = None
        if index < len(factors.days) and available(engine.tape.get((factors.days[index],code))):
            target = factors.target(r)
        end, net = target or ("9999", None)
        result.append(dict(day=day, code=code, price=x[0], x=x, end=end, win=None if net is None else int(net>0)))
    return result


def fit(rows: list[dict], before: str) -> tuple[lgb.Booster, dict]:
    """以标签退出时间截断，无法交易与未退出不标成负样本。"""
    train = [r for r in rows if r["end"] < before and r["win"] is not None]
    if len(train)<120 or len({r["win"] for r in train})!=2:
        raise ValueError("已退出样本不足")
    dataset = lgb.Dataset(np.array([r["x"] for r in train]), label=[r["win"] for r in train])
    model = lgb.train(dict(objective="binary", verbosity=-1, learning_rate=.035, num_leaves=7,
                           min_data_in_leaf=60, lambda_l2=8, seed=42, deterministic=True,
                           force_col_wise=True, num_threads=2), dataset, num_boost_round=65)
    return model, dict(train=len(train), last_label=max(r["end"] for r in train))


def extension(root: Path, base: list[dict]) -> tuple[dict | None, list[dict], list, list]:
    """增量窗口独立核算。只向本次实验子进程的内存追加交易日和行情。"""
    cutoff = factors.days[-1]
    days = Increment(root/"ashare_pit.duckdb").verified_days(cutoff)
    if not days:
        return None, [], [], []
    added, predictions = [], []
    by_date = defaultdict(list)
    for day, picks, quotes in daily_samples(root, cutoff, days):
        factors.idx[day] = len(factors.days)
        factors.days.append(day)
        engine.tape.update(quotes)
        by_date[day] = picks
        added.extend(picks)
    for item in added:
        index = factors.idx[item["day"]] + 1
        target = None
        if index<len(factors.days) and available(engine.tape.get((factors.days[index],item["code"]))):
            target = factors.target(dict(d=item["day"], c=item["code"]))
        end, net = target or ("9999",None)
        item.update(end=end, win=None if net is None else int(net>0))
    filtered, matched = {}, {}
    total = base+added
    # 只在有新标签可用时拟合，预测只取当日已知特征。
    model, last = None, None
    for day in days:
        picks = by_date[day]
        if not picks:
            continue
        known = max(r["end"] for r in total if r["end"]<day)
        if known!=last:
            model, info = fit(total,day)
            last = info["last_label"]
        if last>=day:
            raise ValueError("增量标签跨入预测日")
        scores = model.predict(np.array([r["x"] for r in picks]),num_threads=2)
        filtered[day] = []
        for r, score in zip(picks,scores):
            predictions.append(dict(day=day,code=r["code"],score=100*float(score),last_label=last))
            if score*100>=THRESHOLD:
                filtered[day].append(r)
        matched[day] = picks[:len(filtered[day])]
    groups, journals = [], []
    for stress in (False,True):
        for name, orders in zip(GROUPS,(by_date,filtered,matched)):
            result = replay(orders,stress,days,engine.tape)
            journals.append(result.pop("trades"))
            groups.append(dict(strategy=name,stress=stress,**result))
    report = dict(start=days[0],end=days[-1],days=len(days),samples=len(added),
                  completed=sum(r["win"] is not None for r in added),results=groups)
    return report, added, predictions, journals


def experiment(root: Path) -> dict:
    rows = samples()
    folds, predictions = [], []
    original, filtered, matched = (defaultdict(list) for _ in GROUPS)
    for year in ("2024", "2025", "2026"):
        test = [r for r in rows if r["day"].startswith(year)]
        model, info = fit(rows, year+"-01-01")
        if not test or info["last_label"] >= min(r["day"] for r in test):
            raise ValueError("训练标签跨入验证期")
        x = np.array([r["x"] for r in test])
        scores = model.predict(x, num_threads=2)
        contrib = model.predict(x, pred_contrib=True, num_threads=2)
        if not np.allclose(1/(1+np.exp(-contrib.sum(axis=1))), scores, atol=1e-8, rtol=0):
            raise ValueError("特征贡献不一致")
        for row, score in zip(test,scores):
            day = row["day"]
            original[day].append(row)
            predictions.append(dict(day=day,code=row["code"],score=100*float(score)))
            if score*100>=THRESHOLD:
                filtered[day].append(row)
        folds.append(dict(year=year, **info, test=len(test), passed=int((scores*100>=THRESHOLD).sum())))
    for day, items in original.items():
        matched[day] = items[:len(filtered[day])]
    results, journals = [], []
    for stress in (False, True):
        for name, orders in zip(GROUPS,(original,filtered,matched)):
            res = replay(orders, stress, [d for d in factors.days if d>=START], engine.tape)
            journals.append(res.pop("trades"))
            results.append(dict(strategy=name, stress=stress, **res))
    cutoff = factors.days[-1]
    recent, added, extra_predictions, extra_journals = extension(root,rows)
    model, info = fit(rows+added, "9999")
    report = dict(created=datetime.now(CN).isoformat(), start=next(d for d in factors.days if d>=START),
                  end=cutoff, recent=recent, data_end=factors.days[-1], capital=CASH, threshold=THRESHOLD, version=lgb.__version__,
                  features=LABELS, folds=folds, results=results, **info)
    return dict(report=report, model=model.model_to_string(), trades=journals, predictions=predictions,
                recent_predictions=extra_predictions, recent_trades=extra_journals)


if __name__ == "__main__":
    root = Path(sys.argv[2])
    from youzi_quant.services.pullback_model import REVISION

    output = dict(revision=REVISION, **experiment(root))
    if (root / "ashare_pit.duckdb").is_file():
        from full_pullback import compare

        report, evidence, account_proof = compare(root, factors.days, output["report"]["end"], fit)
        output["report"]["full"] = report
        output["full_evidence"] = evidence
        output["account_evidence"] = account_proof
        from rotation_study import study
        from youzi_quant.services.pullback_model import validate_full

        report["rotation"], output["rotation_evidence"] = study(root, factors.days, output["report"]["end"])
        validate_full(output["report"])
        # 连板只做离线统计。个别行情缺失时，独立的五日模型和模拟盘仍可更新。
        import logging
        from board_month import study as board_study

        try:
            report["rotation"]["boards"] = board_study(root, factors.days, output["report"]["end"])
        except ValueError:
            logging.exception("本期连板检验失败，未发布连板结果")
            report["rotation"]["boards"] = None
        if report["rotation"]["boards"]:
            from rebound import study as rebound_study
            try:
                report["rotation"]["boards"]["rebound"] = rebound_study(root, factors.days, output["report"]["end"])
            except ValueError:
                logging.exception("本期首板回踩检验失败，保留其他组")
    Path(sys.argv[1]).write_text(json.dumps(output, ensure_ascii=False,allow_nan=False), encoding="utf-8")
