"""不改原策略信号，在候选集合内按当时的行业和公开信息做二次筛选。"""
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
import re

from youzi_quant.repositories.industries import close_changes, industries
from youzi_quant.repositories.repository import Repository
from youzi_quant.services.news_analysis import TOPICS, group_news
from youzi_quant.services.news_sources import CN


def breadth(mapping: dict[str, str], changes: dict[str, float]) -> dict[str, dict]:
    """股票等权，至少五个有效样本才判断行业强弱。"""
    groups = defaultdict(list)
    for code, change in changes.items():
        if code in mapping:
            groups[mapping[code]].append(change)
    result = {}
    for name, values in groups.items():
        count = len(values)
        up = sum(v > 0 for v in values)
        mean = sum(values)/count
        result[name] = dict(count=count, up=up, mean=mean, strong=count >= 5 and up*5 >= count*3 and mean > 0)
    return result


def freeze(root: Path, prior: str, ticks: dict) -> dict:
    """新轮次按本轮价格范围内的全部核验报价计数，不以候选股代表板块。"""
    vintage, mapping = industries(root, date.fromisoformat(prior))
    changes = {code: tick["change"] for code, tick in ticks.items() if not tick.get("outside")}
    return dict(vintage=vintage, groups=breadth(mapping, changes))


def context(repo: Repository, at: datetime) -> dict:
    """新闻、摘要须在信号时已收录。收盘对照采用最近核验日并单独标日期。"""
    cutoff = at.astimezone(CN) if at.tzinfo else at.replace(tzinfo=CN)
    prior = cutoff.date() - timedelta(days=1)
    vintage, mapping = industries(repo.root, prior)
    day, changes = close_changes(repo.root, cutoff.date() if cutoff.hour >= 18 else prior)
    groups = breadth(mapping, changes)
    news, _ = repo.events((cutoff-timedelta(days=7)).isoformat(), cutoff.isoformat())
    records = group_news(news)
    topics = {}
    for name, (_, keywords) in TOPICS.items():
        # 仅作行业检索，不把单一发行人的披露视为整个板块的消息。
        sources = [r for r in records if name in r["topics"] and r["evidence"] != "公司披露"]
        if not sources:
            continue
        risks = [r for r in sources if r["tone"] in ("风险提示", "多空并存") or r["status"] == "传闻或澄清"]
        latest = (risks or sources)[0]
        topics[name] = dict(count=len(sources), risks=len(risks), terms=keywords.split(),
                            article={k:latest[k] for k in ("title","link","published","first_seen","source","status","tone")})
    sectors = {}
    for name in sorted(set(mapping.values())):
        label = re.sub(r"^[A-Z]\d+", "", name)
        matched = [topic for topic, info in topics.items() if any(k in label for k in info["terms"])]
        sectors[name] = dict(label=label, topics=matched, close=groups.get(name))
    return dict(at=cutoff.isoformat(), vintage=vintage, mapping=mapping, sectors=sectors,
                close_day=day, topics=topics)
