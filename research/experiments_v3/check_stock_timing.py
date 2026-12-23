"""核对个股规则逐日门槛，按事先固定的历史股票池统计，不写库。"""
import argparse
import datetime as dt
import json
from pathlib import Path
from statistics import mean

import duckdb

from youzi_quant.repositories.archive import forecast_days
from youzi_quant.schemas.settings import PricePlan
from youzi_quant.services.stock_timing import individual

START = "2024-01-02"
END = dt.date(2026, 12, 18)


def summarize(events: list[dict]) -> dict:
    """未平仓不计入胜率，单独保留数量。"""
    result = {}
    for key in ("all", "passed", "watch"):
        sample = [e for e in events if e.get("signal", "") >= START and
                  (key == "all" or e["proof"]["passed"] == (key == "passed"))]
        nets = [e["net"] for e in sample if e["kind"] == "sell"]
        result[key] = dict(closed=len(nets), open_or_interrupted=sum(e["kind"] == "buy" for e in sample)-len(nets),
                           win=100 * sum(n > 0 for n in nets)/len(nets) if nets else None,
                           average=mean(nets) if nets else None)
    return result


def evaluate(path: Path, plan: PricePlan, offset: int = 0) -> dict:
    """按照历史起点选择样本，保留后续停牌、退市和无交易股票。"""
    with duckdb.connect(str(path), read_only=True, config={"enable_external_access":False,"threads":3}) as db:
        codes = db.execute("""
            SELECT DISTINCT symbol FROM bars JOIN security_master USING(security_id)
            WHERE trade_date=? AND tradestatus=1 AND regexp_matches(symbol,'^(00|60)[0-9]{4}$')
            ORDER BY md5(symbol),symbol LIMIT 100 OFFSET ?
        """, [START, offset]).fetchall()
    assert len(codes) == 100
    all_events = []
    for i, (code,) in enumerate(codes):
        rows = forecast_days(path, code, END, with_open=True)
        if rows[-1][0] != END.isoformat():
            raise ValueError("核验日期不符")
        all_events.extend(individual(rows, code, plan, research=True)["events"])
        if (i+1) % 20 == 0:
            print(i+1, flush=True)
    sample = individual(forecast_days(path, "601777", END, with_open=True), "601777", plan, research=True)
    return dict(pool=summarize(all_events), example=summarize(sample["events"]),
                last=[e for e in sample["events"] if e["kind"]=="sell"][-2:])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-fen", type=int, choices=[1000, 1500], default=1000)
    plan = PricePlan(capital=40000, min_fen=100, max_fen=parser.parse_args().max_fen)
    path = Path(__file__).resolve().parents[2]/"data"/"ashare_pit.duckdb"
    print(json.dumps(dict(max_fen=plan.max_fen, first=evaluate(path, plan), second=evaluate(path, plan, 100)["pool"]),
                     ensure_ascii=False, indent=2, allow_nan=False))
