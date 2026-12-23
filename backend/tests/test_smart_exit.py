"""模拟账户退出只在核验日结算，测试数据均为隔离夹具。"""

from datetime import date, timedelta

import pytest
from youzi_quant.repositories.paper import PaperStore
from youzi_quant.services import smart_exit
from youzi_quant.services.paper import PaperDesk, fee


@pytest.fixture
def account(tmp_path, monkeypatch):
    """独立数据库，模拟首名按 5 元成交，买入日尚未结算。"""
    store = PaperStore(tmp_path)
    desk = PaperDesk(store)
    buy = {
        "code": "600001",
        "shares": 100,
        "price": 500,
        "side": "buy",
        "state": "filled",
        "settled": "2026-12-01",
        "source": "auto_intraday",
    }
    pos = {
        "close": 500,
        "prior_close": 500,
        "locked_today": 100,
        "shares": 100,
        "cost": 50040,
        "exit_plan": smart_exit.start(buy),
    }
    key = store.save(
        {
            "day": "2026-11-30",
            "cash": 960,
            "realized": 0,
            "fees": 40,
            "ledger": [],
            "positions": {"600001": pos},
            "orders": [buy],
            "auto_intraday": True,
            "single_full": True,
            "intraday_trigger": "flow",
            "intraday_day": buy["settled"],
        }
    )
    bar = {
        "st": False,
        "adjusted": False,
        "name": "测试",
        "trading": True,
        "volume": 5000,
    }
    monkeypatch.setattr(store, "bar", lambda *_: bar)
    monkeypatch.setattr(
        store,
        "following",
        lambda d: (date.fromisoformat(d) + timedelta(days=1)).isoformat(),
    )

    def advance(close, opening=None, **updates):
        data = store.get(key)
        held = data["positions"]["600001"]
        bar.update(
            close=close, pc=held["close"], opening=opening or held["close"], **updates
        )
        desk.advance(key, data["version"])
        return store.get(key)

    return store, key, advance


@pytest.mark.parametrize("gain,sign,due", [(1, 1, 8), (0, 1, 5), (1, -1, 5)])
def test_dual_confirmation_and_cash(account, monkeypatch, gain, sign, due):
    _, _, advance = account
    calls = []

    def vote(root, day, code, state):
        calls.append(day)
        assert len(state["path"]) == 5
        return {"gain": gain, "sign": sign}

    monkeypatch.setattr(smart_exit, "score", vote)
    for price in [500, 510, 510, 510, 520]:
        data = advance(price)
    assert data["positions"]["600001"]["exit_plan"]["due"] == due
    for _ in range(5, due):
        assert advance(520)["positions"]
    data = advance(522, 521)
    assert calls == ["2026-12-05"]
    assert not data["positions"] and len(data["orders"]) == 2
    order = data["orders"][1]
    assert order["source"] == "smart_exit" and order["price"] == 522
    assert order["fee"] == fee(52200, "sell")
    assert data["cash"] == data["ledger"][-1]["equity"] == 960 + 52200 - order["fee"]
    assert data["realized"] == order["pnl"] == 52200 - 50040 - order["fee"]


def test_stop_is_next_open_with_limit_down_delay(account):
    _, _, advance = account
    assert len(advance(480)["orders"]) == 1
    assert advance(440, 432)["positions"]["600001"]["exit_plan"]["deferred"]
    assert advance(440, trading=False)["positions"]
    data = advance(450, 446, trading=True)
    assert data["orders"][-1]["price"] == 446
    assert "止损" in data["orders"][-1]["reason"]


def test_trailing_stop_precedes_extension(account, monkeypatch):
    _, _, advance = account
    monkeypatch.setattr(smart_exit, "score", lambda *_: pytest.fail("已有退出指令"))
    for price in [500, 525, 540, 540, 521]:
        advance(price)
    order = advance(528, 524)["orders"][-1]
    assert order["price"] == 524 and "跟踪止盈" in order["reason"]


def test_missing_model_keeps_short_deadline(account):
    _, _, advance = account
    for price in [500, 505, 510, 515, 525]:
        data = advance(price)
    assert "未通过核验" in data["positions"]["600001"]["exit_plan"]["note"]
    assert advance(530)["orders"][-1]["price"] == 530


@pytest.mark.parametrize("action", ["legacy", "disable", "manual"])
def test_only_new_enabled_flow_positions(account, action):
    store, key, advance = account
    advance(480)
    data = store.get(key)
    if action == "legacy":
        data["positions"]["600001"].pop("exit_plan")
    elif action == "disable":
        data["auto_intraday"] = False
    else:
        data["orders"].append(
            {
                "code": "600001",
                "state": "pending",
                "side": "sell",
                "limit": 500,
                "shares": 100,
            }
        )
    store.save(data)
    data = advance(490)
    assert "exit_plan" not in data["positions"]["600001"]
    assert not any(o.get("source") == "smart_exit" for o in data["orders"])


def test_bad_artifact_and_quarter_are_rejected(tmp_path):
    with pytest.raises(ValueError, match="当季"):
        smart_exit.models(tmp_path, "2027-01-05")
    (tmp_path / "ma520-daily-hold-gain-2026Q4.txt").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="指纹"):
        smart_exit.models(tmp_path, "2026-12-21")
