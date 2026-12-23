"""在收盘边界内复用已有 R 筛选，不导入会覆盖基线的研究脚本。"""
import datetime as dt
from functools import lru_cache
from copy import deepcopy
import json
import logging
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
from typing import Callable

from youzi_quant.repositories.repository import Repository
from youzi_quant.repositories import active_desks
from youzi_quant.repositories.paper import PaperStore
from youzi_quant.services.paper import PaperDesk
from youzi_quant.services.model_paper import ModelPaper
from youzi_quant.services.auto_buy import AutoBuyer
from youzi_quant.services.flow_selection import FlowSelection
from youzi_quant.services.auto_intraday import IntradayBuyer
from youzi_quant.services.discovery import Discovery
from youzi_quant.services.events import Events
from youzi_quant.services import attention_validation, burst, pullback_model
from youzi_quant.repositories.increment import Increment, active_rows
from youzi_quant.services.stages import Stages, WINDOWS
from youzi_quant.schemas.settings import PricePlan
from youzi_quant.screening import quotes, screen
from youzi_quant.services.maintenance import run_maintenance
from youzi_quant.services.market_update import update as update_market


def now() -> str:
    return dt.datetime.now(quotes.CN).strftime("%Y-%m-%d %H:%M:%S")


def evaluate_full(pack: dict) -> dict:
    """只向原公式传递收盘、昨收参考价、成交额。"""
    end = pack["days"][-1]
    bars = {c: {d: r[:3] for d, r in rows.items() if d <= end}
            for c, rows in pack["bars"].items()}
    return screen.evaluate(dict(pack, bars=bars))


def evaluate(pack: dict) -> dict:
    result = evaluate_full(pack)
    result["missing"] = [r[1:4] for r in result.pop("excluded") if r[4] == "待核验"]
    return result


def follow(records: list[dict], calendar: list[str], bars: dict) -> list:
    """按市场交易日复合观察，缺失或停牌不向后挪日期。"""
    rows = []
    for record in records:
        day = record["date"]
        if day not in calendar:
            continue
        start = calendar.index(day) + 1
        for pick in record["picks"]:
            code = pick["code"]
            prices = bars.get(code, {})
            ratios = []
            for n, d in enumerate(calendar[start:start+5], 1):
                if d not in prices or min(prices[d][:3]) <= 0:
                    break
                ratios.append(prices[d][0] / prices[d][1])
                if n in (1, 3, 5):
                    rows.append((day, code, n, 100 * (math.prod(ratios) - 1)))
    return rows


def target_date(moment: dt.datetime) -> dt.date:
    """周末回看周五，工作日休市仍由双源核对保守拦截。"""
    day = quotes.cutoff(moment)
    return day - dt.timedelta(days=max(0, day.weekday() - 4))


