"""验证题材证据时间边界、行业覆盖和板块样本，全部使用隔离测试库。"""
from datetime import date, datetime

import duckdb

from youzi_quant.repositories.industries import industries
from youzi_quant.repositories.repository import Repository
from youzi_quant.services.industry_context import context, freeze


def test_point_in_time_and_strength(tmp_path):
    repo = Repository(tmp_path)
    with duckdb.connect(str(tmp_path / "ashare_pit.duckdb")) as db:
        db.execute("CREATE TABLE industry(snap_date DATE, security_id INT, industry TEXT)")
        db.execute("CREATE TABLE security_master(symbol TEXT,security_id INT,list_date DATE,delist_date DATE)")
        for index in range(6):
            db.execute("INSERT INTO security_master VALUES(?,?,'2020-01-01',NULL)", [f"60000{index}", index])
            db.execute("INSERT INTO industry VALUES ('2026-11-30',?,'C27医药制造业')", [index])
        db.execute("INSERT INTO industry VALUES ('2026-12-17',0,'C36汽车制造业')")
    assert industries(tmp_path, date(2026, 11, 29)) == (None, {})
    ticks = {f"60000{i}":dict(change=v, outside=i==5) for i,v in enumerate([2,1,1,-1,-1,-9])}
    sample = freeze(tmp_path, "2026-12-16", ticks)
    assert sample["groups"]["C27医药制造业"] == {"count":5,"up":3,"mean":0.4,"strong":True}
    ticks["600003"]["outside"] = True
    assert not freeze(tmp_path, "2026-12-16", ticks)["groups"]["C27医药制造业"]["strong"]
    first = "2026-12-17T10:20:00+08:00"
    later = "2026-12-17T10:22:00+08:00"
    repo.save_events([("a","创新药获批","产经",first,first), ("b","药品召回","国内",first,later),
                      ("c","药品召回","公司公告",first,first)])
    early = context(repo,datetime(2026,12,17,10,21))
    assert early["mapping"]["600000"] == "C27医药制造业"
    assert early["sectors"]["C27医药制造业"]["topics"] == ["医药健康"]
    assert early["topics"]["医药健康"]["risks"] == 0
    late = context(repo,datetime(2026,12,17,10,23))
    assert late["topics"]["医药健康"]["count"] == 2
    assert late["topics"]["医药健康"]["risks"] == 1
    assert late["topics"]["医药健康"]["article"]["link"] == "b"
