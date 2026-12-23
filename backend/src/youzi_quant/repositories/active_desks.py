"""收盘后缓存公开买入榜，仅保存必要的营业部证据，不读取后续收益。"""
from datetime import date, timedelta
from collections import defaultdict

from youzi_quant.repositories.increment import Increment
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from urllib.request import urlopen

ENDPOINT = "https://datacenter-web.eastmoney.com/api/data/v1/get?"
FIELDS = "TRADE_DATE,SECURITY_CODE,OPERATEDEPT_CODE,OPERATEDEPT_NAME,EXPLANATION,BUY,TRADE_ID"


def download(day: str) -> list[dict]:
    """逐日核对页数、行数与交易日期，异常不发布半份榜单。"""
    if date.fromisoformat(day).isoformat()!=day:
        raise ValueError("日期无效")
    rows = []
    total = None
    for page in range(1,11):
        params = dict(reportName="RPT_BILLBOARD_DAILYDETAILSBUY",columns=FIELDS,
                      pageNumber=page,pageSize=1000,sortColumns="TRADE_DATE,TRADE_ID,OPERATEDEPT_CODE",
                      sortTypes="-1,1,1",source="WEB",client="WEB",filter=f"(TRADE_DATE='{day}')")
        with urlopen(ENDPOINT+urlencode(params),timeout=8) as response:
            payload = json.loads(response.read(2_000_000))
        result = payload.get("result")
        if not payload.get("success") or not result or not result.get("data"):
            raise ValueError("无完整买入榜")
        if total is None:
            total = result["count"]
        if total!=result["count"] or not 1<=result["pages"]<=10:
            raise ValueError("买入榜分页有变化")
        for row in result["data"]:
            if row["TRADE_DATE"][:10]!=day:
                raise ValueError("非请求交易日")
            rows.append({k:row[k] for k in FIELDS.split(",")})
        if page==result["pages"]:
            break
    if len(rows)!=total:
        raise ValueError("买入榜不完整")
    return rows


def read(root: Path, day: str) -> list[dict]:
    path = root/"cache"/"public-buy"/(date.fromisoformat(day).isoformat()+".json")
    rows = json.loads(path.read_bytes())
    if not rows or any(r["TRADE_DATE"][:10]!=day for r in rows):
        raise ValueError("公开买入榜日期错误")
    return rows


def collect(root: Path, days: list[str]) -> None:
    """补齐未缓存的已核验日，一次只提交一个完整交易日。"""
    folder = root/"cache"/"public-buy"
    folder.mkdir(parents=True,exist_ok=True)
    for day in days:
        try:
            read(root,day)
            continue
        except (OSError,KeyError,ValueError,TypeError):
            pass
        rows = download(day)
        with TemporaryDirectory(dir=folder) as temp:
            path = Path(temp)/(day+".json")
            path.write_text(json.dumps(rows,ensure_ascii=False,allow_nan=False),encoding="utf8")
            path.replace(folder/path.name)


def window(root: Path, prior: str) -> list[str]:
    """只用主板增量库中连续的二十个已核验日。"""
    days,_ = Increment(root/"ashare_pit.duckdb").window(date.fromisoformat(prior),20)
    if len(days)!=20 or days[0]!=prior:
        return []
    return days[::-1]


def bars(root: Path, days: list[str]) -> dict[str,list]:
    """成交额以元、价格以整数分返回，以信号日状态检查风险与上市天数。"""
    cutoff = (date.fromisoformat(days[-1])-timedelta(days=90)).isoformat()
    series = defaultdict(list)
    market = Increment(root/"ashare_pit.duckdb")
    with market.connect() as db:
        rows = db.execute("""
            SELECT symbol,name,close,pc,amount FROM prices
            WHERE day BETWEEN ? AND ? AND listed<=? AND trading=1 AND st=0 AND volume>0
                AND amount>0 AND close>0 AND pc>0 AND substr(symbol,1,2) IN ('00','60')
            ORDER BY symbol,day
        """,(days[0],days[-1],cutoff))
        for code,name,close,pc,amount in rows:
            series[code].append((name,round(close*100),round(pc*100),amount))
    return series
