"""隔离核对技术指标与组合统计口径，只读已有行情、账本和总表。"""
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import numpy as np
import pandas as pd
import quantstats as qs
import talib

ROOT = Path(__file__).resolve().parents[2]


def indicators(close: np.ndarray) -> np.ndarray:
    """固定同一序列起点，保留各指标的预热空值。"""
    return np.column_stack([
        *(talib.SMA(close, n) for n in (5, 10, 20)),
        *talib.MACD(close, 12, 26, 9),
        talib.RSI(close, 14),
        *talib.BBANDS(close, 20, 2, 2),
    ])


def check_indicators() -> None:
    """核对均线和追加数据前后的历史输出，测量缩短预热的影响。"""
    market = ROOT / "data/ashare_pit.duckdb"
    with duckdb.connect(str(market), read_only=True,
                        config={"enable_external_access": False, "threads": 3}) as db:
        for code in ("000001", "600127"):
            rows = db.execute("""
                SELECT close FROM bars JOIN security_master USING(security_id)
                WHERE symbol=? AND trade_date <= DATE '2026-09-24'
                  AND tradestatus=1 AND volume>0
                ORDER BY trade_date DESC LIMIT 300
            """, [code]).fetchall()
            close = np.array([r[0] for r in reversed(rows)], dtype=float)
            assert len(close) == 300 and np.isfinite(close).all()
            values = indicators(close)
            assert np.isfinite(values[-1]).all()
            np.testing.assert_allclose(values[:250], indicators(close[:250]),
                                       atol=1e-9, rtol=0, equal_nan=True)
            for i, n in enumerate((5, 10, 20)):
                reference = [sum(close[j-n:j]) / n for j in range(n, 301)]
                np.testing.assert_allclose(values[n-1:, i], reference, atol=1e-9, rtol=0)
            delta = abs(values[-1, 3] - indicators(close[-110:])[-1, 3])
            print(f"{code} 均线及前缀一致，110 与 300 根的末日 DIF 绝对差 {delta:.9f}")


def check_report() -> None:
    """复核组合日收益序列，报告写入临时目录并随测试释放。"""
    ledger = pd.read_csv(ROOT / "research/baseline/results/ledger.csv", parse_dates=["day"])
    subset = ledger[(ledger.period == 2024) & (ledger.model == "X")]
    returns = subset.set_index("day")["ret"]
    summary = pd.read_csv(ROOT / "research/baseline/results/summary.csv")
    row, = summary[(summary.model == "X") & (summary.start == "2024-01-02")
                   & (summary.cost == "standard")].to_dict("records")
    assert len(returns) == row["days"] and returns.index.is_unique
    assert returns.index.is_monotonic_increasing and returns.notna().all()
    metrics = {
        "total_pct": 100 * qs.stats.comp(returns),
        "maxdd_pct": 100 * qs.stats.max_drawdown(returns),
        "sharpe": qs.stats.sharpe(returns, periods=242),
    }
    for key, value in metrics.items():
        print(key, round(float(value), 3), row[key])
        assert round(float(value), 3) == row[key]
    with TemporaryDirectory() as directory:
        output = Path(directory) / "report.html"
        qs.reports.html(returns, output=str(output), periods_per_year=242,
                        match_dates=False, title="YouziQuant X")
        assert "YouziQuant X" in output.read_text(encoding="utf-8")
        print("临时 HTML 报告生成通过")


if __name__ == "__main__":
    print("TA-Lib", talib.__version__, "QuantStats", qs.__version__,
          "pandas", pd.__version__, "NumPy", np.__version__)
    check_indicators()
    check_report()
