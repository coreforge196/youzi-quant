"""未来留样仅写当天，重复任务不能用较晚的标题覆盖已有判断。"""
from datetime import datetime
from types import SimpleNamespace

import pytest

from youzi_quant.repositories import attention_pairs
from youzi_quant.repositories.repository import Repository
from youzi_quant.services import attention, attention_validation as audit


def test_capture_once_and_only_today(tmp_path, monkeypatch):
    repo = Repository(tmp_path)
    day = "2026-12-21"
    now = datetime.fromisoformat(day+"T18:11:00+08:00")
    monkeypatch.setattr(audit.Increment,"active_universe",lambda self:(day, {"600111"}))
    monkeypatch.setattr(audit.wave_preview,"snapshot",lambda *_:SimpleNamespace(names={"600111":"样本", "600222":"退市"}))
    def snapshot(repo, signal, at, source, listed, original):
        assert signal == day and listed == {"600111"} and not original
        return attention.Board(at=at.isoformat(),market=.4,items=[],latest=None,reports=0,vintage=None)
    monkeypatch.setattr(attention,"screen",snapshot)
    assert not audit.capture(repo,now.replace(hour=17))
    assert not audit.capture(repo,now.replace(day=22))
    assert not attention_pairs.path(tmp_path,day).exists()
    assert "活跃观察 0 只" in audit.capture(repo,now)
    assert not audit.capture(repo,now.replace(hour=20))
    assert not attention_pairs.publish(tmp_path,day,b"{}")
    saved = audit.Comparison.model_validate_json(attention_pairs.path(tmp_path,day).read_bytes())
    assert saved.board.at == now.isoformat()
    assert not saved.enough_history
    assert len(list((tmp_path/"attention-pairs-v1").iterdir())) == 1
    with pytest.raises(ValueError):
        audit.capture(repo,now.replace(tzinfo=None))


def test_news_timing(tmp_path):
    repo = Repository(tmp_path)
    with repo.db() as db:
        for link,published,seen in (("已知",14,15),("收录晚",14,19),("发布晚",19,16)):
            start = f"2026-12-21T{published}:00:00+08:00"
            end = f"2026-12-21T{seen}:00:00+08:00"
            db.execute("INSERT INTO events(link,title,channel,published,first_seen,last_seen) VALUES(?,?,?,?,?,?)",
                       (link,"煤炭行业增长","财经",start,end,end))
    items,_ = repo.events("2026-12-18T18:00:00+08:00","2026-12-21T18:00:00+08:00")
    assert [r["link"] for r in items] == ["已知"]
