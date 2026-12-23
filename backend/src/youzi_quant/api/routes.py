"""工作台 HTTP 接口。任务类型与本机写操作均使用白名单。"""
import datetime as dt
import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Path as Parameter, Query
from fastapi.responses import HTMLResponse, Response

from youzi_quant.api.paper import paper_router
from youzi_quant.repositories.archive import Archive, chart as archive_chart, coverage
from youzi_quant.schemas.filters import Scan
from youzi_quant.repositories.archive import forecast_history
from youzi_quant.repositories.pattern_review import PatternReview, read_review
from youzi_quant.services import active_flow, briefing, burst, coil, entry, industry_context, outlook, pullback_model, stock_timing, study_review, trials
from pydantic import BaseModel, ConfigDict
from youzi_quant.services.filters import scan
from youzi_quant.services.flow_selection import FlowCandidates, FlowHistoryRow
from youzi_quant.services.strength_preview import Preview
from youzi_quant.services.forward_review import ForwardReview, forward_review
from youzi_quant.schemas.settings import PricePlan, Schedule
from youzi_quant.screening import quotes, screen
from youzi_quant.services.lab import Lab, now
from youzi_quant.services.live_candle import candle
from youzi_quant.services.download_history import history_status
from youzi_quant.services.intraday import Intraday
from youzi_quant.services.stages import Stage


class DiscoverySchedule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool


