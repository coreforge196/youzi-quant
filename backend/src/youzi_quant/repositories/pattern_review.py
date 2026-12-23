"""只读已发布的社区对照摘要，接口不执行研究脚本。"""
import hashlib
import json
import math
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from youzi_quant.config import ROOT

REPORT = ROOT / "research" / "experiments_v3" / "community_44.json"
STRENGTH_SHA256 = "4537f09459e1df2317312ab63393aecf256803171bf40fde049be3c80be6a8de"


SMART_SHA = "aa91ad86c9a0b400b4e1485ab9072b3cc3707ed437bb2e0caa4b7740f832e874"


def smart_report(root: Path) -> dict | None:
    """图表与方法回测只能使用同一份已复核的智能止盈历史。"""
    try:
        blob = (root / "smart-exit-trades-v1.json").read_bytes()
    except OSError:
        return None
    if hashlib.sha256(blob).hexdigest() != SMART_SHA:
        return None
    return json.loads(blob)


class AccountResult(BaseModel):
    """单个账户的扣费回放结果，比例均为百分数。"""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    total: float
    stress: float
    drawdown: float = Field(ge=-100, le=0)
    win: float | None = Field(ge=0, le=100)
    trimmed: float
    signals: int = Field(ge=0)
    closed: int = Field(ge=0)
    candidates: int = Field(ge=0)


class Comparison(BaseModel):
    """对照各组使用相同初筛、日期和执行假设。"""

    flow: AccountResult
    nr7: AccountResult
    contraction: AccountResult
    pullback: AccountResult

    @model_validator(mode="after")
    def check_population(self) -> "Comparison":
        """拒绝发布信号日数量或入围样本量不同的对照。"""
        for result in (self.nr7, self.contraction, self.pullback):
            if (result.signals, result.candidates) != (self.flow.signals, self.flow.candidates):
                raise ValueError("对照与基准的信号覆盖不一致")
        return self


class LatestYear(BaseModel):
    """年初空仓独立重启的原量价账户，金额用元，收益率及占比为百分数。"""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    year: Literal["2026"]
    total: float = Field(ge=-100)
    stress: float = Field(ge=-100)
    trimmed: float = Field(ge=-100)
    drawdown: float = Field(ge=-100, le=0)
    win: float = Field(ge=0, le=100)
    closed: int = Field(gt=0)
    payoff: float = Field(gt=0)
    fees: float = Field(ge=0)
    top3_share: float = Field(ge=0, le=100)
    streak: int = Field(ge=0)
    streak_loss: float = Field(ge=0)

    @model_validator(mode="after")
    def check_streak(self) -> "LatestYear":
        """连亏不能超过平仓笔数，连亏金额和笔数应同时为零或同时为正。"""
        if self.streak > self.closed or bool(self.streak) != bool(self.streak_loss):
            raise ValueError("年度连亏摘要不一致")
        return self


class SelectionAudit(BaseModel):
    """与对应账户校验过的完整月、随机单选对照及启动机会拆解。"""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    months: int = Field(gt=0)
    hits: int = Field(ge=0)
    positive: int = Field(ge=0)
    month_median: float = Field(ge=-100)
    worst_month: float = Field(ge=-100)
    random_median: float = Field(ge=-100)
    ahead: int = Field(ge=0)
    trials: Literal[1000]
    opportunities: int = Field(ge=0)
    captured: int = Field(ge=0)
    occupied: int = Field(ge=0)
    free_rank_miss: int = Field(ge=0)
    free_unfilled_hit: int = Field(ge=0)
    locked_exits: int = Field(ge=0)
    locked_net: float

    @model_validator(mode="after")
    def check_counts(self) -> "SelectionAudit":
        """分母和互斥原因必须一致，完整月才纳入统计。"""
        if not (self.hits <= self.positive <= self.months and self.worst_month <= self.month_median):
            raise ValueError("月度结果不一致")
        if self.ahead > self.trials or self.opportunities != (
            self.captured + self.occupied + self.free_rank_miss + self.free_unfilled_hit
        ):
            raise ValueError("首名排序或机会日数量不一致")
        return self


class StrengthAccount(BaseModel):
    """实验 60 的模拟成交约束账户，仅发布扣费表现和计数。"""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    total: float = Field(ge=-100)
    stress: float = Field(ge=-100)
    trimmed: float = Field(ge=-100)
    win: float = Field(ge=0, le=100)
    drawdown: float = Field(ge=-100, le=0)
    closed: int = Field(gt=0)
    remaining: int = Field(ge=0, le=1)
    accelerated: int = Field(ge=0)
    hits: int = Field(ge=0)
    months: int = Field(gt=0)
    realized: float
    floating: float
    trimmed_realized: float
    trimmed_floating: float
    top3: float = Field(ge=0)

    @model_validator(mode="after")
    def check_counts(self) -> "StrengthAccount":
        # 单位为元。账户初始 4 万元，每个百分点对应 400 元。
        if not math.isclose(self.realized + self.floating, self.total * 400, abs_tol=.005):
            raise ValueError("标准账户已实现与浮动盈亏未对平")
        if not math.isclose(self.trimmed_realized + self.trimmed_floating, self.trimmed * 400, abs_tol=.005):
            raise ValueError("去三笔账户已实现与浮动盈亏未对平")
        if self.accelerated > self.closed or self.hits > self.months:
            raise ValueError("强势账户统计数量不一致")
        return self


