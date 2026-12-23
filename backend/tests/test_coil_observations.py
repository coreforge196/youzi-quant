"""合成数据核对个股观察与训练时点，测试库独立。"""

import datetime as dt

import numpy as np
import pytest
from fastapi.testclient import TestClient
from youzi_quant.main import create_app
from youzi_quant.repositories.increment import Increment
from youzi_quant.services.coil import identify, observations


def sample():
    prices = [5.0] * 58 + [5.2, 5.1, 5.61]
    return [
        (
            (dt.date(2026, 1, 1) + dt.timedelta(days=i)).isoformat(),
            price,
            prices[max(0, i - 1)],
            1,
            0,
            80 if i == 59 else 100,
            "样本",
            None,
            price,
            price,
            price,
            1e8,
            "2010-01-01",
        )
        for i, price in enumerate(prices)
    ]


def test_snapshot_api(tmp_path):
    history = sample()
    db = Increment(tmp_path / "ashare_pit.duckdb")
    db.prepare([r[0] for r in history])
    for d, p, ref, tr, st, vol, name, _, h, l, o, amt, listed in history:
        db.publish(
            {"day": d, "ready": True},
            [(d, "600001", name, listed, o, h, l, p, ref, vol, amt, tr, st)],
            [],
        )
    client = TestClient(create_app(tmp_path))
    url = "/api/v1/outlook/600001/"
    assert client.get(url + history[58][0]).json()["coils"] == []
    (record,) = client.get(url + history[59][0]).json()["coils"]
    assert record["day"] == history[59][0] and record["active"] == 1
    assert record["ratio"] == pytest.approx(0.8)
    assert client.get(url + history[60][0]).json()["coils"] == [record]
    assert observations(history, "300001") == []


@pytest.mark.parametrize(
    "idx,col,value",
    [
        (5, 2, 5.03),
        (10, 3, 0),
        (5, 4, 1),
        (31, 6, "*ST样本"),
        (58, 11, None),
        (59, 11, 49999999),
        (59, 5, 100),
        (10, 12, None),
        (59, 12, "2026-01-01"),
    ],
)
def test_invalid_streak(idx, col, value):
    history = sample()
    row = list(history[idx])
    row[col] = value
    history[idx] = tuple(row)
    assert not observations(history, "600001")


def test_current_watches():
    from youzi_quant.services.wave_preview import Snapshot, coil_watches

    codes = np.array(["600001", "600002", "600003", "600004", "600005"])
    names = dict(
        zip(codes, ["样本甲", "ST样本", "基金", "样本乙", "样本丙"], strict=True)
    )
    x = np.zeros((len(codes), 34))
    x[:, 0] = 5.1
    x[:, 5] = 0.8
    bars = {}
    for key, col, scale in (("close", 1, 100), ("prev", 2, 100), ("amount", 11, 1)):
        values = np.array([round(r[col] * scale) for r in sample()[49:60]])
        bars[key] = np.tile(values[:, None], (1, len(codes)))
    bars["amount"][-1, 3] *= 2
    source = Snapshot(bars, codes, np.zeros(len(codes)), names, [], codes, x, 0.5)
    matches = coil_watches(source, set(codes[:-1]))
    assert [m.code for m in matches] == ["600004", "600001"]
    assert matches[0].active == 1 and matches[0].amount == 2
    assert not coil_watches(source, set())


def test_feature_alignment():
    rows = sample()[49:60]
    p, ref, amt = np.array(
        [[round(r[1] * 100), round(r[2] * 100), r[11]] for r in rows]
    ).T
    x = np.zeros((1, 22))
    x[0, 5] = 0.8
    passed, features = identify(x, p[None], ref[None], amt[None])
    assert (
        passed[0]
        and features[0, -2] == 1
        and features[0, -1] == pytest.approx(1 - 510 / 520)
    )
    x[0, 18] = np.nan
    assert not identify(x, p[None], ref[None], amt[None])[0][0]
    with pytest.raises(ValueError):
        identify(x, p, ref, amt)
