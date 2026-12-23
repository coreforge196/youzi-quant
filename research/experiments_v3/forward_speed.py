"""只读实验 25/26 模型，在独立副本核验冻结日和首个新增日。"""
from contextlib import closing
from datetime import date, timedelta
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

import lightgbm as lgb
import numpy as np

from anticipate_inputs import build, prices
from loss_audit import SOURCE as LEDGER
from loss_train import RISK_FILE, SOURCE
from speed_study import rank
from stock_methods import trend
from speed_train import COLUMNS, DATA, END, FILE, inputs
from youzi_quant.repositories.increment import Increment
from youzi_quant.services.market_update import securities, trading_days, validate

RISK_HASH = "49d591ca0744b19680f32a92b53d17a76c04ad8fa12c5af850a82a7d8bc6e615"
DAY = "2026-12-18"
PRIOR_HASH = "9765fd9d7c1f4e017dd7dc628be54f158eab1630de32f2fe9d4d3d32fe8906d9"


def prior_increment(root: Path) -> Path:
    """主库向后更新后仍只基于当初冻结的 12 月 17 日增量数据重现。"""
    prior = root / "forward-speed" / f"prior-{END}.sqlite"
    if not prior.exists():
        return root / "increment" / "daily.sqlite"
    if hashlib.sha256(prior.read_bytes()).hexdigest() != PRIOR_HASH:
        raise ValueError("冻结日前增量库指纹不符")
    return prior


def snapshot(root: Path) -> tuple[dict, dict]:
    """只对独立副本发布通过核验的新日线。"""
    folder = root / "forward-speed"
    source = folder / "raw"
    day = date.fromisoformat(DAY)
    if trading_days(source, date.fromisoformat(END) + timedelta(days=1), day) != [DAY]:
        raise ValueError("首个交易日不符")
    audit, bars, factors = validate(source, DAY, securities(source / f"master-{DAY}.json"))
    if not audit["ready"]:
        raise ValueError("未通过日线核验")
    with TemporaryDirectory(dir=folder) as temp:
        path = Path(temp)
        market = path / "ashare_pit.duckdb"
        shutil.copyfile(root / market.name, market)
        rel = Path("increment/daily.sqlite")
        (path / rel).parent.mkdir(exist_ok=True)
        with closing(sqlite3.connect(prior_increment(root).as_uri() + "?mode=ro", uri=True)) as db:
            with closing(sqlite3.connect(path / rel)) as copy:
                db.backup(copy)
        store = Increment(market)
        if store.verified_days("2026-09-24")[-1] != END:
            raise ValueError("原库已变动，请复核冻结时界")
        store.prepare([DAY])
        store.publish(audit, bars, factors)
        raw = prices(path)
    if raw["days"][-2:].tolist() != [END, DAY]:
        raise ValueError("行情日期不连续")
    features = build(raw)
    keep = features["t"] >= len(raw["days"]) - 2
    raw.update({key: features[key][keep] for key in ("x", "c", "t")})
    return raw, audit


def check_dates(fold: dict, day: str) -> None:
    """禁止跨季度沿用模型，禁止对截面内日或其他日期发布。"""
    start = date.fromisoformat(fold["start"])
    target = date.fromisoformat(day)
    if (END != "2026-12-17" or day != "2026-12-18" or day <= END
            or fold["start"] != "2026-10-01"
            or not fold["last"] < fold["start"] <= END
            or (target.year, (target.month - 1) // 3) != (start.year, (start.month - 1) // 3)):
        raise ValueError("模型季度或冻结边界不符")


def score(raw: dict, audit: dict, root: Path = DATA) -> dict:
    """按原选股口径重算两日分数，冻结日逐股、逐组核对。"""
    if (not audit["ready"] or audit["day"] != DAY or raw["days"][-2:].tolist() != [END, DAY]
            or np.any(raw["days"][1:] <= raw["days"][:-1])):
        raise ValueError("前瞻截面未通过核验")
    for filename, expected in ((FILE, SOURCE), (RISK_FILE, RISK_HASH)):
        if hashlib.sha256((root / filename).read_bytes()).hexdigest() != expected:
            raise ValueError(f"模型摘要不符 {filename}")
    payload = gzip.decompress((root / "training-history" / f"{END}-{LEDGER}.json.gz").read_bytes())
    if hashlib.sha256(payload).hexdigest() != LEDGER:
        raise ValueError("账本指纹不符")
    original = json.loads(payload)["plans"]
    ids, x = inputs(raw)
    dates = raw["days"][raw["t"][ids]]
    codes = raw["codes"][raw["c"][ids]]
    old = dates == END
    with np.load(root / FILE, allow_pickle=False) as base, np.load(root / RISK_FILE, allow_pickle=False) as risk:
        if tuple(base["columns"]) != COLUMNS or str(risk["source"]) != SOURCE:
            raise ValueError("模型字段或来源不符")
        historical = base["days"] == END
        if not historical.any():
            raise ValueError("冻结日无样本可校验")
        np.testing.assert_array_equal(codes[old], base["codes"][historical])
        predictions, rates = [], []
        for archive, count in ((base, 2), (risk, 1)):
            fold = json.loads(str(archive["folds"]))[-1]
            check_dates(fold, DAY)
            rates.append(np.full(len(x), fold["positives"] / fold["count"]))
            for model in archive["models"][-count:]:
                booster = lgb.Booster(model_str=str(model))
                predictions.append(booster.predict(x, num_threads=4))
        scores = np.column_stack(predictions)
        expected = np.column_stack((base["scores"][historical], risk["scores"][historical]))
        np.testing.assert_allclose(scores[old], expected, rtol=0, atol=1e-12)
    if not np.isfinite(scores).all():
        raise ValueError("模型分数不完整")
    plans, _ = rank(raw, ids, x, scores[:, :2], rates[0], np.column_stack((scores[:, 2], rates[1])))
    for name, plan in plans.items():
        if plan.get(END) != original[name].get(END):
            raise ValueError(f"{name} 冻结日决定不一致")
    today = dates == DAY
    market = x[today, COLUMNS.index("breadth")]
    sectors = x[today, COLUMNS.index("industry")]
    strong = trend(raw, len(raw["days"]) - 1, raw["c"][ids[today]])
    environment = (market > .5) & (sectors > .5)
    positive = strong & environment & (scores[today, 1] > 0)
    counts = dict(breadth=float(market[0]) if market.size else None,
                  environment=int(environment.sum()), trend=int((environment & strong).sum()),
                  growth=int(positive.sum()), joint=int((positive & (scores[today, 0] >= 2 * rates[0][today])).sum()))
    return dict(day=DAY, audit=audit, base=SOURCE, risk=RISK_HASH, ledger=LEDGER, filters=counts,
                matched=int(old.sum()), error=float(np.max(np.abs(scores[old] - expected))),
                candidates=int((dates == DAY).sum()), plans={k: v.get(DAY, []) for k, v in plans.items()})


if __name__ == "__main__":
    result = score(*snapshot(DATA))
    dest = DATA / "forward-speed" / f"{DAY}.json"
    if dest.exists():
        if json.loads(dest.read_bytes()) != result:
            raise ValueError("已有不同观察记录，拒绝覆盖")
    else:
        with dest.open("x", encoding="utf8") as file:
            json.dump(result, file, ensure_ascii=False, allow_nan=False, indent=2)
    print(json.loads(dest.read_bytes()))
