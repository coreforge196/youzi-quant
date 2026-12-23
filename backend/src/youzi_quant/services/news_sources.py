"""公开列表与订阅源。固定请求地址，限制响应大小，只收录可回查的原文链接。"""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
import json
import re
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

CN = timezone(timedelta(hours=8))
RSS = {"财经": "finance", "国内": "china"}
PAPER = {"股市": "gs", "要闻": "yw", "产经": "cj"}
EXCHANGE = {"交易所动态": "aboutus/trends/news", "交易所公告": "disclosure/notice/general"}
DISCLOSURE = "公司公告"
FEEDS = {
    **{name: "中新网" for name in RSS},
    **{name: "证券时报" for name in PAPER},
    **{name: "深交所" for name in EXCHANGE},
    DISCLOSURE: "深交所",
}


def plain(value: str) -> str:
    """仅保存纯文本片段。"""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", "", unescape(value))).strip()[:300]


def parse_feed(raw: bytes, channel: str, moment: datetime) -> list[tuple]:
    """读取带时区的 RSS 标题和公开摘要。"""
    if len(raw) > 1_000_000 or b"<!DOCTYPE" in raw.upper():
        raise ValueError("源格式异常")
    rows = []
    for node in ElementTree.fromstring(raw).findall("channel/item"):
        title = plain(node.findtext("title") or "")
        link = (node.findtext("link") or "").strip()
        url = urlsplit(link)
        if not title or url.scheme != "https" or url.netloc != "www.chinanews.com.cn":
            continue
        try:
            published = parsedate_to_datetime(node.findtext("pubDate") or "")
        except (TypeError, ValueError, OverflowError):
            continue
        if not published.tzinfo or published > moment:
            continue
        rows.append((link, title, channel, published.astimezone(CN).isoformat(), moment.isoformat(),
                     plain(node.findtext("description") or "")))
    return rows


def parse_paper(raw: bytes, channel: str, moment: datetime, reference: datetime) -> list[tuple]:
    """按栏目响应日期解释当天时分，旧稿按月日还原，拒绝未来时间。"""
    rows = []
    for block in re.findall(r'<li\b[^>]*>(.*?)</li>', raw.decode("utf8"), re.S):
        item = re.search(r'class="tt">\s*<a href="(/article/detail/\d+\.html)"[^>]*>(.*?)</a>', block, re.S)
        stamp = re.search(r'<span>((?:\d\d-\d\d )?\d\d:\d\d)</span>', block)
        if not item or not stamp:
            continue
        value = stamp[1]
        try:
            if len(value) == 5:
                value = reference.strftime("%m-%d ") + value
            year = reference.year - int(value[:5] > reference.strftime("%m-%d"))
            published = datetime.strptime(f"{year}-{value}", "%Y-%m-%d %H:%M").replace(tzinfo=CN)
        except ValueError:
            continue
        summary = re.search(r'class="text [^"]*">\s*<a[^>]*>(.*?)</a>', block, re.S)
        if published <= moment and plain(item[2]):
            rows.append(("https://www.stcn.com" + item[1], plain(item[2]), channel,
                         published.isoformat(), moment.isoformat(), plain(summary[1]) if summary else ""))
    return rows


def parse_exchange(raw: bytes, channel: str, moment: datetime) -> list[tuple]:
    """区分交易所发布和发行人披露，PDF 链接限定在深交所公告目录。"""
    rows = []
    for item in json.loads(raw)["data"]:
        try:
            if channel == DISCLOSURE:
                path = item["attachPath"]
                if not re.fullmatch(r"/disc/disk\d+/finalpage/[\d-]+/[\da-fA-F-]+\.(?i:pdf)", path):
                    continue
                link = "https://disc.static.szse.cn/download" + path
                published = datetime.strptime(item["publishTime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=CN)
            else:
                path = item["url"]
                if not re.fullmatch("/" + EXCHANGE[channel] + r"/t\d+_\d+\.html", path):
                    continue
                link = "https://www.szse.cn" + path
                published = datetime.fromtimestamp(item["pubTime"]/1000, CN)
            title = plain(item["title"])
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        if title and published <= moment:
            rows.append((link, title, channel, published.isoformat(), moment.isoformat(), ""))
    return rows


def fetch(channel: str, moment: datetime) -> list[tuple]:
    """每轮获取公开列表的最新一页，内容不足时不伪造缺失条目。"""
    data = None
    headers = {"User-Agent": "YouziQuant/1.2 (local research)"}
    if channel in RSS:
        url = f"https://www.chinanews.com.cn/rss/{RSS[channel]}.xml"
    elif channel in PAPER:
        url = f"https://www.stcn.com/article/list/{PAPER[channel]}.html"
    elif channel in EXCHANGE:
        url = f"https://www.szse.cn/{EXCHANGE[channel]}/index.json"
    else:
        url = "https://www.szse.cn/api/disc/announcement/annList"
        headers["Content-Type"] = "application/json"
        dates = [(moment.date()-timedelta(days=1)).isoformat(), moment.date().isoformat()]
        data = json.dumps(dict(seDate=dates, pageSize=50, pageNum=1, channelCode=["listedNotice_disc"])).encode()
    with urlopen(Request(url, headers=headers, data=data), timeout=8) as res:
        raw = res.read(1_000_001)
        if len(raw) > 1_000_000 or urlsplit(res.url).netloc != urlsplit(url).netloc:
            raise ValueError("响应异常")
        if channel in RSS:
            return parse_feed(raw, channel, moment)
        if channel in PAPER:
            reference = parsedate_to_datetime(res.headers["Date"]).astimezone(CN)
            return parse_paper(raw, channel, moment, reference)
        return parse_exchange(raw, channel, moment)
