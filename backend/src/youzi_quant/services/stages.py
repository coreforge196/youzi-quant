"""分时观察只读已核验日线和当前公开快照，不连接任何模拟撮合入口。"""
import datetime as dt
import math
from time import sleep
from typing import Callable, Literal

from youzi_quant.repositories.stages import StageStore
from youzi_quant.screening import quotes, screen
from youzi_quant.services import entry, industry_context, market_study
from youzi_quant.services.discovery import Discovery, market_days
from youzi_quant.services.filters import historical_pool
from youzi_quant.services.intraday import validated

Stage = Literal["auction", "tail", "preview", "recheck"]
WINDOWS = {
    "auction": ("09:25", "09:30", 60),
    "tail": ("14:50", "14:57", 90),
    "preview": ("15:05", "15:30", 300),
    "recheck": ("15:30", "18:00", 600),
}


def current_stage(moment: dt.datetime) -> str | None:
    if moment.weekday() < 5:
        for key, (start, end, _) in WINDOWS.items():
            if start <= moment.strftime("%H:%M") < end:
                return key
    return None


def session_days(kind: str, day: dt.date) -> tuple[str,str]:
    """竞价时指数日线可能未发布，前日锚点仍须来自指数，另由当日成交快照确认开市。"""
    if kind != "auction":
        return market_days(day)
    try:
        raw = quotes.get("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000300,day,,,10,")
        dates = [dt.date.fromisoformat(r[0]) for r in raw["data"]["sh000300"]["day"]]
        if len(dates)<2 or dates!=sorted(set(dates)) or dates[-1]>day:
            raise ValueError
        prior = dates[-2] if dates[-1]==day else dates[-1]
        return prior.isoformat(), day.isoformat()
    except (KeyError, IndexError, ValueError, TypeError, RuntimeError) as exc:
        raise ValueError("未取得竞价前的指数交易日") from exc


def quote_amount(row: list[str]) -> float:
    """成交额以万元传入原策略，用量价范围核对单位。"""
    try:
        amount = float(row[37])
        average = amount*100/int(row[6])
        if math.isfinite(amount) and amount>0 and float(row[34])-.02 <= average <= float(row[33])+.02:
            return amount
    except (ValueError, IndexError, ZeroDivisionError):
        pass
    return 0.0


