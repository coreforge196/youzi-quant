"""用上一已核验交易日确定股票池，独立记录当日首次观测，不下单。"""
import datetime as dt
from collections.abc import Callable
from time import sleep

from youzi_quant.repositories.discovery import DiscoveryStore
from youzi_quant.repositories.repository import Repository
from youzi_quant.schemas.settings import PricePlan
from youzi_quant.screening import quotes, screen
from youzi_quant.services import industry_context, market_study, minutes, trials, watch_score
from youzi_quant.services.filters import historical_pool
from youzi_quant.services.intraday import validated, SURGE

# 给采集耗时和调度轮询留出余量。个股报价仍按三分钟过期。
INTERVAL = 120


def market_days(today: dt.date) -> tuple[str, str]:
    """用指数核对实际相邻交易日，长假、过期或缺失时不猜日期。"""
    try:
        days = quotes.index_sessions()
        if len(days) < 2 or days[-1] != today.isoformat():
            raise ValueError
        return days[-2], days[-1]
    except (RuntimeError, KeyError, IndexError, ValueError, TypeError) as exc:
        raise ValueError("无法确认今日交易日和前一交易日，可能休市或指数尚未更新") from exc


def qualifies(tick: dict) -> bool:
    return tick["price"] > tick["open"] and tick["change"] >= 1 and tick["peak"] < SURGE


def update_observations(previous: dict, ticks: dict, tracked: set[str], observed: str) -> dict:
    """所有判断均基于当次有效报价。缺报不视作失效，重复触发也不改变首次观测时间。"""
    rows = {}
    for code in previous.keys() | ticks.keys():
        tick = ticks.get(code)
        hit = bool(tick and not tick.get('outside') and qualifies(tick))
        if code not in previous:
            if not hit:
                continue
            rows[code] = dict(code=code, tracked=code in tracked, first=observed, initial=tick,
                              current=tick, state="active", follow=None)
            continue
        item = dict(previous[code])
        item.update(current=tick, state="missing" if not tick else "active" if hit else "ended")
        # 报价发生在首次扫描完成之后才能用于后续观察，重复报价不产生收益。
        clock = tick["time"] if tick else ""
        trading = "09:30:00" <= clock <= "11:30:00" or "13:00:00" <= clock <= "15:00:00"
        if trading and item["first"][11:19] < clock <= observed[11:19] and not item["follow"]:
            item["follow"] = dict(time=tick["time"], price=tick["price"],
                                  change=100*(tick["price"]/item["initial"]["price"]-1))
        rows[code] = item
    return rows


