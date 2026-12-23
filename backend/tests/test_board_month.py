"""连板事件、不可交易边界和连续资金回放的回归测试。"""
import duckdb
import pytest

from youzi_quant.config import ROOT


@pytest.fixture
def board(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT/"research/experiments_v3"))
    import board_month
    return board_month


def bar(price=5, *, high=None, prev=5, trading=1, risk=0):
    return (price, price, prev, trading, risk, 1e8, high or price)


def test_board_height_precedes_signal_price_filter_and_requires_prior_day(board):
    with duckdb.connect() as db:
        db.execute("""
            CREATE TABLE universe AS SELECT * FROM (VALUES
                (1,80,80,0.8,1.0), (2,88,80,0.88,1.0), (3,97,88,0.97,1.0),
                (4,107,97,1.07,1.0), (5,118,107,1.18,1.0), (7,130,118,1.30,1.0)
            ) AS t(k,cents,prev,p,amt)
        """)
        db.execute("ALTER TABLE universe ADD COLUMN c VARCHAR DEFAULT '000001'")
        db.execute("ALTER TABLE universe ADD COLUMN ok BOOLEAN DEFAULT true")
        board.find_boards(db)
        assert db.execute("SELECT k,height FROM boards ORDER BY k").fetchall() == [(4,3)]


@pytest.mark.parametrize("first", [
    bar(5.5), bar(4.5), bar(trading=0), bar(risk=1), bar(prev=5.01),
])
def test_next_open_guard(board, first):
    assert board.evaluate("A", 5, 100, iter([first])).state == "blocked"


def test_touch_is_not_net_double_and_dividend_does_not_destroy_value(board):
    quotes = [bar(high=10)] + [bar(2.5, prev=2.5)]*19
    event = board.evaluate("A", 5, 100, iter(quotes))
    assert event.state == "closed" and event.touched
    assert event.net == pytest.approx(100*((1-board.SELL)/(1+board.BUY)-1))
    assert board.evaluate("A", 5, 100, iter(quotes[:19])).state == "pending"


def test_blocked_exit_and_suspension_defer_valuation(board):
    quotes = [bar()]*19 + [bar(4.5), bar(trading=0), bar(4.5, prev=4.5, high=12)]
    event = board.evaluate("A", 5, 100, iter(quotes))
    assert event.state == "closed" and not event.touched
    assert len(event.path) == 22 and event.path[-1] == event.path[-2]
    report = board.account({1:[event]}, 1, 23)
    assert report["total"] < 0 and report["closed"] == 1 and report["remaining"] == 0
    assert report["win"] == 0 and report["total"] == pytest.approx(report["drawdown"])


def test_no_replacement_after_blocked_orders_or_using_future_exit(board):
    blocked = [board.evaluate(code, 5, 200, iter([bar(5.5)])) for code in "ABC"]
    completed = board.evaluate("D", 5, 100, iter([bar()]*20))
    assert board.account({1: [completed, *blocked]}, 1, 21)["closed"] == 0
    open_report = board.account({1:[completed]}, 1, 20)
    assert open_report["remaining"] == 1 and open_report["closed"] == 0
    assert open_report["balance"] == pytest.approx(40000-1200*5*(board.BUY+board.SELL))


def test_missing_quote_does_not_force_liquidation(board):
    event = board.evaluate("A", 5, 100, iter([bar(), (None,)*7]))
    assert event.state == "missing"
    with pytest.raises(ValueError, match="持仓缺少"):
        board.account({1:[event]}, 1, 3)


def test_study_counts_every_signal_once_including_last_day(board, monkeypatch, tmp_path):
    """用构造的独立日历核验 SQL 时间边界及三组信号汇总。"""
    from contextlib import nullcontext
    from datetime import date, timedelta

    days = [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(22)]
    with duckdb.connect() as db:
        db.execute("CREATE TEMP TABLE sessions_v2 AS SELECT unnest(range(1,23)) AS k")
        db.execute("""
            CREATE TEMP TABLE universe AS
            WITH prices AS (
                SELECT k, CASE WHEN k=1 THEN 500 WHEN k<=2 THEN 550
                    WHEN k=22 THEN 666 ELSE 605 END AS cents FROM sessions_v2
            )
            SELECT k, '000001' AS c, cents, lag(cents,1,500) OVER (ORDER BY k) AS prev,
                   cents/100 AS p, prev/100 AS pc, prev/100 AS o, cents/100 AS h,
                   1 AS tr, 0 AS st, 1000000.0::DOUBLE AS amt, true AS ok
            FROM prices
        """)
        monkeypatch.setattr(board.rotation_history, "source", lambda *args: nullcontext(db))
        monkeypatch.setattr(board.rotation_history, "historical_days", lambda _: [])
        first, second, third = board.study(tmp_path, days, days[-1])["groups"]
        assert first["signals"] == 2 and first["closed"] == first["pending"] == 1
        assert first["account"]["closed"] == 1 and first["account"]["win"] == 100
        assert second["signals"] == second["pending"] == 1
        assert third["signals"] == 0 and third["mean"] is None
