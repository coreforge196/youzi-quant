"""逆势补位入口。选股、账户配置、定时买入共享同一份当日信号。"""
import datetime as dt
import hashlib
import json
import logging
import math
import re
from threading import Lock
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from youzi_quant.repositories import active_desks, pattern_review
from youzi_quant.repositories.flow_signals import FlowSignals
from youzi_quant.repositories.repository import Repository
from youzi_quant.repositories.industries import industries
from youzi_quant.screening import quotes
from youzi_quant.services import active_flow, attention, daily_strength, fill_strategy, flow_score, golden_window, strength_preview, wave_preview
from youzi_quant.services.flow_explanation import Attribution
from youzi_quant.services.paper import PaperDesk
from youzi_quant.services import smart_exit


def quarter(day: str) -> str:
    """按信号日所属的自然季度选择模型。"""
    date = dt.date.fromisoformat(day)
    return f"{date.year}Q{(date.month - 1) // 3 + 1}"


def recorded_before_open(stamp: dt.datetime, session: str) -> bool:
    """前瞻只接受下一交易日北京时间 09:15 之前已冻结的收盘信号。"""
    if stamp.utcoffset() is None:
        raise ValueError("首名记录缺少时区")
    return stamp < dt.datetime.combine(dt.date.fromisoformat(session), dt.time(9, 15), quotes.CN)


def last_weekday(moment: dt.datetime) -> str:
    """未确认休市时保守检查日期，实际自动买入另用当日指数核对相邻交易日。"""
    day = quotes.cutoff(moment)
    return (day - dt.timedelta(days=max(0, day.weekday() - 4))).isoformat()


class FlowHistoryRow(BaseModel):
    """选股页的历史摘要，收盘价以元计，空仓时股票信息为空。"""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    day: str
    created: str
    strategy: str = "量价择强"
    code: str | None
    name: str | None
    price: float | None
    reason: str


class PatternEvidence(BaseModel):
    """社区观察依据。价差与均线均用元，波幅由远到近列出。"""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    matched: list[Literal["nr7", "contraction", "pullback"]]
    width: float
    previous_min: float
    ranges: list[float]
    dry: float
    ma10: float
    prior_ma10: float
    low: float
    prior_close: float


class StrengthEvidence(BaseModel):
    """强势蓄势仅供核对。成交额为亿元，涨幅和距高回撤为小数。"""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    matched: bool
    active_days: int
    burst_days: int
    amount5: float
    distance: float
    return20: float
    industry_rank: int | None
    industry_size: int
    failed: list[str]
    public_buy_days: int | None = None


class WeakWatch(BaseModel):
    """主板不足三成时的独立量价观察，不占用正式名次。"""

    location: float = Field(gt=.5, le=1)
    up_amount_share: float = Field(gt=.5, le=1)
    position: int | None = None


class FlowCandidate(BaseModel):
    """初筛明细，涨幅和行业上涨占比均用小数，未打分时不填零。"""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    code: str
    name: str
    price: float
    change: float
    sector: float | None
    trend: bool
    closes: list[float] | None = None
    change5: float
    multiple: float
    ma20: float
    peak: float
    checks: list[bool] | None
    daily_features: list[float | None] = Field(default_factory=list, exclude=True)
    sector_stage: Literal["outside", "paused", "scored"] | None = None
    review_features: list[float | None] = Field(default_factory=list, exclude=True)
    review_positive: bool | None = None
    weak_watch: WeakWatch | None = None
    patterns: PatternEvidence
    strength: StrengthEvidence
    attribution: Attribution | None = None
    growth: float | None
    score: float | None
    rank: int | None
    state: Literal["eligible", "watch", "filtered"]
    reason: str


class FlowCandidates(BaseModel):
    """最近核验日的只读候选，不表示盘中买入信号。"""

    ready: bool
    day: str | None
    reason: str
    items: list[FlowCandidate]
    sector_floor: float | None = None
    sector_paused: bool = False
    omitted: int = 0
    waves: wave_preview.Preview | None = None
    focus: attention.Board | None = None


def official_ranking(signal: dict, rows: list[FlowCandidate]) -> list[dict]:
    """只发布正式入选，核验排名连续、代码唯一，首名与模拟入口完全一致。"""
    ranked = sorted((row for row in rows if row.state == "eligible"), key=lambda row: row.rank or 0)
    pick = signal["pick"]
    if (
        len(ranked) != signal["eligible"]
        or len({row.code for row in ranked}) != len(ranked)
        or any(row.rank != place for place, row in enumerate(ranked, 1))
        or bool(ranked) != bool(pick)
        or (ranked and any(getattr(ranked[0], key) != pick[key] for key in ("code", "price", "score")))
    ):
        raise ValueError("正式排名与首名不一致，暂停推荐和模拟买入")
    fields = {"rank", "code", "name", "price", "change", "score", "reason", "closes"}
    return [row.model_dump(include=fields) for row in ranked]


