"""模拟盘输入。外部只可指定委托条件，成交价和资金均由服务端计算。"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PaperInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class OpenAccount(PaperInput):
    day: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    capital: int = Field(ge=1, le=100_000_000)


class Revision(PaperInput):
    version: int = Field(ge=0)


class AutoBuy(Revision):
    """仅允许切换本账户的模拟自动买入，不接收股票名单或外部成交价格。"""
    enabled: bool


class IntradayPlan(AutoBuy):
    """切换触发条件后只处理新扫描。旧账户默认沿用启动前观察。"""
    trigger: Literal["prelaunch", "breakout", "momentum", "flow"] | None = None
    single_full: bool | None = None


class IntradayBuy(Revision):
    code: str = Field(pattern=r"^[0-9]{6}$")
    shares: int = Field(ge=100, le=1_000_000, multiple_of=100)
    limit: int = Field(ge=1, le=10_000_000)


class Order(IntradayBuy):
    side: Literal["buy", "sell"]
