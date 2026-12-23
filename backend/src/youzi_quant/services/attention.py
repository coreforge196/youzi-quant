"""动态关注名单。只读已核验日线和查看时已收录的报道，不参与模拟委托。"""
from datetime import date, datetime, timedelta
import logging
import re

import numpy as np
from pydantic import BaseModel, ConfigDict

from youzi_quant.repositories.industries import industries
from youzi_quant.repositories.repository import Repository
from youzi_quant.services import flow_score, flow_strength
from youzi_quant.services.news_analysis import group_news
from youzi_quant.services.news_sources import CN
from youzi_quant.services.wave_preview import Snapshot


class Article(BaseModel):
    """标题命中及其来源，不推断公司实际受益。"""
    title: str
    link: str
    source: str
    published: str
    first_seen: str
    scope: str
    cue: str


class Focus(BaseModel):
    """金额单位为亿元，占比为小数。"""
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    code: str
    name: str
    price: float
    change: float
    amount5: float
    liquid_days: int
    up_share: float
    active5: int
    active20: int
    bursts: int
    industry: str
    rank: int | None
    size: int
    breadth: float | None
    sustained: bool
    grade: str
    reason: str
    article: Article | None
    public_buy_days: int | None = None


class Board(BaseModel):
    """新闻查询截止时间与行情日期分开。"""
    at: str
    latest: str | None
    vintage: str | None
    market: float
    reports: int | None
    items: list[Focus]


# 采用行业名称中明确的词，避免把通用设备归为机器人、民航归为商业航天。
BROAD = re.compile("全国|全行业|行业|产业链|板块|多部门|国务院|发改委|工信部|交通运输部|能源局|新政|政策|全市场")
TERMS = "电力 燃气 航空运输 煤炭 钢铁 有色金属 石油 天然气 汽车 零售 软件 电子设备 医药 食品 纺织 房地产 铁路运输 建筑 造纸 互联网 电信 通用设备 专用设备 水上运输 电气机械 化学原料 服装 保险 银行 证券".split()


SYNONYMS = {
    "水上运输": ("水运", "港口", "航运", "海运"),
    "煤炭": ("煤价", "动力煤", "焦煤"),
    "医药": ("创新药", "药品"),
    "化学原料": ("化工",),
    "航空运输": ("民航", "航司"),
}


def headline(code: str, name: str, industry: str, records: list[dict]) -> Article | None:
    """同类取最新。风险优先，计划和未经确认的消息不作为积极证据。"""
    words = [w for w in TERMS if w in industry]
    for label, aliases in SYNONYMS.items():
        if label in industry:
            words.extend(aliases)
    symbol = re.compile(r"(?<!\d)" + re.escape(code) + r"(?!\d)")
    best = None
    priority = -1
    for row in records:
        title = row["title"]
        direct = bool(symbol.search(title) or (len(name) >= 3 and name in title))
        if not direct:
            if row["evidence"] == "公司披露" or not BROAD.search(title) or not any(w in title for w in words):
                continue
        risk = row["tone"] in ("风险提示", "多空并存") or row["status"] == "传闻或澄清"
        positive = (row["tone"] == "积极措辞" and row["status"] in ("公司披露", "交易所发布", "媒体报道")
                    and row["source"] != "历史来源" and not re.search("未获|未能|不予|未中标|否决|未通过", title))
        level = (4 if risk else 2 if positive else 0) + int(direct)
        if level <= priority:
            continue
        priority = level
        best = Article(scope="个股" if direct else "行业",
                       cue="风险待核" if risk else "积极措辞" if positive else "未确认",
                       **{k: row[k] for k in ("title", "source", "link", "published", "first_seen")})
    return best


def leading(market: float, sector: float | None) -> bool:
    """行业上涨占比至少六成且严格高于主板。"""
    return sector is not None and sector >= .6 and sector > market


