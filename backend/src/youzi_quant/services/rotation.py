"""收盘启动前形态、按时点计算的题材轮动及同题材相对领先分。"""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from functools import lru_cache

from youzi_quant.services.entry import before_breakout
from youzi_quant.services.news_analysis import TOPICS, group_news
from youzi_quant.services.news_sources import CN


# 两个题材的行业关键词完全相同，轮动排名只计一次，新闻保留两种叫法。
ALIASES = {"智能汽车": "汽车产业"}


@lru_cache(maxsize=512)
def mapped_topics(sector: str | None) -> tuple[str, ...]:
    """沿用现有行业关键词，仅作价格代理，允许多重归属。"""
    if not sector:
        return ()
    return tuple(topic for topic, (_, terms) in TOPICS.items()
                 if topic not in ALIASES and any(term in sector for term in terms.split()))


def rotation(sectors: list[tuple]) -> dict[str, list[dict]]:
    """每天从当时分类构建题材篮子。连续三个交易日才计算相对强度。"""
    groups = defaultdict(list)
    for day, sector, count, up, gain, vintage in sectors:
        groups[str(day)].append((sector, count, up, gain, vintage))
    output, previous, history = {}, {}, {}
    for day, rows in sorted(groups.items()):
        market = sum(r[3] for r in rows)/sum(r[1] for r in rows)
        baskets = defaultdict(list)
        for sector, count, up, gain, vintage in rows:
            for name in mapped_topics(sector):
                baskets[name].append((count, up, gain))
        scores, current = [], {}
        for name, parts in baskets.items():
            count = sum(p[0] for p in parts)
            if count < 5:
                continue
            mean = sum(p[2] for p in parts)/count
            share = 100*sum(p[1] for p in parts)/count
            series = history.get(name, [])[-2:] + [mean-market]
            current[name] = series
            if len(series) == 3:
                scores.append(dict(name=name, count=count, mean=mean, share=share, excess=sum(series)/3,
                                   market=market, breadth=100*sum(r[2] for r in rows)/sum(r[1] for r in rows),
                                   vintage=str(rows[0][4]), prior=previous.get(name, {}).get("rank")))
        scores.sort(key=lambda item: (-item["excess"], item["name"]))
        for rank, item in enumerate(scores, 1):
            strong = rank <= 3 and item["share"] >= 60 and item["mean"] > 0 and item["excess"] > 0
            was_strong = previous.get(item["name"], {}).get("strong", False)
            item.update(rank=rank, strong=strong, state=("延续" if was_strong else "转强") if strong
                        else ("转弱" if was_strong else "观察"))
        output[day] = scores
        previous = {item["name"]: item for item in scores}
        history = current
    return output


def news_at(day: str, articles: list[dict]) -> tuple[int, dict[str, dict]]:
    """收盘后才首次收录的报道不得回填当天。公司单独披露不当作板块证据。"""
    end = datetime.combine(date.fromisoformat(day), time(15), tzinfo=CN)
    start = end-timedelta(days=7)
    visible = [a for a in articles if start <= datetime.fromisoformat(a["published"]) <= end
               and datetime.fromisoformat(a["first_seen"]) <= end]
    news = [r for r in group_news(visible) if r["evidence"] != "公司披露"]
    evidence = {}
    for name in TOPICS:
        relevant = [r for r in news if any(ALIASES.get(t, t) == name for t in r["topics"])]
        risks = [r for r in relevant if r["tone"] in ("多空并存", "风险提示") or r["status"] == "传闻或澄清"]
        support = [r for r in relevant if r["tone"] == "积极措辞" and r["status"] != "计划或预期"]
        if risks or support:
            item = (risks or support)[0]
            evidence[name] = dict(positive=bool(support and not risks), risk=bool(risks),
                                  title=item["title"], link=item["link"], seen=item["first_seen"])
    return len(news), evidence


def shape(row: tuple) -> dict | None:
    """将收盘时才可见的价格与历史形态复核，风险幅度只用过去二十日。"""
    day, code, sector, cents, prev, high, ratio, support, ceiling, amount, swing, prices = row
    tick = dict(state="临近压力", price=cents/100, previous=prev/100, peak=(high*100/prev-1)*100)
    if not before_breakout(tick, prices):
        return None
    return dict(day=str(day), code=code, sector=sector or "未分类", price=cents/100, swing=swing,
                ratio=ratio, amount=amount, change=100*(cents/prev-1), distance=100*(ceiling/cents-1),
                support=support/100, pressure=ceiling/100, risk=max(3., min(6., 2.5*swing)))


def rank_day(candidates: list[dict], topics: list[dict], news: dict) -> tuple[list, list, list]:
    """各股只归入排名最前的强势题材，同分时按代码。"""
    strong = {topic["name"]: topic for topic in topics if topic["strong"]}
    buckets = defaultdict(list)
    ordered = sorted(candidates, key=lambda r: (r["distance"], r["ratio"], r["code"]))
    for row in ordered:
        name = next((n for n in strong if n in mapped_topics(row["sector"])), None)
        row.update(topic=name, score=None, leader=False, confirmed=False)
        if name:
            row["confirmed"] = news.get(name, {}).get("positive", False)
            buckets[name].append(row)
    leaders = []
    for name in strong:
        pool = buckets.get(name, [])
        for row in pool:
            score = 0.
            for field, weight in (("amount", 40), ("change", 30), ("distance", -20), ("ratio", -10)):
                better = sum((other[field]-row[field])*weight > 0 for other in pool)
                score += abs(weight)*(len(pool)-better)/len(pool)
            row.update(score=score, peers=len(pool))
        if pool:
            winner = min(pool, key=lambda r: (-r["score"], r["code"]))
            winner["leader"] = True
            leaders.append(winner)
    return ordered, [r for r in ordered if r["topic"]], leaders