class Discovery:
    def __init__(self, repo: Repository):
        self.repo = repo
        self.store = DiscoveryStore(repo)

    def plan(self) -> PricePlan:
        return self.repo.price_plan() or PricePlan(min_fen=100, max_fen=1500, capital=40000)

    @staticmethod
    def scope(plan: PricePlan) -> str:
        return f"opening-v1-{plan.min_fen}-{plan.max_fen}"

    def due(self, moment: dt.datetime) -> bool:
        clock = moment.time()
        if moment.weekday() >= 5 or not (dt.time(9, 30) <= clock <= dt.time(11, 30)
                                        or dt.time(13) <= clock <= dt.time(15)):
            return False
        if not self.store.enabled():
            return False
        last = self.store.last_run()
        return not last or (moment.replace(tzinfo=None) - dt.datetime.fromisoformat(last)).total_seconds() >= INTERVAL

    def read(self, day: str | None = None, scan_id: int | None = None) -> dict:
        plan = self.plan()
        scope = self.scope(plan)
        scan = self.store.latest(scope, day, scan_id)
        return dict(days=self.store.days(scope), enabled=self.store.enabled(), scan=scan,
                    rounds=self.store.rounds(scope, scan["day"]) if scan else [],
                    band=[plan.min_fen/100, plan.max_fen/100], today=dt.datetime.now(quotes.CN).date().isoformat())

    def minute_evidence(self, day: str, code: str, scan_id: int | None) -> dict:
        """先核对范围和观察记录，再读取该轮分时证据。回看补取的分时不参与当时评分。"""
        scan = self.store.latest(self.scope(self.plan()), day, scan_id)
        if not scan or code not in scan["rows"]:
            raise LookupError("未找到对应观察记录")
        saved = self.store.minutes(scan["id"], code)
        if saved:
            return saved
        payload = minutes.read_minutes(code, day, scan["rows"][code])
        payload["captured"] = dt.datetime.now(quotes.CN).strftime("%Y-%m-%d %H:%M:%S")
        return self.store.keep_minutes(scan["id"], code, payload)

    def scan(self, report: Callable[[str], None]) -> str:
        start = dt.datetime.now(quotes.CN)
        if start.weekday() >= 5 or start.time() < dt.time(9, 30):
            raise ValueError("尚无今日开盘行情，请在交易日开盘后扫描")
        prior, today = market_days(start.date())
        plan = self.plan()
        scope = self.scope(plan)
        report(f"核对 {prior} 主板基础池")
        try:
            pack, members, _ = historical_pool(self.repo, dt.date.fromisoformat(prior), plan)
        except (ValueError, LookupError) as exc:
            raise ValueError(f"请先在个股行情核验至 {prior}，{exc}") from exc
        if pack["days"][-1] != prior:
            raise ValueError(f"请先更新沪深日线至 {prior}")
        prices = {code: pack["bars"][code][prior][0] / 100 for code, *_ in members}
        if not prices:
            raise ValueError("当前价格范围内没有可核验的股票")
        with self.repo.db() as db:
            record = db.execute("""SELECT id FROM records WHERE day=? AND stamp <= ?
                                   ORDER BY rowid DESC LIMIT 1""", (prior, today+" 09:30:00")).fetchone()
        tracked = set()
        pools = {}
        if record:
            archive = self.repo.pack(record["id"])
            tracked = {p["code"] for p in screen.evaluate(archive, plan)["picks"]}
            pools = archive["pools"]
        codes = list(prices)
        ticks = {}
        outside = 0
        errors = 0
        for offset in range(0, len(codes), 80):
            group = codes[offset:offset+80]
            report(f"盘中扫描 {offset}/{len(codes)}，范围内报价 {len(ticks)-outside} 只")
            try:
                raw = quotes.quote_rows(group, timeout=5)
            except (OSError, UnicodeError):
                errors += 1
                if errors >= 3:
                    break
                continue
            moment = dt.datetime.now(quotes.CN)
            for row in raw:
                if len(row) < 35 or row[2] not in group or row[2] in ticks:
                    continue
                code = row[2]
                tick = validated(row, prices[code], moment)
                if not tick or tick['time'] < '09:30:00' or tick['time'] > moment.strftime('%H:%M:%S'):
                    continue
                rejected = bool(plan.rejection(round(tick['price'] * 100)))
                outside += int(rejected)
                ticks[code] = dict(tick, outside=rejected, volume=int(row[6]), name=row[1].strip(), open=float(row[5]), previous=prices[code])
            sleep(.18)
        if not ticks:
            raise ValueError("本次没有通过核验的报价，保留上次结果，请检查数据源")
        end = dt.datetime.now(quotes.CN)
        if end.date() != start.date():
            raise ValueError("跨日扫描作废，请重新扫描")
        observed = end.strftime("%Y-%m-%d %H:%M:%S")
        prior_scan = self.store.latest(scope, today)
        previous = {code:row for code,row in prior_scan["rows"].items() if code in prices} if prior_scan else {}
        rows = update_observations(previous, ticks, tracked, observed)
        rated = watch_score.rank_rows(rows, pack, prior)
        watch_score.attach_sectors(rows, pools, prior)
        previous_comparison = (prior_scan or {}).get("comparison") or {}
        comparison = watch_score.compare_groups(rows, observed, previous_comparison.get("reference"))
        summary = dict(day=today, prior=prior, observed=observed, total=len(codes), valid=len(ticks)-outside,
                       rating_version=watch_score.VERSION, rated=rated, comparison=comparison,
                       outside=outside, missing=len(codes)-len(ticks), tracked_available=bool(record),
                       new=len(rows)-len(previous), elapsed=round((end-start).total_seconds(), 1),
                       quote_time=max(t["time"] for t in ticks.values()))
        summary["industry"] = industry_context.freeze(self.repo.root, prior, ticks)
        study = market_study.snapshot(self.repo, pack, pools, summary, ticks, rows)
        prior_trial = (prior_scan or {}).get("study", {}).get("trial")
        study["trial"] = (trials.advance(prior_trial, observed, rows) if prior_trial
                          else trials.begin(rows, study["shapes"], observed, plan))
        summary["study"] = study
        self.store.save(scope, summary, rows)
        return f"{today} 范围内 {len(ticks)-outside}/{len(codes)} 只，首次满足 {summary['new']} 只，累计观察 {len(rows)} 只"
