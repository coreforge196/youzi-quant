"""条件选股仅接受固定字段，禁止传入可执行表达式。"""
import datetime as dt
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Filters(BaseModel):
    """涨跌幅使用百分数，均额使用亿元，量能按此前五日均量的倍数。"""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    minimum: float = Field(default=-5, ge=-11, le=11)
    maximum: float = Field(default=-1, ge=-11, le=11)
    previous: float = Field(default=8, ge=-100, le=100)
    turnover: float = Field(default=1, ge=0, le=1000)
    volume: Literal["any", "below", "at_least"] = "any"
    multiple: float = Field(default=1, ge=0.01, le=100)
    limit_up: bool = True


class Scan(BaseModel):
    """按已发布批次或指定历史交易日运行，输入不可混用。"""

    model_config = ConfigDict(extra="forbid")
    batch: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    day: dt.date | None = Field(default=None, ge=dt.date(2010, 1, 4), le=dt.date(2100, 1, 1))
    filters: Filters

    @model_validator(mode="after")
    def validate_source(self) -> Self:
        if (self.batch is None) == (self.day is None):
            raise ValueError("请选择唯一的行情来源")
        if self.filters.minimum > self.filters.maximum:
            raise ValueError("涨跌幅下限不能高于上限")
        if self.batch and not self.filters.limit_up:
            raise ValueError("近期股票池只支持已核验涨停的股票")
        return self