def create_router(lab: Lab, archive: Archive | None, sample: Path) -> APIRouter:
    """每个应用实例绑定独立的任务服务和数据目录。"""
    router = APIRouter(prefix="/api/v1")
    repo = lab.repo
    directory = repo.root
    router.include_router(paper_router(lab))

    events = lab.events
    intraday = Intraday(lab)

    @router.get("/flow")
    def flow_selection(response: Response) -> dict:
        """原量价首名仅供查看，读取接口不会提交模拟委托。"""
        response.headers["Cache-Control"] = "no-store"
        return lab.flow.overview(dt.datetime.now(quotes.CN))

    @router.get("/flow/candidates")
    def flow_candidates(response: Response) -> FlowCandidates:
        """只读量价初筛明细，展示入围、观察和未通过原因。"""
        response.headers["Cache-Control"] = "no-store"
        return lab.flow.candidates(dt.datetime.now(quotes.CN))

    @router.get("/flow/strength")
    def strength_preview(response: Response) -> Preview:
        """独立的强中择优观察页，按最近核验日显示排名和因子。"""
        response.headers["Cache-Control"] = "no-store"
        return lab.flow.strength(dt.datetime.now(quotes.CN))

    @router.get("/flow/pattern-review")
    def pattern_review() -> PatternReview | None:
        """已发布的形态优先回放，两段均为独立模拟账户。"""
        return read_review()

    @router.get("/flow/forward")
    def flow_forward(response: Response) -> ForwardReview:
        """只读前瞻对照。仅检查事前首名和后续核验行情，不生成新信号和委托。"""
        response.headers["Cache-Control"] = "no-store"
        return forward_review(lab.flow, dt.datetime.now(quotes.CN))

    @router.get("/flow/history")
    def flow_history(response: Response) -> list[FlowHistoryRow]:
        """按交易日倒序读取量价择强历史，保留无入选记录。"""
        response.headers["Cache-Control"] = "no-store"
        return lab.flow.records()

    @router.get("/active-flow")
    def active_stocks() -> dict:
        """只读最近二十个核验交易日的活跃强股和公开买入记录。"""
        return active_flow.latest(directory, lab.discovery.plan())

    @router.get("/entry")
    def entry_watch(strategy: entry.Strategy = "momentum") -> dict:
        """只查北京时间当日相邻两轮，不将旧交易日当作最新进场信号。"""
        return entry.read(lab.discovery, strategy, dt.datetime.now(quotes.CN))

    @router.get("/stages")
    def stages(day: dt.date | None = None) -> dict:
        """默认只读当天结果，禁止将昨日名单当成今日。"""
        return lab.stages.read(dt.datetime.now(quotes.CN),day)

    @router.put("/stages/{kind}")
    def configure_stage(kind: Stage, config: DiscoverySchedule, x_lab: Literal["local"] = Header()) -> dict:
        """各分时任务按独立开关和自动选股总开关共同生效。"""
        lab.stages.store.configure(kind,config.enabled)
        return lab.stages.flags()

    @router.get("/discovery")
    def discovery(day: dt.date | None = None, scan_id: int | None = Query(None, ge=1)) -> dict:
        """返回相同个人价格范围下最近一次或指定交易日的盘中发现。"""
        data = lab.discovery.read(day.isoformat() if day else None, scan_id)
        if data["scan"]:
            data["scan"].pop("study", None)
        return data

    @router.put("/discovery/schedule")
    def discovery_schedule(config: DiscoverySchedule, x_lab: Literal["local"] = Header()) -> dict:
        """只允许开关内置盘中观察，不接受脚本。"""
        lab.discovery.store.configure(config.enabled)
        return {"enabled": lab.discovery.store.enabled()}

    @router.get("/discovery/{day}/{code}/minutes")
    def discovery_minutes(day: dt.date, scan_id: int | None = Query(None, ge=1),
                          code: str = Parameter(pattern="^(00|60)[0-9]{4}$")) -> dict:
        """仅允许查看当日留存的观察股。"""
        try:
            return lab.discovery.minute_evidence(day.isoformat(), code, scan_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.get("/study")
    def study(day: dt.date | None = None, scan_id: int | None = Query(None, ge=1)) -> dict:
        """当时形态、行业、失效和另列的后续虚拟组合结算。"""
        return study_review.read(lab, day.isoformat() if day else None, now(), scan_id)

    @router.get("/model-paper")
    def model_accounts() -> dict:
        """仅返回模型模拟盘启用后的独立账户，不读取个人账户。"""
        return lab.model_paper.read()

    @router.put("/model-paper/schedule")
    def model_schedule(config: DiscoverySchedule, x_lab: Literal["local"] = Header()) -> dict:
        """控制当晚模型委托，关闭后保留账本，已有持仓继续按规则退出。"""
        if not lab.lock.acquire(blocking=False):
            raise HTTPException(409, "有任务正在执行，请稍后再试")
        try:
            stamp = now()
            lab.model_paper.book.configure(config.enabled, stamp)
            job = repo.start("model_paper", stamp, origin="config")
            message = "已开启，等待当晚训练，不补历史信号" if config.enabled else "已暂停接收新信号，原有委托和持仓继续结算"
            repo.update(job, message, "success")
            return lab.model_paper.book.settings()
        finally:
            lab.lock.release()

    @router.put("/study/model/schedule")
    def training_schedule(config: DiscoverySchedule, x_lab: Literal["local"] = Header()) -> dict:
        """设置盘外自动训练，只读已核验的历史与增量行情。"""
        repo.configure_training(config.enabled)
        return repo.training_settings()

    @router.get("/study/timing")
    def timing_report() -> dict | None:
        """前一日观察，三日启动与独立账户验证。"""
        return burst.read_early(directory)

    @router.get("/study/anticipate")
    def anticipate_report() -> dict | None:
        """首板前一日的连续两板专项对照。"""
        return burst.read_early(directory, timing=False)

    @router.get("/study/first-board")
    def first_board_report() -> dict | None:
        """返回仅供研究的首板延续模型和留出案例。"""
        return burst.read_first_board(directory)

    @router.get("/study/burst")
    def burst_report() -> dict | None:
        """读取最近完成的启动前急涨、连板模型独立对照。"""
        return burst.read(directory)

    @router.get("/study/model")
    def model_report() -> dict:
        """只读最近一次完整验证及最近收盘观察分，不触发训练和委托。"""
        records = lab.records()
        return pullback_model.read(repo.root, records[0] if records else None)

    @router.get("/study/performance")
    def study_performance() -> list[dict]:
        """独立交易日汇总，不回写历史轮次或模拟账户。"""
        scope = lab.discovery.scope(lab.discovery.plan())
        return trials.performance(lab.discovery.store.daily_trials(scope), lab.paper.store, now())

    @router.post("/study/{scan_id}/briefing")
    def study_brief(scan_id: int = Parameter(ge=1), x_lab: Literal["local"] = Header()) -> dict:
        """用户按轮次选择是否调用模型，已成功的轮次直接返回缓存。"""
        try:
            return study_review.generate(lab, events, scan_id, now())
        except ValueError as exc:
            if str(exc) in ("没有对应扫描证据", "研判正在生成，请稍后查看", "未取得完整研判",
                            "请在 backend/.env 配置 OPENAI_API_KEY", "没有通过证据核验的研判", briefing.INVALID_EFFORT):
                raise HTTPException(409, str(exc)) from None
            raise HTTPException(502, "复盘数据未通过校验") from None
        except Exception:
            raise HTTPException(502, "复盘生成失败，请检查模型配置和网络") from None

    @router.get("/briefing")
    def ai_config() -> dict:
        try:
            key, model, effort = briefing.settings()
        except ValueError as exc:
            raise HTTPException(409, briefing.INVALID_EFFORT) from exc
        return dict(configured=bool(key), model=model, reasoning_effort=effort)

    @router.post("/briefing")
    def ai_brief(x_lab: Literal["local"] = Header()) -> dict:
        """用户主动触发，只发送公开事件标题与时间。绝不回显服务商原始错误。"""
        try:
            return briefing.generate(events)
        except ValueError as exc:
            if str(exc) in (briefing.INVALID_EFFORT, "请在 backend/.env 填写 OPENAI_API_KEY", "研判正在生成，请稍后查看",
                            "没有可供研判的公开资料，请先更新事件", "未取得完整研判"):
                raise HTTPException(409, str(exc)) from None
            raise HTTPException(502, "模型未返回有效的结构化研判") from None
        except Exception:
            raise HTTPException(502, "OpenAI 调用失败，请核对密钥、模型权限、额度及网络") from None

    @router.get("/events")
    def news() -> dict:
        """近七日已采集的公开标题，独立于历史信号。"""
        return events.read()

    @router.get("/events/context")
    def sector_context(at: dt.datetime) -> dict:
        """按选股时刻查询行业快照、同业涨跌和近七天当时可见的消息。"""
        moment = at.astimezone(quotes.CN) if at.tzinfo else at.replace(tzinfo=quotes.CN)
        if moment.year < 1990 or moment > dt.datetime.now(quotes.CN):
            raise HTTPException(422, "请选择有效的历史时刻")
        return industry_context.context(repo, moment)

    @router.put("/events/schedule")
    def news_schedule(config: DiscoverySchedule, x_lab: Literal["local"] = Header()) -> dict:
        """启停新闻定时采集，与行情和模拟账户独立。"""
        repo.configure_news(config.enabled)
        return {"enabled": repo.news_enabled()}

    @router.post("/events")
    def sync_events(x_lab: Literal["local"] = Header()) -> dict:
        """刷新本机事件库，失败时保留历史。"""
        return events.collect()

    @router.get("/sectors/latest")
    def latest_sectors(response: Response) -> dict:
        """独立滚动的五日涨停分布，不写入选股批次。"""
        response.headers["Cache-Control"] = "no-store"
        return events.heat.report()

    @router.post("/sectors/latest")
    def refresh_sectors(x_lab: Literal["local"] = Header()) -> dict:
        """重新核对交易日期和最新一日涨停池。"""
        return events.heat.report(force=True)

    @router.get("/sectors/{batch}")
    def sectors(batch: str = Parameter(pattern="^[a-f0-9]{32}$")) -> dict:
        try:
            return events.sectors(batch)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.get("/price-plan")
    def price_plan() -> PricePlan | None:
        """读取本机个人选股范围。"""
        return repo.price_plan()

    @router.put("/price-plan")
    def save_price_plan(plan: PricePlan, x_lab: Literal["local"] = Header()) -> PricePlan:
        """只影响当前个人筛选，不改写原始归档。"""
        if not lab.lock.acquire(blocking=False):
            raise HTTPException(409, "有任务正在执行，请稍后保存")
        try:
            repo.save_price_plan(plan)
            return plan
        finally:
            lab.lock.release()

    @router.get("/settings")
    def settings() -> Schedule:
        return repo.schedule()[0]

    @router.put("/settings")
    def save_settings(config: Schedule, x_lab: Literal["local"] = Header()) -> Schedule:
        """修改后按新时间检查，不继承旧的重试等待。"""
        if not lab.lock.acquire(blocking=False):
            raise HTTPException(409, "有任务正在执行，请稍后保存")
        try:
            repo.save_schedule(config)
            return repo.schedule()[0]
        finally:
            lab.lock.release()

    @router.get("/report", response_class=HTMLResponse)
    def report(download: bool = False) -> Response:
        """以最近一次正式归档生成只读报告。"""
        try:
            if download:
                return Response(lab.report_bundle(), media_type="application/zip", headers={
                    "Content-Disposition": 'attachment; filename="youzi-quant-report.zip"',
                    "Cache-Control": "no-store",
                })
            body = lab.latest_report()
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return HTMLResponse(body, headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'",
        })

    @router.get("/status")
    def status() -> dict:
        """读取最近采集批次和操作日志。"""
        return dict(
            repo.status(), schedule=repo.schedule()[0], last_check=lab.last_check, plan=repo.price_plan(),
            market_cutoff=quotes.cutoff(dt.datetime.now(quotes.CN)).isoformat(),
            training=repo.training_settings(), model_paper=lab.model_paper.book.settings(),
            news_enabled=repo.news_enabled(), stages=lab.stages.flags(), market_cutoff_hour=quotes.CUTOFF, discovery_enabled=lab.discovery.store.enabled(),
        )

    @router.get("/jobs")
    def jobs(
        page: int = Query(1, ge=1, le=1_000_000),
        size: int = Query(10, ge=1, le=100),
        kind: Literal["daily", "collect", "select", "increment", "history", "verify", "baseline", "train", "model_paper", "auto_buy", "auto_intraday", "discovery", "auction", "tail", "preview", "recheck", "news"] | None = None,
        account: int | None = Query(None, ge=1, le=2**63 - 1),
        state: Literal["running", "success", "failed"] | None = None,
        sort: Literal["started", "kind", "state", "id"] = "id",
        direction: Literal["asc", "desc"] = "desc",
    ) -> dict:
        """分页查询本机完整运行日志，页码从 1 开始。"""
        return repo.job_page(page, size, kind, state, sort, direction, account)

    @router.get("/records")
    def records() -> list[dict]:
        """按日期和生成顺序倒序展示，样例仅在无归档时预览。"""
        history = lab.records()
        if history or not (sample / "summary.json").is_file():
            return history
        summary = json.loads((sample / "summary.json").read_text("utf8"))
        if plan := repo.price_plan():
            if not (sample / "snapshot.json").exists():
                return []
            summary = screen.evaluate(json.loads((sample / "snapshot.json").read_text("utf8")), plan)
            summary.pop("excluded")
        return [dict(id="example", stamp="", **summary)]

    @router.get("/records/{batch}/intraday")
    def watch_quotes(batch: str = Parameter(pattern="^[a-f0-9]{32}$")) -> dict:
        """按最近归档名单批量查看报价，不接受外部行情地址。"""
        try:
            return intraday.read(batch, dt.datetime.now(quotes.CN))
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.get("/records/{batch}/explanation")
    def explanation(batch: str = Parameter(pattern="^(example|[a-f0-9]{32})$")) -> dict:
        """解释所选批次的入池日期、入选名次及未入选原因。"""
        try:
            return lab.explain_selection(batch, sample)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.post("/scan")
    def compare(request: Scan, x_lab: Literal["local"] = Header()) -> dict:
        """同日比较自定义条件与强势回调，试算结果不写入正式归档。"""
        try:
            return scan(repo, request)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.get("/archive")
    def research(year: int | None = Query(None, ge=1990, le=2100),
                 code: str | None = Query(None, pattern="^[0-9]{6}$")) -> dict:
        """按年读取冻结研究信号，独立于实际运行记录。"""
        if not archive:
            return {"rows": [], "total": 0}
        info = archive.history(year, code)
        info["downloaded"] = 0
        if not info["full"]:
            info["downloaded"] = sum(p.stat().st_size for p in (directory / "parts").glob("*.bin"))
        return info

    @router.get("/history/status")
    def historical_file() -> dict:
        """读取历史库完整性及分片下载进度。"""
        return history_status(directory)

    @router.get("/coverage")
    def market_coverage() -> dict:
        """完整行情独立于研究输入和日常收盘选股。"""
        market = directory / "ashare_pit.duckdb"
        if market.exists():
            return coverage(market)
        size = sum(p.stat().st_size for p in (directory / "parts").glob("*.bin"))
        return {"full": False, "downloaded": size}

    @router.get("/outlook/{code}/{day}")
    def outlook_report(day: dt.date, code: str = Parameter(pattern="^[0-9]{6}$")) -> dict:
        """按指定截止日估计未来三个持有窗口，禁止用未来收盘。"""
        try:
            history = forecast_history(directory / "ashare_pit.duckdb", code, day)
            rows = [row[:11] for row in history]
            plan = lab.discovery.plan()
            result = outlook.estimate(rows, day.isoformat(), code=code, plan=plan)
            result["coils"] = coil.observations(history, code)
            result["timing"] = stock_timing.individual(rows, code, plan)
            result["breakout"] = stock_timing.individual(rows, code, plan, breakout=True)
            result["portfolio"] = stock_timing.portfolio(directory, code, day.isoformat(), lab.flow.records(fill_only=True))
            return result
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @router.get("/live-candle/{code}/{day}")
    def latest_candle(day: dt.date, code: str = Parameter(pattern="^(00|30|60|68)[0-9]{4}$")) -> dict:
        """用前一核验日请求当日临时日 K，历史查询不补未来数据。"""
        return candle(directory, code, day, dt.datetime.now(quotes.CN))

    @router.get("/archive/{code}/{day}")
    def past_chart(day: dt.date, code: str = Parameter(pattern="^[0-9]{6}$")) -> list:
        """查看指定历史日期之前的行情。"""
        rows = archive_chart(directory / "ashare_pit.duckdb", code, day)
        if not rows:
            raise HTTPException(404, "暂无完整日线")
        return rows

    @router.get("/trends/{batch}")
    def trends(batch: str = Parameter(pattern="^(example|[a-f0-9]{32})$")) -> dict[str, list[float]]:
        """按候选代码批量返回趋势图所需的收盘价，按日期升序排列。"""
        try:
            return lab.trends(batch, sample)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc

    @router.get("/chart/{batch}/{code}")
    def chart(batch: str = Parameter(pattern="^(example|[a-f0-9]{32})$"),
              code: str = Parameter(pattern="^(00|60)[0-9]{4}$")) -> list:
        """只返回当时保存的行情，不拼接后续价格。"""
        if batch == "example":
            if not (sample / "snapshot.json").exists():
                raise HTTPException(404, "未安装样例")
            data = json.loads((sample / "snapshot.json").read_text("utf8"))
            rows = [[d, r[0]/100] for d, r in sorted(data["bars"].get(code, {}).items())]
        else:
            rows = [[d, p/100, o/100, h/100, low/100, v, amt]
                    for _,d,p,_,amt,o,h,low,v in repo.bars(batch, code)]
        if not rows:
            raise HTTPException(404, "无对应行情")
        return rows

    @router.post("/jobs/{kind}", status_code=202)
    def submit(kind: Literal["collect", "select", "history", "increment", "verify", "baseline", "train", "discovery"], tasks: BackgroundTasks,
               x_lab: Literal["local"] = Header()) -> dict:
        """自定义请求头和同源策略阻止跨站表单触发采集。"""
        if not lab.lock.acquire(blocking=False):
            raise HTTPException(409, "已有任务在执行")
        try:
            job = repo.start(kind, now())
            tasks.add_task(lab.execute, job, kind)
            return {"id": job}
        except Exception:
            lab.lock.release()
            raise

    return router