def evaluate(evidence: dict, liquid: int, active: int, share: float, market: float,
             sector: float | None, article: Article | None) -> tuple[bool, str, str]:
    """逐项保留不足之处。行情和标题只能改变观察顺序。"""
    failures = list(evidence["failed"])
    if evidence["amount5"] < 2:
        failures.append("日均不足 2 亿")
    if liquid < 3:
        failures.append("过亿不足 3 天")
    if not active:
        failures.append("近 5 日无强势日")
    if share < .55:
        failures.append("上涨日成交占比不足 55%")
    if article and article.scope == "个股" and article.cue == "风险待核":
        return not failures, "风险待核", "个股标题有风险或澄清，先核对原文"
    if failures:
        return False, "活跃不足", "、".join(failures)
    if not leading(market, sector):
        return True, "个股活跃", "行业上涨不足六成或未强于主板"
    if article and article.cue == "风险待核":
        return True, "个股活跃", "行业有风险标题，暂不确认"
    if market <= .5:
        return True, "板块走强", "主板上涨未过半，降低观察优先级"
    if not article or article.cue != "积极措辞":
        return True, "板块走强", "暂缺明确积极报道"
    return True, "多项共振", f"主板上涨过半、行业领先、{article.scope}标题有积极措辞"


def screen(repo: Repository, day: str, moment: datetime, source: Snapshot,
           listed: set[str], original: set[str]) -> Board:
    """在宽池独立筛活跃股，同时为正式入选和形态命中补充对照数据。"""
    at = moment.astimezone(CN)
    vintage, mapping = industries(repo.root, date.fromisoformat(day) - timedelta(days=1))
    try:
        rows, _ = repo.events((at - timedelta(hours=72)).isoformat(), at.isoformat())
        records = group_news(rows)
        count = len(records)
    except Exception:
        logging.exception("动态观察新闻暂不可读")
        records, count = [], None
    bars, codes, sector, names = source[:4]
    mask = np.isin(codes, source.selected) | np.isin(codes, list(original))
    indices = np.flatnonzero(mask)
    measured = flow_strength.measure(bars, sector, indices)
    close, prev, amount = (bars[k][-5:] for k in ("close", "prev", "amount"))
    up = close > prev
    valid = bars["valid"][-1]
    total = np.bincount(sector[valid], minlength=int(sector.max())+1)
    advances = np.bincount(sector[valid & up[-1]], minlength=len(total))
    items = []
    for j, evidence in zip(indices, measured, strict=True):
        code = str(codes[j])
        if not evidence["matched"] and code not in original:
            continue
        name = names.get(code, "")
        if not flow_score._visible(code, name, listed):
            continue
        liquid = int((amount[:, j] >= 1e8).sum())
        active = int(((amount[:, j] >= 1e8) & (close[:, j]*100 >= prev[:, j]*103)).sum())
        share = float(amount[up[:, j], j].sum() / amount[:, j].sum())
        industry = re.sub(r"^[A-Z]\d+", "", mapping.get(code, ""))
        group = sector[j]
        breadth = float(advances[group]/total[group]) if group and total[group] >= 6 else None
        article = headline(code, name, industry, records)
        sustained, grade, reason = evaluate(evidence, liquid, active, share, source.breadth, breadth, article)
        if not sustained and code not in original:
            continue
        items.append(Focus(code=code, name=name, price=float(close[-1,j])/100,
                           change=float(close[-1,j]/prev[-1,j]-1), amount5=evidence["amount5"],
                           liquid_days=liquid, active5=active, up_share=share, active20=evidence["active_days"],
                           bursts=evidence["burst_days"], industry=industry, rank=evidence["industry_rank"],
                           size=evidence["industry_size"], breadth=breadth, article=article,
                           sustained=sustained, grade=grade, reason=reason))
    order = ["多项共振", "板块走强", "个股活跃", "活跃不足", "风险待核"]
    def priority(row: Focus) -> tuple:
        """同档先看新闻，负面最后，再按强势次数和成交额排序。"""
        cue = row.article.cue if row.article else ""
        news_rank = {"积极措辞": 0, "风险待核": 2}.get(cue, 1)
        return order.index(row.grade), news_rank, -row.active5, -row.amount5, row.code

    items.sort(key=priority)
    return Board(at=at.isoformat(), vintage=vintage, reports=count, market=source.breadth,
                 latest=max((r["published"] for r in records), default=None), items=items)
