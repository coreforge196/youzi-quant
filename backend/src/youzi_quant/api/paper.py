"""本地模拟盘路由。不接收外部价格，不连接交易账户。"""
from datetime import datetime
from functools import wraps
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path

from youzi_quant.services import paper_intraday
from youzi_quant.schemas.paper import IntradayBuy, IntradayPlan, AutoBuy, OpenAccount, Order, Revision
from youzi_quant.screening.quotes import CN
from youzi_quant.services.lab import Lab


def local_write(x_lab: Literal["local"] = Header()) -> None:
    """与工作台其余写操作共用本机请求头约束。"""


def paper_errors(fn):
    """只向页面返回模拟业务错误，内部异常仍交给框架记录。"""
    @wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    return wrapped


def paper_router(lab: Lab) -> APIRouter:
    router = APIRouter(prefix="/paper", tags=["模拟盘"])
    desk = lab.paper
    write = [Depends(local_write)]

    @router.get("")
    @paper_errors
    def overview() -> dict:
        return dict(accounts=desk.store.accounts(), days=desk.store.days())

    @router.post("", dependencies=write, status_code=201)
    @paper_errors
    def create(request: OpenAccount) -> dict:
        return desk.read(desk.create(request, lab.repo.price_plan()))

    @router.get("/{account}")
    @paper_errors
    def get_account(account: int) -> dict:
        return desk.read(account)

    @router.delete("/{account}", dependencies=write)
    @paper_errors
    def delete_account(account: int, request: Revision) -> dict:
        """版本匹配时清除指定模拟账户，不影响研究归档。"""
        desk.store.delete(account, request.version)
        return {"deleted": True}

    @router.put("/{account}/auto-intraday", dependencies=write)
    @paper_errors
    def configure_intraday(account: int, request: IntradayPlan) -> dict:
        """独立订阅或关闭定时扫描后的盘中模拟。"""
        if not lab.lock.acquire(blocking=False):
            raise ValueError("任务正在执行，请稍后重试")
        try:
            lab.intraday_buyer.configure(account, request)
            return desk.read(account)
        finally:
            lab.lock.release()

    @router.put("/{account}/auto-buy", dependencies=write)
    @paper_errors
    def configure_auto_buy(account: int, request: AutoBuy) -> dict:
        """只订阅当前收盘策略的正式归档。"""
        if not lab.lock.acquire(blocking=False):
            raise ValueError("正在更新行情，请稍后重试")
        try:
            lab.auto_buyer.configure(account, request, datetime.now(CN))
            return desk.read(account)
        finally:
            lab.lock.release()

    @router.get("/{account}/quote/{code}")
    @paper_errors
    def quote(account: int, code: str = Path(pattern="^[0-9]{6}$")) -> dict:
        return desk.quote(desk.store.get(account), code)

    @router.get("/{account}/intraday/{code}")
    @paper_errors
    def intraday_quote(account: int, code: str = Path(pattern="^[0-9]{6}$"),
                       side: Literal["buy", "sell"] = "buy") -> dict:
        return paper_intraday.preview(desk, account, code, side)

    @router.post("/{account}/intraday/sell", dependencies=write)
    @paper_errors
    def intraday_sell(account: int, request: IntradayBuy) -> dict:
        """只卖出当前账户中已解锁的持仓。"""
        paper_intraday.execute(desk, account, request, "sell")
        return desk.read(account)

    @router.post("/{account}/sync", dependencies=write)
    @paper_errors
    def sync_settled(account: int, request: Revision) -> dict:
        desk.sync_settled(account, request.version)
        return desk.read(account)

    @router.post("/{account}/intraday", dependencies=write)
    @paper_errors
    def intraday_buy(account: int, request: IntradayBuy) -> dict:
        paper_intraday.buy(desk, account, request)
        return desk.read(account)

    @router.post("/{account}/orders", dependencies=write)
    @paper_errors
    def order(account: int, request: Order) -> dict:
        desk.submit(account, request)
        return desk.read(account)

    @router.post("/{account}/orders/{number}/cancel", dependencies=write)
    @paper_errors
    def cancel(account: int, number: int, request: Revision) -> dict:
        desk.cancel(account, request.version, number)
        return desk.read(account)

    @router.post("/{account}/advance", dependencies=write)
    @paper_errors
    def advance(account: int, request: Revision) -> dict:
        desk.advance(account, request.version)
        return desk.read(account)

    return router