class StrengthComparison(BaseModel):
    """三个账户同日起算，分别使用原首名、强势过滤和重新排序。"""

    base: StrengthAccount
    strong: StrengthAccount
    learned: StrengthAccount


# 固定摘要只含首末交易日、天数和扣费期末权益，期初承接上一笔期末。
PeriodEnd = tuple[str, str, int, float]
GOALS_SHA256 = "7ddc49945dc3366a1532fbba56184ede675b9497a194946d9822819911ae1838"


TIMING_SHA256 = "f0ed11e600ccc4e971913a44a8fde5e4c591b2675dac9e02c45d3cf0d7a9c77e"


class GoalAccount(BaseModel):
    """完整周统计由逐日账本计算，不能从平仓记录反推。"""

    model_config = ConfigDict(allow_inf_nan=False)
    summary: StrengthAccount
    days: int = Field(ge=242)
    annual: float
    week_count: int = Field(gt=0)
    forced_flat_weeks: int | None = Field(default=None, ge=0)
    week_hits: int = Field(ge=0)
    full: int = Field(ge=0)
    daily2: int = Field(ge=0)
    daily5: int = Field(ge=0)
    weeks: list[PeriodEnd]
    months: list[PeriodEnd]
    years: list[PeriodEnd]

    @model_validator(mode="after")
    def check_periods(self) -> "GoalAccount":
        """发布版本最后一日是周四，周、月、年均未结束。"""
        if not (0 <= self.daily5 <= self.daily2 <= self.full <= self.week_count
                and self.week_hits <= self.week_count == len(self.weeks) - 1
                and self.summary.months == len(self.months) - 1):
            raise ValueError("周期数量不符")
        for rows in (self.weeks, self.months, self.years):
            if not rows or sum(row[2] for row in rows) != self.days:
                raise ValueError("分期交易日数不符")
            if rows[-1][1] != "2026-12-17" or not math.isclose(
                rows[-1][3], 40000 + 400 * self.summary.total, abs_tol=.005
            ):
                raise ValueError("期末权益不符")
        return self


class GoalWindow(BaseModel):
    """主策略和两个研究方法分别建账。"""

    base: GoalAccount
    learned: GoalAccount
    joint: GoalAccount


class PatternReview(BaseModel):
    """固定的历史实验窗口。两个账户都从四万元独立起算。"""

    revision: Literal["community-44"]
    end: Literal["2026-12-17"]
    segments: dict[Literal["2017", "2024"], Comparison] = Field(min_length=2)
    goals: dict[Literal["2019", "2024"], GoalWindow] | None = None
    latest_year: LatestYear | None = None
    diagnostics: dict[Literal["2017", "2024", "2026"], SelectionAudit] | None = None
    strength: dict[Literal["2019", "2024", "2026"], StrengthComparison] | None = None


def _latest_year(source: dict, report: PatternReview) -> LatestYear | None:
    """年度文件独立校验，不能把上一期跨年账户的收益当成年初重启结果。"""
    try:
        payload = json.loads(REPORT.with_name("loss_46.json").read_bytes())
        if payload["revision"] != "flow-loss-46" or payload["end"] != report.end:
            return None
        year = report.end[:4]
        expected = source["annual"][year]["flow"]
        if type(expected) not in (float, int) or not math.isfinite(expected):
            return None
        segments = payload["segments"]
        for start, reference in report.segments.items():
            if start in segments and segments[start]["total"] != reference.flow.total:
                return None
        row = segments[year]
        trades = row["trades"]
        streak = trades["streak"]
        latest = LatestYear(
            year=year, total=row["total"], stress=row["stress"], trimmed=row["trimmed"],
            drawdown=row["drawdown"]["percent"], win=trades["win"], closed=trades["closed"],
            payoff=trades["payoff"], fees=row["fees"], top3_share=trades["top3_share"],
            streak=streak["count"], streak_loss=streak["loss"],
        )
        if not math.isclose(latest.total, expected, abs_tol=1e-10, rel_tol=0):
            return None
        if "net" in trades and not math.isclose(
            trades["net"] + row["floating"], 40000 * latest.total / 100, abs_tol=.01, rel_tol=0,
        ):
            return None
        return latest
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return None


