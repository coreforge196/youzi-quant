"""单独归档持续活跃池的两份排序。新消息只能影响当次查看。"""
from datetime import datetime, timedelta

from pydantic import BaseModel

from youzi_quant.repositories import attention_pairs
from youzi_quant.repositories.increment import Increment
from youzi_quant.repositories.repository import Repository
from youzi_quant.screening import quotes
from youzi_quant.services import attention, wave_preview
from youzi_quant.services.news_sources import CN


class Comparison(BaseModel):
    """保留可核验的信号时间、标题、资金和板块信息。"""
    day: str
    board: attention.Board
    baseline: list[str]
    earliest_seen: str | None

    @property
    def enough_history(self) -> bool:
        """只代表库龄，不能据此假定所有渠道均连续在线。"""
        return bool(self.earliest_seen and datetime.fromisoformat(self.earliest_seen)
                    <= datetime.fromisoformat(self.board.at) - timedelta(hours=72))


def compare(repo: Repository, moment: datetime) -> Comparison:
    """相同交易日、相同在市范围和相同股票池，唯一变化是是否读取标题。"""
    if moment.utcoffset() is None:
        raise ValueError("新闻对照缺少时区")
    at = moment.astimezone(CN)
    day = at.date().isoformat()
    if day != quotes.cutoff(at).isoformat():
        raise ValueError("未到收盘核验时刻")
    source = wave_preview.snapshot(repo.root, day)
    listed = {code for code, name in source.names.items() if name and "退" not in name}
    board = attention.screen(repo, day, at, source, listed, set())
    if board.reports is None:
        raise ValueError("新闻查询失败，不能视为零条")
    baseline = sorted(board.items, key=lambda r: (
        not attention.leading(board.market, r.breadth), -r.active5, -r.amount5, r.code))
    with repo.db() as db:
        earliest = db.execute("SELECT min(first_seen) FROM events WHERE first_seen<=?", (at.isoformat(),)).fetchone()[0]
    return Comparison(day=day, board=board, baseline=[r.code for r in baseline], earliest_seen=earliest)


def capture(repo: Repository, moment: datetime) -> str:
    """仅在当日已有核验日线时发布，重跑、休市和历史补采均不改写。"""
    if moment.utcoffset() is None:
        raise ValueError("归档缺少时区")
    at = moment.astimezone(CN)
    day = at.date().isoformat()
    if day != quotes.cutoff(at).isoformat() or attention_pairs.path(repo.root, day).exists():
        return ""
    scope = Increment(repo.root / "ashare_pit.duckdb").active_universe()
    if not scope or scope[0] != day:
        return ""
    pair = compare(repo, at)
    if not attention_pairs.publish(repo.root, day, pair.model_dump_json().encode("utf-8")):
        return ""
    original = pair.baseline[0] if pair.baseline else "无"
    revised = pair.board.items[0].code if pair.board.items else "无"
    return f" · 活跃观察 {len(pair.baseline)} 只，原首名 {original}，新闻排序首名 {revised}"
