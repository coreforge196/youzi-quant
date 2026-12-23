"""将原量价末季模型及开季前的指标状态导出至本地，评分不依赖研究脚本。"""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path

import duckdb
import numpy as np

from efficiency_train import PARENT_MODEL
from first_board_inputs import EXAMPLES
from forward_speed import RISK_FILE, RISK_HASH
from leader_train import OUTPUT
from personal_audit import frozen
from short_flow import PARENT_LEDGER
from regime_train import INPUT_HASH, SPEED_HASH
from speed_train import DATA, END, FILE
from youzi_quant.repositories.flow_bars import read
from youzi_quant.services.flow_features import CORE, FLOW, HISTORY, extend, features, indicators
from youzi_quant.services.flow_score import load_package, predictions, select

ANCHOR = "2026-09-24"
START = "2026-10-01"


def warmup(root: Path) -> str:
    """仅导出历史快照末日及以前的状态，行业也固定为该日的有效成员。"""
    with np.load(root / "anticipate-19.npz", allow_pickle=False) as data:
        end = data["days"].tolist().index(ANCHOR) + 1
        codes = data["codes"]
        days = data["days"][end-HISTORY:end]
        raw = {k: data[k][:end] for k in ("close", "prev", "high", "low", "opening", "amount")}
        raw["valid"] = ((data["status"][:end] == 1) & (raw["low"] > 0) & (raw["close"] >= raw["low"])
                        & (raw["close"] <= raw["high"]) & (raw["opening"] > 0))
    state = indicators(raw)
    # 仅保留在历史快照末日以前确有日线的代码，后续新代码按实际数据补入。
    used = np.any(raw["close"] > 0, axis=0)
    codes = codes[used]
    packed = {k: v[-HISTORY:, used] for k, v in raw.items()}
    packed.update({k: v[used] for k, v in state.items() if k != "prior"})
    with duckdb.connect(str(root / "ashare_pit.duckdb"), read_only=True) as db:
        if str(db.execute("SELECT max(snap_date) FROM industry").fetchone()[0]) != ANCHOR:
            raise ValueError("行业快照与原量价口径不同")
        sectors = db.execute("""
            SELECT s.symbol, dense_rank() OVER (ORDER BY i.industry)
            FROM industry i JOIN security_master s USING(security_id)
            WHERE snap_date=? AND s.list_date<=snap_date
              AND (s.delist_date IS NULL OR s.delist_date>snap_date)
              AND nullif(i.industry, '') IS NOT NULL
        """, [ANCHOR]).fetchall()
        if len(dict(sectors)) != len(sectors):
            raise ValueError("行业快照存在重复代码")
        sector = dict(sectors)
        volume = db.execute("""
            SELECT CAST(trade_date AS VARCHAR) AS d, symbol, volume
            FROM bars JOIN security_master USING(security_id)
            WHERE trade_date BETWEEN ? AND ? AND left(symbol, 2) IN ('00','60')
        """, [str(days[0]), ANCHOR]).fetchnumpy()
    packed["sector"] = np.array([sector.get(c, 0) for c in codes])
    packed["volume"] = np.zeros(packed["close"].shape)
    keep = np.isin(volume["symbol"], codes)
    index = np.searchsorted(days, volume["d"][keep].astype(str)), np.searchsorted(codes, volume["symbol"][keep])
    packed["volume"][index] = np.ma.filled(volume["volume"][keep], 0.)
    if np.any(packed["valid"] & (packed["volume"] <= 0)):
        raise ValueError("预热成交量有缺口")
    buffer = io.BytesIO()
    np.savez_compressed(buffer, codes=codes, **packed)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def export(root: Path) -> None:
    """来源异常或季度时界有误即停止。新内容不得覆盖本地在用版本。"""
    sources = {FILE: SPEED_HASH, RISK_FILE: RISK_HASH, OUTPUT: PARENT_MODEL, "anticipate-19.npz": INPUT_HASH}
    for name, digest in sources.items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"{name} 冻结文件已变化")
    models, settled = [], []
    for name in (FILE, RISK_FILE, OUTPUT):
        with np.load(root / name, allow_pickle=False) as archive:
            fold = json.loads(str(archive["folds"]))[-1]
            if fold["start"] != START or fold["last"] >= START:
                raise ValueError("训练标签跨季")
            settled.append(fold["last"])
            if name == OUTPUT:
                np.testing.assert_array_equal(archive["columns"][:len(CORE + FLOW)], CORE + FLOW)
                pos = archive["names"].tolist().index("flow") - len(archive["names"])
                models.append(str(archive["models"][pos]))
            else:
                models.extend(archive["models"][-2 if name == FILE else -1:].tolist())
    payload = dict(start=START, anchor=ANCHOR, quarter="2026Q4", trained_through=max(settled),
                   sources=sources, models=models, exclude=sorted(EXAMPLES), warmup=warmup(root))
    content = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    path = root / "flow-2026Q4.json"
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError("已存在另一版量价模型包")
    else:
        with path.open("xb") as f:
            f.write(content)
    print(path.name, path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())


