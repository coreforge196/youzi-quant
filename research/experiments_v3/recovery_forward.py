"""封存已训练季度模型的后续观察，逐日文件只写一次，不读后续结局。"""

import hashlib
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
from first_board_inputs import EXAMPLES
from recovery_fill import confirm
from recovery_inputs import FEATURES, FIELDS, factors, keep
from recovery_train import FILE, MODEL
from speed_train import DATA, END
from start_exit_train import save
from youzi_quant.repositories.flow_bars import trading_calendar
from youzi_quant.repositories.increment import Increment
from youzi_quant.services import flow_score, wave_preview


def forecast(
    root: Path, day: str, model: lgb.Booster, listed: set[str] | None
) -> list[dict]:
    """使用同一研究宽池、同一字段顺序和信号日已知的行业成分。"""
    if not "2026-10-01" <= day < "2027-01-01" or model.feature_name() != list(FIELDS):
        raise ValueError("转强模型季度或字段异常")
    source = wave_preview.snapshot(root, day)
    calendar = trading_calendar(root / "increment" / "raw", "2026-09-24", day)
    if len(calendar) < 14:
        raise ValueError("转强观察缺少历史")
    raw = {k: v[-14:] for k, v in source.bars.items()}
    raw.update(
        days=np.asarray(calendar[-14:]),
        codes=source.codes,
        status=raw["valid"].astype(int),
    )
    c = np.searchsorted(source.codes, source.selected)
    t = np.full(len(c), 13)
    x = source.x[:, : len(FEATURES)]
    mask = keep(raw, t, c, x) & ~np.isin(source.selected, list(EXAMPLES))
    if listed is not None:
        mask &= np.asarray(
            [
                flow_score._visible(str(code), source.names.get(code, ""), listed)
                for code in source.selected
            ],
            dtype=bool,
        )
    if not mask.any():
        return []
    matrix = factors(root, raw, t[mask], c[mask], x[mask])
    scores = model.predict(matrix, num_threads=2)
    if not np.isfinite(scores).all():
        raise ValueError("转强观察评分异常")
    codes = source.selected[mask]
    passed = confirm(matrix)
    ranked = np.lexsort((codes, -matrix[:, 4], -scores))
    return [
        {
            "code": str(codes[i]),
            "close": round(float(matrix[i, 0]), 2),
            "score": float(scores[i]),
            "confirmed": bool(passed[i]),
        }
        for i in ranked
    ]


def audit(root: Path) -> dict:
    """先复现冻结期收尾首名，再记录最新在市池。没有评分则保留空观察。"""
    scope = Increment(root / "ashare_pit.duckdb").active_universe()
    if not scope or scope[0] <= END or not scope[1]:
        raise ValueError("缺少冻结期后已核验行情")
    day, listed = scope
    data = json.loads((root / FILE).read_bytes())
    payload = (root / MODEL).read_bytes()
    last = data["meta"]["joint"]["folds"][-1]
    if (
        hashlib.sha256(payload).hexdigest() != data["digest"]
        or last["last"] >= last["start"]
    ):
        raise ValueError("季度版本或训练时界不符")
    model = lgb.Booster(model_str=payload.decode())
    ref = max(data["daily"]["joint"])
    historical = forecast(root, ref, model, None)
    if not historical or historical[0]["code"] != data["daily"]["joint"][ref]:
        raise ValueError("历史首名无法复现")
    if (historical[0]["score"] > 0) != (ref in data["daily"]["joint_positive"]):
        raise ValueError("正分条件不一致")
    items = forecast(root, day, model, listed)
    return {
        "model": data["digest"],
        "trained_through": last["last"],
        "verified": ref,
        "day": day,
        "items": items,
        "positive": bool(items and items[0]["score"] > 0),
    }


if __name__ == "__main__":
    result = audit(DATA)
    save(
        DATA / f"recovery-forward-{result['day']}.json",
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2).encode(),
    )
    print(result["verified"], result["day"], len(result["items"]), result["positive"])
