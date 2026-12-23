"""自动选股仅允许配置收盘后的固定时段。"""
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator
from typing import Self
from typing import Literal


class Schedule(BaseModel):
    """时间均按北京时间，内置调度器每 30 秒检查一次。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: StrictBool = True
    sync_market: StrictBool = False
    run_time: str = Field(default="18:30", pattern=r"^(18|19|2[0-3]):(00|15|30|45)$")
    retry_minutes: Literal[15, 30, 60, 120] = 60


class PricePlan(BaseModel):
    """个人价格区间按分比较。本金按元保存，仅用于展示资金占比。"""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    min_fen: int = Field(ge=1, le=10000000)
    max_fen: int = Field(ge=1, le=10000000)
    capital: int = Field(ge=1, le=1000000000)

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.min_fen > self.max_fen:
            raise ValueError("最低价不能高于最高价")
        return self

    def rejection(self, price_fen: int) -> str:
        if price_fen < self.min_fen:
            return f"收盘低于 {self.min_fen / 100:g} 元"
        if price_fen > self.max_fen:
            return f"收盘高于 {self.max_fen / 100:g} 元"
        return ""