def _diagnostics(report: PatternReview) -> dict[str, SelectionAudit] | None:
    """只读取已发布的三份摘要，逐段核实口径，拒绝拼接其他年度或其他模型的收益。"""
    try:
        ranks = json.loads(REPORT.with_name("rank_51.json").read_bytes())
        launches = json.loads(REPORT.with_name("funnel_52.json").read_bytes())
        executions = json.loads(REPORT.with_name("execution_53.json").read_bytes())
        if executions["revision"] != "execution-gap-53" or executions["end"] != report.end:
            return None
        if (ranks["revision"] != "rank-audit-51" or launches["revision"] != "launch-funnel-52"
                or ranks["end"] != report.end or launches["end"] != report.end):
            return None
        results = {}
        for key, months in (("2017", 84), ("2024", 35), ("2026", 11)):
            reference = report.latest_year if key == "2026" else report.segments[key].flow
            if reference is None:
                continue
            segment = ranks["segments"][key]
            selection = segment["standard"]
            base = selection["flow"]
            funnel = launches["segments"][key]
            if (base["months"] != months or segment["stress"]["flow"]["total"] != reference.stress
                    or base["drawdown"] != reference.drawdown
                    or any(row[name] != getattr(reference, name)
                           for row in (base, funnel["account"]) for name in ("total", "win", "closed"))
                    or segment["paired"]["days"] != funnel["signals"]
                    or (key != "2026" and funnel["signals"] != report.segments[key].flow.signals)
                    or funnel["opportunities"] > funnel["complete"]
                    or funnel["complete"] + funnel["incomplete"] != funnel["signals"]
                    or funnel["account_first"]["captured"] > reference.closed):
                return None
            trades = executions["segments"][key]
            locked = trades["groups"]["locked_cap"]
            if (trades["count"] != reference.closed or locked["count"] > reference.closed
                    or not math.isclose(trades["net"], reference.total * 400, rel_tol=0, abs_tol=.01)
                    or (not locked["count"] and locked["net"])):
                return None
            low, mid, high = selection["random"]["total"]
            if not -100 <= low <= mid <= high or not math.isfinite(high):
                return None
            results[key] = SelectionAudit(
                months=base["months"], hits=base["hits"], positive=base["positive"],
                month_median=base["month_median"], worst_month=base["worst_month"],
                random_median=mid, ahead=selection["ahead"], trials=ranks["trials"],
                opportunities=funnel["opportunities"], **funnel["account_first"],
                locked_exits=locked["count"], locked_net=locked["net"],
            )
        return results
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return None


def _strength(report: PatternReview) -> dict[str, StrengthComparison] | None:
    """独立核对已发布的模拟约束摘要，不能混用原日线回放的账户净值。"""
    try:
        # Git 在 Windows 检出时可能转为 CRLF，统一换行后再比对发布指纹。
        raw = REPORT.with_name("strength_rank_60.json").read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(raw).hexdigest() != STRENGTH_SHA256:
            return None
        payload = json.loads(raw)
        if payload["revision"] != "strength-rank-60" or payload["end"] != report.end:
            return None
        results = {}
        for key, months in (("2019", 60), ("2024", 35), ("2026", 11)):
            row = StrengthComparison.model_validate(payload["segments"][key])
            if any(account.months != months for account in (row.base, row.strong, row.learned)):
                return None
            results[key] = row
        return results
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return None


def _attach_coverage(end: str, full: GoalWindow, recent: GoalWindow) -> None:
    """只附加与当前回测同源的持仓覆盖下界，缺失时仍可查原收益。"""
    try:
        raw = REPORT.with_name("strength_timing_66.json").read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(raw).hexdigest() != TIMING_SHA256:
            return
        source = json.loads(raw)
        if source["revision"] != "strength-timing-66" or source["end"] != end:
            return
        for key, window in (("full", full), ("recent", recent)):
            bounds = source["constraints"][key]
            # 盈亏兼顾与强中择优共用强势池，只修改组内排序。
            for name, acc in (("base", window.base), ("learned", window.learned), ("learned", window.joint)):
                limit = bounds[name]["week"]
                if limit["count"] == acc.week_count and 0 <= limit["forced_zero"] <= acc.week_count - acc.week_hits:
                    acc.forced_flat_weeks = limit["forced_zero"]
    except (OSError, ValueError, TypeError, KeyError):
        return


def _goals(report: PatternReview) -> dict[Literal["2019", "2024"], GoalWindow] | None:
    """校验独立报告指纹，不向页面暴露模型参数或训练数据。"""
    try:
        raw = REPORT.with_name("strength_goals_63.json").read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(raw).hexdigest() != GOALS_SHA256:
            return None
        payload = json.loads(raw)
        if payload["revision"] != "strength-goals-63" or payload["end"] != report.end:
            return None
        full = GoalWindow.model_validate(payload["windows"]["2019"])
        recent = GoalWindow.model_validate(payload["windows"]["2024"])
        _attach_coverage(report.end, full, recent)
        return {"2019": full, "2024": recent}
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return None


def read_review() -> PatternReview | None:
    """仅传出校验过的分段统计。报告缺失或损坏不阻塞当前选股。"""
    try:
        source = json.loads(REPORT.read_bytes())
        if not isinstance(source, dict):
            return None
        # 可选摘要独立发布，不接受原对照文件里的同名字段。
        report = PatternReview.model_validate(source | {"latest_year": None, "diagnostics": None, "strength": None, "goals": None})
        report.latest_year = _latest_year(source, report)
        report.diagnostics = _diagnostics(report)
        report.strength = _strength(report)
        report.goals = _goals(report)
        return report
    except (OSError, ValueError):
        return None