def verify(root: Path) -> None:
    """按日切断新增行情，对照冻结分数和原始首名；不以当前仍在市代码筛历史。"""
    model, warm = load_package(root, END)
    for filename, digest in model["sources"].items():
        if hashlib.sha256((root / filename).read_bytes()).hexdigest() != digest:
            raise ValueError(f"{filename} 原研究包已变化")
    with np.load(root / FILE, allow_pickle=False) as base, np.load(root / RISK_FILE, allow_pickle=False) as risk:
        dates, codes = base["days"], base["codes"]
        initial = np.column_stack((base["scores"], risk["scores"]))
    with np.load(root / OUTPUT, allow_pickle=False) as leader:
        indices = leader["rows"]
        ranking = leader["scores"][:, leader["names"].tolist().index("flow")]
    plans = frozen(root, PARENT_LEDGER)["plans"]["flow"]
    rows, _ = read(root, model["anchor"], END)
    samples = candidates = signals = 0
    for day in np.unique(rows["day"]):
        if day < model["start"]:
            continue
        raw = extend(warm, rows[rows["day"] <= day])
        symbols, matrix, strong, breadth = features(*raw, model["exclude"])
        current = dates == day
        np.testing.assert_array_equal(symbols, codes[current])
        if len(symbols):
            scores = predictions(model["models"], matrix)
            np.testing.assert_allclose(scores[:, :3], initial[current], rtol=0, atol=1e-12)
            valid = strong & (matrix[:, CORE.index("breadth")] > .5) & (matrix[:, CORE.index("industry")] > .5)
            np.testing.assert_array_equal(symbols[valid], codes[indices][current[indices]])
            np.testing.assert_allclose(scores[valid, 3], ranking[current[indices]], rtol=0, atol=1e-12)
            candidates += int(valid.sum())
        samples += len(symbols)
        # 历史归档不含名称，复核排序时只使用当日代码。
        result = select(model, day, symbols, matrix, strong, breadth, {s: s for s in symbols})
        pick = result["pick"]
        if day in plans:
            expected, = plans[day]
            if (not pick or result["eligible"] != expected["size"]
                    or any(pick[key] != expected[key] for key in ("code", "price", "score"))):
                raise ValueError(f"{day} 首名或候选数未复现")
            signals += 1
        elif pick:
            raise ValueError(f"{day} 原空仓日出现新首名")
    if samples != int((dates >= START).sum()) or signals != sum(d >= START for d in plans):
        raise ValueError("末季核验日期不完整")
    print(f"末季核验通过。基础候选 {samples} 条，量价打分 {candidates} 条，首名 {signals} 个。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true", help="只读核验本机的量价模型包与归档是否一致")
    if parser.parse_args().verify:
        verify(DATA)
    else:
        export(DATA)
