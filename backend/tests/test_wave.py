"""研究形态不截取首名，且不可影响原始候选。"""
import hashlib
import json

import numpy as np

from youzi_quant.services import wave, wave_preview


def test_three_signals_and_all_tags():
    prices = np.full((3,21), 500)
    prices[:, 5] = 480
    prices[:, -1] = [500, 502, 506]
    prev = np.full_like(prices, 500)
    prev[:, 1:] = prices[:, :-1]
    amount = np.full_like(prices, 120_000_000)
    macd = np.zeros_like(prices)
    macd[0,-4:] = [-1, -4, -3, -2]
    macd[1,3] = 1
    macd[1,-1] = 1
    x = np.zeros((3,22))
    x[:,[5,13,19,21]] = [1, 1, .4, .7]
    x[2,5] = 1.3
    tags, matrix = wave.inputs(x, prices, prev, amount, macd)
    assert tags.tolist() == np.eye(3, dtype=bool).tolist()
    assert matrix.shape == (3,len(wave.FIELDS))
    assert matrix[:,22].tolist() == [1,1,1]
    # 突破可以同时满足龙回头，不丢掉其中任一标签。
    x[1,5] = 1.3
    tags, _ = wave.inputs(x, prices, prev, amount, macd)
    assert tags[1].tolist() == [False, True, True]


def test_model_guard_and_no_top_cutoff(monkeypatch, tmp_path):
    day = "2026-12-18"
    assert not wave_preview.preview(tmp_path, day, set()).ready
    blob = json.dumps(dict(model="测试", quarter="2026Q4", trained_through="2026-09-30")).encode()
    path = tmp_path / "wave-2026Q4.json"
    path.write_bytes(blob)
    monkeypatch.setattr(wave_preview, "DIGEST", hashlib.sha256(blob).hexdigest())
    codes = np.array([str(600001+i) for i in range(19)])
    names = {code:"测试股" for code in codes}
    names[codes[0]] = "*ST测试"
    names[codes[1]] = "测试基金"
    x = np.zeros((len(codes),len(wave.FIELDS)))
    x[:,0] = 6.2
    x[:,-1] = 1
    monkeypatch.setattr(wave_preview, "candidates", lambda *args:(codes, names, x))

    class Model:
        def feature_name(self):
            return list(wave.FIELDS)

        def predict(self, rows, num_threads):
            return -np.arange(len(rows), dtype=float)

    monkeypatch.setattr(wave_preview.lgb, "Booster", lambda **kw:Model())
    items = wave_preview.preview(tmp_path, day, set(codes[:-1])).items
    assert [r.code for r in items] == codes[2:-1].tolist()
    assert [r.rank for r in items] == list(range(1,17))
    assert not wave_preview.preview(tmp_path, "2027-01-05", set(codes)).ready
    path.write_bytes(blob+b" ")
    assert not wave_preview.preview(tmp_path, day, set(codes)).ready
