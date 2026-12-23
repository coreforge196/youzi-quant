"""实验 40。仅使用已冻结的当日预测判断空仓，验证是否减少无效交易。"""
import hashlib
from pathlib import Path

import numpy as np

from anticipate import Tape
from entry_exit import save
from personal_audit import frozen
from personal_exit import pairs
from regime_study import PERIODS
from regime_train import INPUT_HASH
from style_study import DATA, END, account, preference

SOURCE = "e47c9e4454de36615dd88d2acd1ab3531854884a73e5bec6c614410865305cf6"


def positive_only(orders: dict, holds: dict) -> dict:
    """核对原预测和持有期后，非正分不参与新开仓。"""
    if orders.keys() != holds.keys():
        raise ValueError("首名和持有期日期不一致")
    accepted = {}
    for day, (pick,) in orders.items():
        predictions = np.asarray([pick["predictions"]], dtype=float)
        if not np.isfinite(predictions).all():
            raise ValueError("当日预测缺失")
        score, plan = preference(predictions)
        if score[0, 1] != pick["score"] or plan[0, 1] != holds[day] or pick["day"] != day:
            raise ValueError("未复现原首名得分或退出期限")
        if score[0, 1] > 0:
            accepted[day] = orders[day]
    return accepted


def checks(rows: dict, events: dict, recent: bool) -> list[str]:
    """保留和跳过的独立事件各自需要满足预登记的方向。"""
    main, flow, typed = rows["positive"], rows["flow"], rows["typed"]
    valid = {
        "笔数": main["closed"] >= 40,
        "标准净收益": main["total"] > max(0., flow["total"], typed["total"]),
        "高费净收益": main["stress"] > max(0., flow["stress"], typed["stress"]),
        "胜率": main["win"] >= flow["win"],
        "加速盈利占比": main["accelerated"] * flow["closed"] >= flow["accelerated"] * main["closed"],
        "最大回撤": main["drawdown"] >= -30,
        "剔除三笔": main["trimmed"] > 0,
        "保留日期正收益": events["kept"]["mean"] > 0,
        "跳过日期负收益": events["skipped"]["mean"] < 0,
    }
    if recent:
        valid["2026 年"] = main["years"]["2026"] > 0
    return [k for k, ok in valid.items() if not ok]


def study(root: Path) -> dict:
    """复用实验 37 两个原账户和原始行情，重新撮合正分账户。"""
    baseline = frozen(root, SOURCE)
    orders = baseline["plans"]["orders"]["typed"]
    holds = baseline["plans"]["choices"]["typed"]
    accepted = positive_only(orders, holds)
    path = root / "anticipate-19.npz"
    if hashlib.sha256(path.read_bytes()).hexdigest() != INPUT_HASH:
        raise ValueError("行情文件不符")
    with np.load(path, allow_pickle=False) as src:
        tape = Tape({k: src[k] for k in ("days", "codes", "opening", "close", "amount", "status", "prev")})
    results, records = [], []
    for (start, stop), ref in zip(PERIODS, baseline["results"], strict=True):
        if start != ref["start"]:
            raise ValueError("原时间段不一致")
        days = [d for d in tape.raw["days"].tolist() if start <= d < stop]
        rows = {k: ref["rows"][k] for k in ("flow", "typed")}
        rows["positive"], runs = account(days, tape, accepted, holds, None)
        matched = pairs(days, orders, tape)
        events = {}
        for key, keep in (("kept", True), ("skipped", False)):
            values = [v[holds[d]] for d, v in matched.items() if (d in accepted) == keep]
            signals = sum(d in orders and (d in accepted) == keep for d in days)
            if not values:
                raise ValueError("该组无有效独立信号")
            events[key] = dict(n=signals, complete=len(values), mean=float(np.mean(values)))
        results.append(dict(start=start, rows=rows, events=events, failed=checks(rows, events, start == "2024")))
        records.append(runs)
    return dict(revision="positive-40", source=SOURCE, end=END, results=results, records=records,
                qualified=all(not r["failed"] for r in results), plans=list(accepted))


if __name__ == "__main__":
    save(study(DATA), DATA)
