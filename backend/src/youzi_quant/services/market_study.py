"""只用当时归档行业、已收录新闻、历史日线和本轮快照提取研究证据。"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from youzi_quant.services.news_sources import CN
from youzi_quant.services.news_analysis import TOPICS, group_news


def setups(pack: dict, prior: str, ticks: dict) -> list[dict]:
    """在基础池中独立寻找五日收窄缩量样本，保留当天已失效的情况。"""
    days = [day for day in pack["days"] if day <= prior][-10:]
    if len(days) != 10 or days[-1] != prior:
        return []
    results = []
    for code, tick in ticks.items():
        if tick["outside"]:
            continue
        bars = [pack["bars"][code].get(day) for day in days]
        if any(not bar or len(bar) < 5 or bar[4] <= 0 or bar[0] <= 0 for bar in bars):
            continue
        if any(left[0] != right[1] for left, right in zip(bars, bars[1:])):
            continue
        closes = [b[0] for b in bars[-5:]]
        low, high = min(closes), max(closes)
        before = sum(b[4] for b in bars[:5])
        recent = sum(b[4] for b in bars[-5:])
        if high*100 > low*106 or recent*5 > before*4:
            continue
        last = round(tick["price"] * 100)
        peak = round(tick["previous"] * (100 + tick["peak"]))
        if tick["peak"] >= 3:
            state = "已拉升"
        elif last < low:
            state = "跌破支撑"
        elif last > high:
            state = "突破观察"
        elif peak > high:
            state = "突破回落"
        elif last*100 >= high*98:
            state = "临近压力"
        else:
            state = "缩量整理"
        results.append(dict(code=code, name=tick["name"], state=state, support=low/100, pressure=high/100,
                            ratio=recent/before, price=tick["price"], change=tick["change"], time=tick["time"],
                            volume=tick["volume"], previous=tick["previous"], peak=tick["peak"]))
    priority = ["临近压力", "突破观察", "缩量整理", "突破回落", "已拉升", "跌破支撑"]
    return sorted(results, key=lambda r: (priority.index(r["state"]), r["ratio"], r["code"]))


def breadth(pools: dict, prior: str, ticks: dict, rows: dict, news: list[dict], observed: str) -> dict:
    latest = {}
    for day in sorted(pools):
        if day > prior:
            continue
        for code, (_, sector, _) in pools[day].items():
            if code in ticks and not ticks[code]["outside"] and sector and sector != "暂无":
                latest[code] = sector
    sectors = defaultdict(set)
    for code, sector in latest.items():
        sectors[sector].add(code)

    def measure(name, codes):
        values = [ticks[c]["change"] for c in sorted(codes)]
        count = len(codes)
        up = sum(v > 0 for v in values)
        active = sum(rows.get(c, {}).get("state") == "active" for c in codes)
        mean = sum(values)/count
        return dict(name=name, count=count, up=up, share=up/count, mean=mean, active=active, codes=sorted(codes),
                    strong=count >= 3 and up*5 >= count*3 and mean > 0 and active > 0)

    cutoff = datetime.fromisoformat(observed).replace(tzinfo=CN)
    available = [n for n in news if cutoff-timedelta(days=7) <= datetime.fromisoformat(n["published"]) <= cutoff
                 and datetime.fromisoformat(n["first_seen"]) <= cutoff]
    topics = []
    evidence = group_news(available)
    for name, (_, keys) in TOPICS.items():
        links = [n for n in evidence if name in n["topics"] and n["tone"] in ("中性或不明", "积极措辞")
                 and n["status"] not in ("传闻或澄清", "计划或预期")]
        matched = [s for s in sectors if any(key in s for key in keys.split())]
        if not matched:
            continue
        row = measure(name, set().union(*(sectors[s] for s in matched)))
        row.update(news=len(links), source=links[0] if links else None, sectors=sorted(matched),
                   leading=row["strong"] and bool(links))
        topics.append(row)

    def priority(item):
        return (-item["share"], -item["mean"], -item["count"], item["name"])

    industries = [measure(s, codes) for s, codes in sectors.items()]
    samples = {c: dict(code=c, sector=s, name=ticks[c]["name"], change=ticks[c]["change"], time=ticks[c]["time"],
                       price=ticks[c]["price"], active=rows.get(c, {}).get("state") == "active")
               for c, s in latest.items()}
    return dict(covered=len(latest), samples=samples, sectors=sorted(industries, key=priority),
                topics=sorted(topics, key=priority))


def failure_summary(rows: dict) -> list[dict]:
    """避免一股多计，按固定次序选择首个未通过条件。"""
    counts = Counter()
    for row in rows.values():
        tick = row["current"]
        if row["state"] == "active":
            continue
        if not tick:
            counts["报价未核验，暂停判断"] += 1
        elif tick["outside"]:
            counts["超过价格范围"] += 1
        elif tick["peak"] >= 3:
            counts["日内最高涨幅达到 3%"] += 1
        elif tick["price"] <= tick["open"]:
            counts["回落至开盘价或以下"] += 1
        else:
            counts["较昨收涨幅低于 1%"] += 1
    return [dict(reason=reason, count=count) for reason, count in counts.most_common()]


def snapshot(repo, pack: dict, pools: dict, summary: dict, ticks: dict, rows: dict) -> dict:
    when = datetime.fromisoformat(summary["observed"]).replace(tzinfo=CN)
    news, _ = repo.events((when-timedelta(days=7)).isoformat(), when.isoformat())
    return dict(version="study-v1", shapes=setups(pack, summary["prior"], ticks),
                market=breadth(pools, summary["prior"], ticks, rows, news, summary["observed"]),
                failures=failure_summary(rows))