class FlowSelection:
    """只对最新连续核验日打分，异常时不给出替代股票。"""

    def __init__(self, repo: Repository, desk: PaperDesk):
        self.repo = repo
        self.root = repo.root
        self.history = FlowSignals(repo)
        self.desk = desk
        self._lock = Lock()
        self._cache_key: tuple | None = None
        self._cached: dict = {}
        self._detail_key: tuple | None = None
        self._detail_result: dict = {}
        self._detail_items: list[FlowCandidate] = []
        self._window_cache: tuple[tuple, list[dict], dict[str, str]] | None = None

    def _inputs(self, day: str) -> tuple:
        """即使缓存命中，模型文件也须存在且通过指纹校验。"""
        version = quarter(day)
        digest = flow_score.DIGESTS.get(version)
        if not digest:
            raise ValueError(f"{version} 暂无已验证的量价模型，暂停选股，不沿用上一季度")
        path = self.root / f"flow-{version}.json"
        if not path.is_file():
            raise ValueError(f"本机缺少 {version} 量价模型包，请先导出该季度模型")
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("量价模型包指纹不符，暂停选股，请重新核验")
        if day >= fill_strategy.START:
            fill_strategy.load(self.root, version)
            digest = fill_strategy.DIGESTS[version]
        stat = self.desk.store.market.path.stat()
        calendars = self.desk.store.market.folder / "raw"
        stamps = tuple(sorted((file.name, file.stat().st_mtime_ns) for file in calendars.glob("calendar-*.json")))
        return day, digest, stat.st_mtime_ns, stat.st_size, stamps

    def _check_day(self, status: list[dict], moment: dt.datetime, prior: str | None = None) -> str:
        """首名与明细共用交易窗口，落后、跨季或有缺口时都不可用。"""
        if not status:
            raise ValueError("请先在个股行情中更新沪深日线")
        day = status[-1]["day"]
        if not all(row["ready"] for row in status):
            raise ValueError("日线有未通过核验的交易日，请先补齐")
        if quarter(day) != quarter(moment.astimezone(quotes.CN).date().isoformat()):
            raise ValueError("量价模型与当前交易窗口跨季，请先核验新季度模型与日线")
        if day > quotes.cutoff(moment).isoformat():
            raise ValueError("行情尚未到收盘核验时点，请检查日期")
        if prior is not None and day != prior:
            raise ValueError(f"量价信号需使用前一交易日 {prior}，请先更新沪深日线")
        if prior is None and day < last_weekday(moment):
            raise ValueError(f"日线仅核验至 {day}，请更新沪深日线或核对休市日")
        return day

    def _validate(self, day: str, result: dict) -> dict:
        target = dt.date.fromisoformat(day)
        first = target.replace(day=1, month=1 + (target.month - 1) // 3 * 3)
        if (result["day"] != day or result["model"] != "flow" or result["quarter"] != quarter(day)
                or dt.date.fromisoformat(result["trained_through"]) >= first):
            raise ValueError("量价模型日期与训练时界不符")
        if not 0 <= result["eligible"] <= result["candidates"] or bool(result["pick"]) != bool(result["eligible"]):
            raise ValueError("量价候选数量或首名不一致")
        if result["pick"]:
            pick = result["pick"]
            breadth = result["breadth"]
            weak = (result.get("strategy") == "fill" and result.get("branch") == "sector"
                    and fill_strategy.allowed(breadth, pick.get("sector", 0))
                    and pick["score"] == pick["growth"])
            if (not math.isfinite(pick["score"]) or not math.isfinite(pick["growth"]) or pick["growth"] <= 0
                    or not 1 <= pick["price"] <= 10 or not (weak or .5 < breadth <= 1)):
                raise ValueError("量价首名未通过入围条件校验")
            context = dict(day=day, minimum=100, maximum=1000)
            quote = self.desk.quote(context, pick["code"])
            scope = self.desk.store.market.active_universe()
            if not scope or scope[0] != day or pick["code"] not in scope[1]:
                raise ValueError("量价首名不在当日在市名单，停止买入，不递补")
            if quote["reason"] or quote["close"] != round(pick["price"] * 100):
                raise ValueError("量价首名收盘价或上市状态不符，不递补")
            result["pick"] = dict(pick, name=quote["name"])
        return result

    def latest(self, moment: dt.datetime, *, prior: str | None = None) -> dict:
        """盘中以新扫描确认的前一交易日为准，不能用落后一天的历史首名补单。"""
        day = None
        try:
            with self._lock:
                status = self.desk.store.market.status()
                day = status[-1]["day"] if status else None
                day = self._check_day(status, moment, prior)
                key = self._inputs(day)
                if key != self._cache_key:
                    ranking = None
                    if day >= fill_strategy.START:
                        scope = self.desk.store.market.active_universe()
                        if not scope or scope[0] != day or not scope[1]:
                            raise ValueError("当日在市名单缺失，请更新日线")
                        result, rows = fill_strategy.evaluate(self.root, day, scope[1])
                        self._validate(day, result)
                        self._detail_items = [FlowCandidate(**row) for row in rows]
                        ranking = official_ranking(result, self._detail_items)
                        self._detail_result = result
                        self._detail_key = key
                    else:
                        result = self._validate(day, flow_score.score(self.root, day))
                    if self._inputs(day) != key:
                        raise ValueError("打分期间行情或模型已变化，请刷新")
                    frozen = self.history.freeze(result, key[1])
                    # 列表仅用于展示，不改变原始信号指纹与已归档记录。
                    self._cached = frozen if ranking is None else dict(frozen, ranking=ranking)
                    self._cache_key = key
                return dict(self._cached, ready=True)
        except ValueError as exc:
            message = str(exc)
        except Exception:
            logging.exception("逆势补位评分失败")
            message = "逆势补位暂不可用，请检查模型和日线核验记录"
        return dict(ready=False, model="flow", day=day, quarter=None, trained_through=None,
                    breadth=None, candidates=0, eligible=0, pick=None, reason=message)

    def _current_evidence(self, status: list[dict], moment: dt.datetime,
                          focus: attention.Board | None = None) -> list[FlowCandidate]:
        """仅在查看时附上当前可读的买入榜旁证，不写入模型、首名、缓存或历史。"""
        if len(status) < 20 or (not self._detail_items and not focus) or moment.utcoffset() is None:
            return self._detail_items
        # status 经连续日线和交易日历校验。榜单可能晚于首次选股补齐，每次单独复核。
        records = []
        try:
            for session in status[-20:]:
                day = dt.date.fromisoformat(session["day"])
                path = self.root / "cache" / "public-buy" / f"{day}.json"
                before = path.stat()
                close = dt.datetime.combine(day, dt.time(15), quotes.CN)
                if not close.timestamp() <= before.st_mtime <= moment.timestamp():
                    return self._detail_items
                rows = active_desks.read(self.root, day.isoformat())
                after = path.stat()
                if (after.st_ino != before.st_ino or after.st_size != before.st_size
                        or after.st_mtime_ns != before.st_mtime_ns):
                    return self._detail_items
                for row in rows:
                    code = row["SECURITY_CODE"]
                    if (not isinstance(code, str) or len(code) != 6 or not code.isdigit()
                            or type(row["BUY"]) not in (int, float) or not math.isfinite(row["BUY"])
                            or any(not isinstance(row[key], str) or not row[key].strip()
                                   for key in ("OPERATEDEPT_CODE", "OPERATEDEPT_NAME", "EXPLANATION"))):
                        return self._detail_items
                records.extend(rows)
            evidence = active_flow.participation(records)
        except (OSError, KeyError, TypeError, ValueError, OverflowError, RecursionError):
            return self._detail_items

        days = {code: len({event["day"] for event in events}) for code, events in evidence.items()}
        if focus:
            for row in focus.items:
                row.public_buy_days = days.get(row.code, 0)
        items = []
        for item in self._detail_items:
            count = days.get(item.code, 0)
            strength = item.strength.model_copy(update={"public_buy_days": count})
            items.append(item.model_copy(update={"strength": strength}))
        return items

    def _review_paused(self, day: str, items: list[FlowCandidate]) -> list[FlowCandidate]:
        """仅在展示副本上复核取消市场限制的结果，区间外分数不作收益预测。"""
        targets = [row for row in items if row.sector_stage == "paused" or row.weak_watch]
        if not targets:
            return items
        try:
            pack = fill_strategy.load(self.root, quarter(day))
            x = np.asarray([row.review_features for row in targets], dtype=np.float32)
            growth, _ = fill_strategy.weak_scores(pack, day, x)
            outcomes = {row.code: bool(value > 0) for row, value in zip(targets, growth, strict=True)}
            indices = [i for i, row in enumerate(targets) if row.weak_watch]
            codes = np.array([targets[i].code for i in indices])
            amount = x[indices, fill_strategy.CORE.index("amount")]
            order = fill_strategy.observation_order(codes, amount, growth[indices])
            positions = {codes[i]: place for place, i in enumerate(order, 1)}
        except Exception:
            logging.exception("补位条件试算不可用，保留正式信号")
            return items
        reviewed = []
        for row in items:
            if row.code in outcomes:
                passed = outcomes[row.code]
                text = "周月预测均为正" if passed else "周月预测未同时为正"
                observation = row.weak_watch
                if observation:
                    observation = observation.model_copy(update={"position": positions[row.code]})
                row = row.model_copy(update={
                    "review_positive": passed,
                    "weak_watch": observation,
                    "reason": f"{row.reason}。放宽条件试算，{text}",
                })
            reviewed.append(row)
        return reviewed

    def candidates(self, moment: dt.datetime) -> FlowCandidates:
        """只读最新日的候选明细，不调用会冻结首名或修改账户的入口。"""
        day = None
        try:
            with self._lock:
                market = self.desk.store.market
                status = market.status()
                day = status[-1]["day"] if status else None
                day = self._check_day(status, moment)
                key = self._inputs(day)
                if key != self._detail_key:
                    scope = market.active_universe()
                    if not scope or scope[0] != day or not scope[1]:
                        raise ValueError("当日在市名单缺失，请更新日线")
                    evaluate = fill_strategy.evaluate if day >= fill_strategy.START else flow_score.candidates
                    result, rows = evaluate(self.root, day, scope[1])
                    self._validate(day, result)
                    if self._inputs(day) != key:
                        raise ValueError("打分期间行情或模型已变化，请刷新")
                    self._detail_items = [FlowCandidate(**row) for row in rows]
                    self._detail_result = result
                    self._detail_key = key
                self.history.verify(self._detail_result, key[1])
                waves = focus = source = None
                if day >= fill_strategy.START:
                    try:
                        scope = market.active_universe()
                        if not scope or scope[0] != day or not scope[1]:
                            raise ValueError("在市名单未核验")
                        source = wave_preview.snapshot(self.root, day)
                        waves = wave_preview.preview(self.root, day, scope[1], source)
                    except Exception:
                        logging.exception("短线形态读取失败")
                        waves = wave_preview.Preview(ready=False, reason="研究形态暂不可用，正式入选仍可查看")
                    if source is not None:
                        try:
                            waves.coils = wave_preview.coil_watches(source, scope[1])
                        except (ValueError, IndexError, KeyError, TypeError):
                            logging.exception("回踩观察读取失败，保留其他名单")
                        try:
                            original = {r.code for r in self._detail_items if r.state == "eligible"}
                            original.update(r.code for r in waves.items)
                            focus = attention.screen(self.repo, day, moment, source, scope[1], original)
                        except Exception:
                            logging.exception("动态关注读取失败，保留原名单")
                    if self._inputs(day) != key:
                        raise ValueError("研究期间行情发生变化，请刷新")
                result = self._detail_result
                sector = result.get("branch") == "sector"
                items = self._current_evidence(status, moment, focus)
                return FlowCandidates(
                    ready=True, day=day, waves=waves, focus=focus, reason=result["reason"],
                    items=self._review_paused(day, items),
                    sector_floor=fill_strategy.industry_floor(result["breadth"]) if sector else None,
                    sector_paused=sector and fill_strategy.paused(result["breadth"]),
                    omitted=result["candidates"] - len(items),
                )
        except ValueError as exc:
            message = str(exc)
        except Exception:
            logging.exception("量价明细读取失败")
            message = "量价明细暂不可用，请检查模型和日线核验记录"
        return FlowCandidates(ready=False, day=day, reason=message, items=[])

    def strength(self, moment: dt.datetime) -> strength_preview.Preview:
        """只读模型观察，复用原日线、在市名单、首名一致性检查，不写首名或账户。"""
        day = None
        try:
            with self._lock:
                market = self.desk.store.market
                day = self._check_day(market.status(), moment)
                key = self._inputs(day)
                scope = market.active_universe()
                if not scope or scope[0] != day or not scope[1]:
                    raise ValueError("当日在市名单缺失，请更新日线")
                original, result = strength_preview.preview(self.root, day, scope[1])
                self._validate(day, original)
                if self._inputs(day) != key:
                    raise ValueError("评分期间日线或模型已变化，请刷新")
                self.history.verify(original, flow_score.DIGESTS[quarter(day)])
                return result
        except ValueError as exc:
            message = str(exc)
        except Exception:
            logging.exception("强中择优研究评分失败")
            message = "强中择优暂不可用，请检查本机模型与核验日线"
        return strength_preview.Preview(ready=False, day=day, reason=message)

    def records(self, *, fill_only: bool = False) -> list[FlowHistoryRow]:
        """只读信号日所属季度的核验版本，不重新打分或用当前行情补充历史。"""
        records = []
        seen = set()
        snapshots = sorted(self.history.snapshots(), key=lambda r: r["model_digest"] in fill_strategy.DIGESTS.values(), reverse=True)
        for row in snapshots:
            day = row["day"]
            try:
                version = quarter(day)
                if fill_only and (day < fill_strategy.START or row["model_digest"] != fill_strategy.DIGESTS.get(version)):
                    continue
                if day in seen or row["model_digest"] not in (flow_score.DIGESTS.get(version), fill_strategy.DIGESTS.get(version)):
                    continue
                result = json.loads(row["result"])
                if result["model"] != "flow" or result["day"] != day or result["quarter"] != version:
                    continue
                pick = result["pick"]
                seen.add(day)
                records.append(FlowHistoryRow(
                    day=day, created=row["created"], reason=result["reason"],
                    strategy="逆势补位" if result.get("strategy") == "fill" else "量价择强",
                    code=pick["code"] if pick is not None else None,
                    name=pick.get("name") if pick is not None else None,
                    price=pick["price"] if pick is not None else None,
                ))
            except (KeyError, TypeError, ValueError):
                logging.warning("量价历史记录格式异常，已跳过 %s", day)
        return sorted(records, key=lambda item: item.day, reverse=True)

    def overview(self, moment: dt.datetime) -> dict:
        """刷新账户绑定状态，不将账户配置写入模型预测。"""
        accounts = [w["id"] for w in self.desk.store.accounts()
                    if w["auto_intraday"] and w["intraday_trigger"] == "flow"]
        signal = self.latest(moment)
        if signal.get("strategy") == "fill":
            report = pattern_review.smart_report(self.root)
            signal["backtest"] = report["backtest"] if report else None
            signal["exit_policy"] = smart_exit.VERSION
            signal["strategy_name"] = smart_exit.NAME
            field = "ranking"
            if not signal["pick"]:
                field = "daily"
                with self._lock:
                    synchronized = self._detail_key == self._cache_key and self._cached.get("day") == signal["day"]
                    rows = self._detail_items if synchronized else None
                if rows is None:
                    signal["daily_reason"] = "行情已更新，请刷新每日推荐"
                elif not rows:
                    signal["daily_reason"] = "当日没有通过初筛且仍在市的股票"
                else:
                    try:
                        signal["daily"] = daily_strength.preview(self.root, signal["day"], rows)
                    except Exception:
                        logging.exception("每日推荐独立评分失败")
                        signal["daily_reason"] = "每日推荐不可用，请检查当季排名模型与数据"
            if signal.get(field) and signal.get("industry_as_of"):
                # 仅关联模型使用的同版行业，不能用今天的行业覆盖旧信号。
                anchor = signal["industry_as_of"]
                vintage, groups = industries(self.root, dt.date.fromisoformat(anchor))
                if vintage == anchor:
                    signal[field] = [
                        dict(row, industry=re.sub(r"^[A-Z]\d+", "", groups.get(row["code"], "")))
                        for row in signal[field]
                    ]
            self._attach_window(signal, field)
        return dict(signal, accounts=accounts)

    def _attach_window(self, signal: dict, field: str) -> None:
        """指标仅加在展示副本，原冻结结果、模型指纹及模拟委托不变。"""
        day = signal["day"]
        try:
            market = self.desk.store.market
            ranked = signal.get(field, [])
            codes = frozenset(row["code"] for row in ranked)
            source = market.folder / "raw" / f"bars-{day}.json"
            stamp = source.stat()
            key = (self._cache_key, day, stamp.st_mtime_ns, stamp.st_size, codes)
            cached = self._window_cache
            if cached and cached[0] == key:
                _, watch, notes = cached
            else:
                scope = market.active_universe()
                if not scope or scope[0] != day:
                    raise ValueError("在市名单日期不一致")
                watch, notes = golden_window.screen(self.root, day, scope[1], set(codes))
                if self._inputs(day) != key[0] or source.stat().st_mtime_ns != stamp.st_mtime_ns:
                    raise ValueError("计算中数据发生变化")
                self._window_cache = (key, watch, notes)
            signal["golden"] = watch
            signal[field] = [dict(r, setup=notes.get(r["code"])) for r in ranked]
        except Exception:
            logging.warning("金叉观察读取异常，保留原模型结果", exc_info=True)
            signal["golden_error"] = "金叉与流通市值数据暂不可用"