def candidates(kind: str, pack: dict, ticks: dict, windows: dict, today: str) -> tuple[list, list]:
    """启动前与强势回调分列，涨停仅按历史收盘价估算，等待正式核验。"""
    days = pack["days"]
    prior = days[-1]
    watch, pullbacks = [], []
    if kind == "auction":
        for code, tick in ticks.items():
            pc = round(tick["previous"]*100)
            opening = round(tick["open"]*100)
            if pc*101 <= opening*100 < pc*103 and tick["peak"] < 3:
                watch.append(dict(code=code, name=tick["name"], price=tick["price"], time=tick["time"],
                                  change=tick["change"], gap=(opening/pc-1)*100))
        return sorted(watch,key=lambda r:(-r["gap"],r["code"])), []
    for item in market_study.setups(pack, prior, ticks):
        code = item["code"]
        history = windows.get(code, [])
        if not entry.before_breakout(item, history):
            continue
        recent = history[-5:] if kind == "tail" else history[-4:]+[round(item["price"]*100)]
        watch.append(dict(item, trigger=(max(recent)+1)/100, support=min(recent)/100))
    watch.sort(key=lambda r:(r["trigger"]/r["price"],r["ratio"],r["code"]))
    if kind in ("preview", "recheck"):
        for code,tick in ticks.items():
            bars = pack["bars"][code]
            limits = [d for d in days[-5:] if bars[d][0]==(bars[d][1]*11+5)//10]
            if not limits:
                continue
            current = [round(tick["price"]*100), round(tick["previous"]*100), tick["amount"]]
            row, change, prev = screen.metrics(days+[today], {**bars,today:current},
                                               code,tick["name"],"",limits)
            if not screen.pullback_reason(row,change,prev):
                closes = [bars[d][0] for d in days[-4:]]+[current[0]]
                pullbacks.append(dict(row,time=tick["time"],change=row["r"],
                                      trigger=(max(closes)+1)/100,support=min(closes)/100))
    return watch, sorted(pullbacks,key=screen.sortkey)


class Stages:
    def __init__(self, discovery: Discovery):
        self.source = discovery
        self.store = StageStore(discovery.repo)

    def flags(self) -> dict:
        saved = self.store.flags()
        return {key:saved.get(key,True) for key in WINDOWS}

    def due(self, moment: dt.datetime) -> str | None:
        kind = current_stage(moment)
        if not kind or not self.source.repo.schedule()[0].enabled or not self.flags()[kind]:
            return None
        scope = self.source.scope(self.source.plan())
        if self.store.due(moment.date().isoformat(),scope,kind,moment,WINDOWS[kind][2]):
            return kind
        return None

    def read(self, moment: dt.datetime, day: dt.date | None = None) -> dict:
        plan = self.source.plan()
        today = moment.date().isoformat()
        target = day.isoformat() if day else today
        results = self.store.read(self.source.scope(plan),target)
        return dict(day=target,today=today,clock=moment.strftime("%H:%M:%S"),
                    results=results,band=[plan.min_fen/100,plan.max_fen/100])

    def run(self, kind: str, start: dt.datetime, report: Callable[[str], None]) -> str:
        if current_stage(start) != kind:
            raise ValueError("已离开当前任务时段")
        if not (self.source.repo.root / "ashare_pit.duckdb").is_file():
            raise ValueError("请先安装历史日线库")
        prior, today = session_days(kind,start.date())
        plan = self.source.plan()
        pack, members, _ = historical_pool(self.source.repo,dt.date.fromisoformat(prior),plan)
        if not members or pack["days"][-1] != prior:
            raise ValueError(f"请先核验至 {prior} 的主板日线")
        prices = {c:pack["bars"][c][prior][0]/100 for c,*_ in members}
        codes = list(prices)
        ticks = {}
        valid = 0
        closing = kind in ("preview","recheck")
        for offset in range(0,len(codes),80):
            group = codes[offset:offset+80]
            report(f"核对当日快照 {offset}/{len(codes)}")
            try:
                raw = quotes.quote_rows(group,timeout=5)
            except (OSError, UnicodeError):
                continue
            now = dt.datetime.now(quotes.CN)
            if now.date()!=start.date() or current_stage(now)!=kind:
                raise ValueError("已跨时段，本轮快照作废")
            seen = set()
            for row in raw:
                if len(row)<35 or row[2] not in group or row[2] in seen:
                    continue
                code = row[2]
                seen.add(code)
                tick = validated(row,prices[code],now,closing=closing)
                if not tick or tick["time"] > now.strftime("%H:%M:%S"):
                    continue
                if not closing and tick["time"][:5] < WINDOWS[kind][0]:
                    continue
                amount = quote_amount(row) if closing else 0
                if closing and not amount:
                    continue
                valid += 1
                if not plan.rejection(round(tick["price"]*100)):
                    ticks[code] = dict(tick,previous=prices[code],open=float(row[5]),name=row[1].strip(),
                                       outside=False,volume=int(row[6]),amount=amount)
            sleep(.18)
        if valid*100 < len(codes)*85:
            raise ValueError(f"有效快照 {valid}/{len(codes)}，低于 85%，本轮不发布")
        windows = self.source.store.price_windows(prior)
        watch, pullbacks = candidates(kind,pack,ticks,windows,today)
        end = dt.datetime.now(quotes.CN)
        if end.date()!=start.date() or current_stage(end)!=kind:
            raise ValueError("已跨时段，本轮快照作废")
        payload = dict(day=today, prior=prior, observed=end.strftime("%Y-%m-%d %H:%M:%S"),
                       total=len(codes), valid=valid, watch=watch, pullbacks=pullbacks,
                       industry=industry_context.freeze(self.source.repo.root, prior, ticks))
        self.store.save(self.source.scope(plan),kind,payload)
        summary = f"{today} 有效快照 {valid}/{len(codes)}，观察 {len(watch)} 只"
        return summary+ (f"，强势回调待核验 {len(pullbacks)} 只" if closing else "")