class Lab:
    """共享数据目录的后台任务串行执行，查询不阻塞下载。"""

    def __init__(self, repo: Repository):
        self.repo = repo
        self.lock = repo.job_lock
        self.paper = PaperDesk(PaperStore(repo.root))
        self.model_paper = ModelPaper(repo.root)
        self.events = Events(repo)
        self.discovery = Discovery(repo)
        self.stages = Stages(self.discovery)
        self.flow = FlowSelection(repo, self.paper)
        self.intraday_buyer = IntradayBuyer(self.paper, self.discovery, self.flow)
        self.auto_buyer = AutoBuyer(self.paper, repo, self.personal)

    @property
    def last_check(self) -> str | None:
        return self.repo.last_check()

    @lru_cache(maxsize=128)
    def personal(self, batch: str, plan: PricePlan) -> dict:
        """以原始行情批次重筛，允许价格下限低于旧版的 2 元。"""
        result = screen.evaluate(self.repo.pack(batch), plan)
        result["missing"] = [r[1:4] for r in result["excluded"] if r[4] == "待核验"]
        return result

    def records(self) -> list[dict]:
        """当前个人设置的回看结果独立于不变的正式归档。"""
        plan = self.repo.price_plan()
        resolve = (lambda batch, _: deepcopy(self.personal(batch, plan))) if plan else None
        history = self.repo.records(resolve)
        if history:
            history[0]["picks"] = active_rows(self.repo.root, history[0]["picks"])
        return history

    def check_discovery(self, moment: dt.datetime) -> None:
        """只在调度进程内检查，错过的盘中时刻不补发。"""
        moment = moment.astimezone(quotes.CN)
        if not self.discovery.due(moment) or not self.lock.acquire(blocking=False):
            return
        try:
            job = self.repo.start("discovery", now(), origin="scheduled")
        except Exception:
            self.lock.release()
            raise
        self.execute(job, "discovery", moment, scheduled_scan=True)

    def check_stages(self, moment: dt.datetime) -> None:
        """所有阶段和原调度共用互斥锁，重启只检查当前有效窗口。"""
        moment = moment.astimezone(quotes.CN)
        if not self.lock.acquire(blocking=False):
            return
        job = None
        try:
            kind = self.stages.due(moment)
            if not kind:
                return
            job = self.repo.start(kind, moment.strftime("%Y-%m-%d %H:%M:%S"), origin="scheduled")
        finally:
            if job is None:
                self.lock.release()
        self.execute(job,kind,moment)

    def settle_models(self, moment: dt.datetime) -> None:
        """训练任务内串行结算，结算失败不推进自动任务的已处理日期。"""
        stamp = moment.astimezone(quotes.CN).strftime("%Y-%m-%d %H:%M:%S")
        job = self.repo.start("model_paper", stamp, origin="linked")
        try:
            message = self.model_paper.sync(moment)
        except Exception:
            logging.exception("模型模拟盘结算失败")
            self.repo.update(job, "结算核验失败，原账本保留", "failed")
            raise ValueError("模型训练已完成，模型模拟盘结算失败，请检查执行日志") from None
        self.repo.update(job, message, "success")

    def check_training(self, moment: dt.datetime) -> None:
        """仅在盘外处理新的连续核验日，进程重启后按持久化进度补查。"""
        now_cn = moment.astimezone(quotes.CN)
        if dt.time(9) <= now_cn.time() < dt.time(15, 45):
            return
        if not self.lock.acquire(blocking=False):
            return
        job = None
        try:
            settings = self.repo.training_settings()
            if not settings["enabled"]:
                return
            stamp = now_cn.strftime("%Y-%m-%d %H:%M:%S")
            if settings["retry_after"] and stamp < settings["retry_after"]:
                return
            store = Increment(self.repo.root / "ashare_pit.duckdb")
            days = store.verified_days(pullback_model.CUTOFF)
            target = days[-1] if days else pullback_model.CUTOFF
            if settings["processed"] == target and not pullback_model.needs_update(self.repo.root):
                return
            if settings["processed"] and settings["processed"] > target:
                return
            retry = (now_cn+dt.timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
            self.repo.training_attempt(retry)
            job = self.repo.start("train", stamp, origin="scheduled")
        finally:
            if job is None:
                self.lock.release()
        self.execute(job, "train", now_cn)

    def check_daily(self, moment: dt.datetime) -> None:
        """启动补查和收盘自动归档，共用手动操作的互斥锁。"""
        moment = moment.astimezone(quotes.CN)
        target = target_date(moment)
        if not self.lock.acquire(blocking=False):
            return
        job = None
        try:
            schedule, retry_after = self.repo.schedule()
            if not schedule.enabled:
                return
            stamp = moment.strftime("%Y-%m-%d %H:%M:%S")
            self.repo.record_check(stamp)
            if moment.date() == target and moment.time() < dt.time.fromisoformat(schedule.run_time):
                return
            row = self.repo.latest()
            kind = "daily"
            if row and row["day"] >= target.isoformat() and self.repo.published(row["id"]):
                if not schedule.sync_market and not self.paper.store.automated():
                    return
                latest = self.repo.last_update()
                if latest and latest["state"] == "success" and latest["started"] >= f"{target} 18:00:00":
                    return
                kind = "increment"
            if retry_after and moment < dt.datetime.fromisoformat(retry_after):
                return
            retry = moment + dt.timedelta(minutes=schedule.retry_minutes)
            self.repo.save_schedule(schedule, retry.isoformat())
            job = self.repo.start(kind, stamp, origin="scheduled")
        finally:
            if job is None:
                self.lock.release()
        self.execute(job, kind, moment)

    def collect(self, report: Callable[[str], None], moment: dt.datetime) -> str:
        report("核对搜狐与腾讯交易日")
        end = quotes.cutoff(moment)
        days = quotes.trading(end)
        quotes.check_dates(days, end)
        day = days[-1]
        if day < end.isoformat() and end.weekday() < 5:
            raise ValueError("截止日无新行情，可能休市或数据尚未更新")
        history = self.repo.records()
        if self.repo.price_plan():
            # 保留旧信号跟踪，并补充个人价格范围新增的低价股。
            for saved, personal in zip(history, self.records(), strict=True):
                existing = {p["code"] for p in saved["picks"]}
                saved["picks"].extend(p for p in personal["picks"] if p["code"] not in existing)
        extra = {p["code"] for r in history if r["date"] in days[:-1]
                 for p in r["picks"] if None in p["moves"]}
        report("读取前五个交易日的东方财富涨停池")
        pack = quotes.collect(days, self.repo.root / "cache", detailed=True, extra=extra,
                              progress=lambda i,n,e: report(f"日线 {i}/{n}，缺失 {e} 只"))
        report("核对腾讯简称与涨停价格")
        pack["names"] = quotes.confirm(sorted(pack["bars"]), day)
        result = evaluate(pack)
        moves = follow(history, days, pack["bars"])
        report("保存行情与后续表现")
        self.repo.save(pack, result, now(), moves)
        return f"{day} 核验 {result['valid']}/{result['total']} 只，已更新 {len(moves)} 项走势"

    def trends(self, batch: str, sample: Path) -> dict[str, list[float]]:
        """返回候选股最近 20 根有效收盘价，样例独立读取且不补造行情。"""
        limit = 20
        if batch != "example":
            selected = self.repo.selection(batch)
            if selected is None:
                raise LookupError("未找到选股记录")
            day, codes = selected
            if plan := self.repo.price_plan():
                codes = [item['code'] for item in self.personal(batch, plan)['picks']]
            return self.repo.recent_closes(batch, day, codes, limit)

        if not all((sample / name).is_file() for name in ("summary.json", "snapshot.json")):
            raise LookupError("未安装样例")
        summary = json.loads((sample / "summary.json").read_text("utf8"))
        bars = json.loads((sample / "snapshot.json").read_text("utf8"))["bars"]
        if plan := self.repo.price_plan():
            summary = screen.evaluate(json.loads((sample / "snapshot.json").read_text("utf8")), plan)
        result = {}
        for pick in summary["picks"]:
            code = pick["code"]
            rows = bars.get(code, {})
            dates = sorted(d for d, bar in rows.items() if d <= summary["date"] and bar[0] > 0)
            if dates and dates[-1] == summary["date"]:
                result[code] = [rows[d][0] / 100 for d in dates[-limit:]]
        return result

    @staticmethod
    def _restore_exclusions(result: dict, pack: dict) -> None:
        """旧版未存排除原因时，仅用原批次核对，复算不一致则停止解释。"""
        replay = evaluate_full(pack)
        if any(replay[key] != result[key] for key in ("date", "picks", "valid", "total", "issues")):
            raise ValueError("该批次复算与归档不符，无法还原排除原因")
        result["excluded"] = replay["excluded"]

    def explain_selection(self, batch: str, sample: Path) -> dict:
        """列出五个历史涨停池和每只股票的首次排除原因，不使用后续行情。"""
        if batch == "example":
            if not all((sample / name).is_file() for name in ("summary.json", "snapshot.json")):
                raise LookupError("未安装历史样例")
            result = json.loads((sample / "summary.json").read_text("utf8"))
            meta = json.loads((sample / "snapshot.json").read_text("utf8"))
        else:
            record = self.repo.selection_detail(batch)
            if record is None:
                raise LookupError("未找到已发布的选股记录")
            result = json.loads(record["result"])
            meta = json.loads(record["meta"])

        restored = "excluded" not in result
        if restored:
            self._restore_exclusions(result, meta if batch == "example" else self.repo.pack(batch))
        if plan := self.repo.price_plan():
            result = screen.evaluate(meta, plan) if batch == "example" else self.personal(batch, plan)
        pools = meta["pools"]
        dates = sorted(pools)
        if len(dates) != 5 or dates != meta["days"][-6:-1] or dates[-1] >= result["date"]:
            raise ValueError("涨停池日期与信号日不一致")
        entries = {}
        for day in dates:
            for code, (name, _, _) in pools[day].items():
                row = entries.setdefault(code, {"code": code, "dates": []})
                row["dates"].append(day)
                row["name"] = name

        picks = {item["code"]: item for item in result["picks"]}
        excluded = {item[1]: item for item in result["excluded"]}
        pending = sum(row[4] == "待核验" for row in result["excluded"])
        if (len(entries) != result["total"] or set(entries) != picks.keys() | excluded.keys()
                or len(result["picks"]) + len(result["excluded"]) != len(entries)
                or pending + result["valid"] != len(entries)):
            raise ValueError("股票池和选股记录数量不一致")
        for code, row in entries.items():
            if code in picks:
                row.update(state="入选", rank=picks[code]["rank"], reason="")
            else:
                row.update(state=excluded[code][4], rank=None, reason=excluded[code][3])
        return {
            "date": result["date"], "restored": restored,
            "days": [{"date": day, "count": len(pools[day])} for day in dates],
            "rows": sorted(entries.values(), key=lambda row: (row["rank"] or len(entries)+1, row["code"])),
        }

    def _report_data(self) -> tuple[dict, str]:
        """只展示已发布的批次。旧批次的排除明细由原始行情复核。"""
        record = self.repo.last_record()
        if not record:
            raise LookupError("尚无正式选股记录")
        result = json.loads(record["result"])
        if "excluded" not in result:
            self._restore_exclusions(result, self.repo.pack(record["id"]))
        if plan := self.repo.price_plan():
            result = deepcopy(self.personal(record["id"], plan))
        return result, record["stamp"]

    def latest_report(self) -> str:
        return screen.render(*self._report_data())

    def report_bundle(self) -> bytes:
        """沿用原有四种报告格式，每次请求使用独立的临时目录。"""
        result, stamp = self._report_data()
        result.pop("missing", None)
        payload = BytesIO()
        with TemporaryDirectory() as temp, ZipFile(payload, "w", ZIP_DEFLATED) as bundle:
            directory = Path(temp)
            screen.output(result, directory, stamp)
            for name in ("report.html", "summary.json", "candidates.csv", "excluded.csv"):
                bundle.write(directory / name, name)
        return payload.getvalue()

    def select(self) -> str:
        row = self.repo.latest()
        if not row:
            raise ValueError("请先采集行情")
        pack = self.repo.pack(row["id"])
        result = evaluate_full(pack)
        result["missing"] = [r[1:4] for r in result["excluded"] if r[4] == "待核验"]
        self.repo.publish(row["id"], result, now())
        if plan := self.repo.price_plan():
            result = self.personal(row["id"], plan)
        return f"{result['date']} 命中 {len(result['picks'])} 只，已归档"

    def execute(self, job: int, kind: str, moment: dt.datetime | None = None, *,
                scheduled_scan: bool = False) -> None:
        def report(message: str) -> None:
            self.repo.update(job, message)

        try:
            if kind in ("collect", "select", "daily"):
                row = self.repo.latest()
                moment = moment or dt.datetime.now(quotes.CN)
                target = target_date(moment).isoformat()
                if kind == "collect" or not row or row["day"] < target:
                    message = self.collect(report, moment)
                if kind in ("select", "daily"):
                    report("执行 R 强势回调筛选")
                    message = self.select()
                    self.repo.save_schedule(self.repo.schedule()[0])
            elif kind in WINDOWS:
                message = self.stages.run(kind, moment or dt.datetime.now(quotes.CN), report)
            elif kind == "discovery":
                message = self.discovery.scan(report)
                if scheduled_scan:
                    self.intraday_buyer.run()
            elif kind == "train":
                message, cutoff = pullback_model.train(self.repo.root, report)
                if self.model_paper.book.settings()["started"]:
                    self.settle_models(dt.datetime.now(quotes.CN))
                self.repo.training_finished(cutoff)
                if (self.repo.root/"timing-20.json").is_file():
                    report("核对启动前观察，仅在核验日变化后更新")
                    try:
                        message += burst.refresh_timing(self.repo.root, cutoff)
                    except Exception:
                        logging.exception("独立启动研究更新失败")
                        raise ValueError("主模型已完成，启动研究更新失败，请检查日志并重试训练") from None
            elif kind == "increment":
                end = quotes.cutoff(moment or dt.datetime.now(quotes.CN))
                message = update_market(self.repo.root / "ashare_pit.duckdb", report, end)
                self.repo.save_schedule(self.repo.schedule()[0])
            else:
                message = run_maintenance(kind, self.repo.root, report)
            if kind in ("select", "daily", "increment"):
                self.auto_buyer.sync(dt.datetime.now(quotes.CN))
            if kind == "increment":
                report("核验逆势补位")
                signal = self.flow.latest(dt.datetime.now(quotes.CN))
                message += " · 逆势补位 " + (signal["pick"]["code"] if signal["pick"] else signal["reason"])
                try:
                    scope = Increment(self.repo.root/"ashare_pit.duckdb").active_universe()
                    if scope and (days:=active_desks.window(self.repo.root,scope[0])):
                        report("核对近二十日营业部公开买入榜")
                        active_desks.collect(self.repo.root,days)
                        message += " · 公开买入榜 20/20 日"
                except Exception:
                    logging.exception("公开买入榜补采失败")
                    message += " · 公开买入榜未齐，仅使用量价强度"
                try:
                    message += attention_validation.capture(self.repo, dt.datetime.now(quotes.CN))
                except Exception:
                    logging.exception("持续活跃对照留样失败")
                    message += " · 活跃观察未留样，日线已更新"
            self.repo.update(job, message, "success")
        except Exception as exc:
            logging.exception("任务 %s 失败", job)
            reason = str(exc) if type(exc) is ValueError else "行情源或存储异常，请检查网络与服务日志"
            if kind == "train" and not isinstance(exc, ValueError):
                reason = "模型训练或样本核验失败，保留上次结果。请检查历史库及服务日志"
            self.repo.update(job, reason[:180], "failed")
        finally:
            self.lock.release()
