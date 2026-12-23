"""只读前瞻对照。只认可在下一交易日开始前就已保存的首名，绝不按结果补写。"""
import datetime as dt
import logging
import sqlite3
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from youzi_quant.repositories.forward_bars import read_forward
from youzi_quant.screening import quotes
from youzi_quant.screening.universe import board_reason
from youzi_quant.services import fill_strategy
from youzi_quant.services.flow_score import DIGESTS
from youzi_quant.services.flow_selection import FlowSelection, quarter, recorded_before_open
from youzi_quant.services.short_portfolio import AccountRules, replay, statistics

AFTER = "2026-12-18"


class ForwardResult(BaseModel):
    """仅含摘要。无成交和未平仓都不能当成胜率为零。"""

    signals: int
    bought: int
    closed: int
    remaining: int
    total: float | None
    win: float | None
    drawdown: float | None


class ForwardReview(BaseModel):
    """覆盖率分母是已有下一交易日行情的信号日数。"""

    state: Literal["waiting", "ready", "blocked"]
    reason: str
    after: str = AFTER
    through: str | None = None
    days: int = 0
    covered: int = 0
    missing: int = 0
    late: int = 0
    invalid: int = 0
    flow: ForwardResult | None = None
    discount: ForwardResult | None = None


class _Pick(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    code: str
    price: float = Field(ge=1, le=10)
    growth: float = Field(gt=0)
    score: float
    sector: float | None = None


class _Signal(BaseModel):
    """只读原模型产生的正式决策，观察行和当前股票池均不参与。"""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    model: Literal["flow"]
    strategy: Literal["fill"] | None = None
    branch: Literal["strength", "sector"] | None = None
    day: str
    quarter: str
    trained_through: str
    eligible: int = Field(ge=0)
    breadth: float = Field(ge=0, le=1)
    pick: _Pick | None

    @model_validator(mode="after")
    def check(self) -> "_Signal":
        target = dt.date.fromisoformat(self.day)
        start = target.replace(day=1, month=1 + (target.month - 1) // 3 * 3)
        if self.quarter != quarter(self.day) or dt.date.fromisoformat(self.trained_through) >= start:
            raise ValueError("季度或训练时界不符")
        if bool(self.eligible) != bool(self.pick):
            raise ValueError("首名与入围数不符")
        weak = (self.pick and self.strategy == "fill" and self.branch == "sector"
                and fill_strategy.allowed(self.breadth, self.pick.sector or 0)
                and self.pick.score == self.pick.growth)
        if self.pick and ((self.breadth <= .5 and not weak) or board_reason(self.pick.code)):
            raise ValueError("正式首名未过门槛")
        return self


def recorded(rows: list[sqlite3.Row], through: str) -> dict[str, tuple[dt.datetime, _Signal] | None]:
    """错误指纹和损坏的历史只标记不可用。不同版本首名不可混用。"""
    snapshots = {}
    for row in rows:
        day = row["day"]
        if not AFTER < day < through:
            continue
        try:
            packages = fill_strategy.DIGESTS if day >= fill_strategy.START else DIGESTS
            expected = packages.get(quarter(day))
            if not expected or row["model_digest"] != expected:
                snapshots.setdefault(day, None)
                continue
            signal = _Signal.model_validate_json(row["result"])
            if (day >= fill_strategy.START) != (signal.strategy == "fill"):
                raise ValueError("信号策略与版本不符")
            stamp = dt.datetime.fromisoformat(row["created"])
            if signal.day != day or stamp.tzinfo is None or quotes.cutoff(stamp).isoformat() < day:
                raise ValueError("首名日期与保存时间矛盾")
            snapshots[day] = (stamp.astimezone(quotes.CN), signal)
        except (TypeError, ValueError):
            snapshots[day] = None
    return snapshots


def measure(days: list[str], bars: dict, orders: dict, limit: int) -> ForwardResult:
    """分别占用独立的四万元资金，账户之间不共享持仓或可买名额。"""
    rules = AccountRules(limit=limit, price_band=(100, 1000), single_full=True,
                         dynamic=True, extend_winners=True)
    account = replay(orders, False, days, bars, 5, account=rules)
    metrics = statistics(account["ledger"], account["trades"])
    bought = metrics["closed"] + account["remaining"]
    if bought + account["skipped"] != len(orders):
        raise ValueError("入场信号对账失败")
    return ForwardResult(signals=len(orders), bought=bought, closed=metrics["closed"],
                         remaining=account["remaining"], win=metrics["win"],
                         total=metrics["total"] if bought else None,
                         drawdown=metrics["drawdown"] if bought else None)


def compare(days: list[str], bars: dict, snapshots: dict) -> ForwardReview:
    """实际开盘价只供撮合使用。先建立两组事前委托，再模拟资金占用。"""
    review = ForwardReview(state="ready", reason="", through=days[-1], days=len(days) - 1)
    primary, candidate = {}, {}
    for day, following in zip(days[:-1], days[1:], strict=True):
        if day not in snapshots:
            review.missing += 1
            continue
        item = snapshots[day]
        if item is None:
            review.invalid += 1
            continue
        stamp, signal = item
        if not recorded_before_open(stamp, following):
            review.late += 1
            continue
        review.covered += 1
        if not signal.pick:
            continue
        code = signal.pick.code
        today = bars.get((day, code))
        if (not today or not today[3] or today[4] or round(today[1] * 100) != round(signal.pick.price * 100)
                or (following, code) not in bars):
            raise ValueError("首次记录与核验日线不符或次日缺报")
        primary[day] = [dict(day=day, code=code, risk=3, price=signal.pick.price)]
        if signal.breadth > .7:
            candidate[day] = primary[day]
    if review.days != review.covered + review.missing + review.late + review.invalid:
        raise ValueError("前瞻信号数量未对平")
    review.flow = measure(days, bars, primary, 101)
    review.discount = measure(days, bars, candidate, 100)
    return review


def forward_review(flow: FlowSelection, moment: dt.datetime) -> ForwardReview:
    """从首次快照和已核验增量库重算，不调用会冻结快照的选股方法。"""
    try:
        cutoff = quotes.cutoff(moment).isoformat()
        sessions = [s for s in flow.desk.store.market.status() if AFTER < s["day"] <= cutoff]
        if any(not s["ready"] for s in sessions):
            raise ValueError("前瞻期间存在未核验日")
        if len(sessions) < 2:
            return ForwardReview(state="waiting", through=sessions[-1]["day"] if sessions else None,
                                 reason="等待新的收盘信号和下一交易日的核验行情。")
        through = sessions[-1]["day"]
        snapshots = recorded(flow.history.snapshots(), through)
        codes = {item[1].pick.code for item in snapshots.values() if item and item[1].pick}
        days, bars = read_forward(flow.root, AFTER, through, codes)
        if days != [s["day"] for s in sessions]:
            raise ValueError("日历与核验状态不一致")
        return compare(days, bars, snapshots)
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error):
        logging.getLogger(__name__).warning("前瞻回放未完成，请核对快照与增量行情", exc_info=True)
        return ForwardReview(state="blocked", reason="行情缺失或核验不一致，已暂停前瞻统计。")
