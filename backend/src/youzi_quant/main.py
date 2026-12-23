"""本机工作台 API 与前端静态资源。"""
import asyncio
from contextlib import asynccontextmanager
import datetime as dt
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from filelock import FileLock, Timeout
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from youzi_quant.api.routes import create_router
from youzi_quant.config import DATA, SAMPLE, STATIC, server_value
from youzi_quant.repositories.archive import Archive, INPUTS
from youzi_quant.repositories.repository import Repository
from youzi_quant.services.lab import Lab


def create_dev_app() -> FastAPI:
    """开发服务只开放接口，避免旧构建产物遮住新版页面。"""
    return create_app(serve_ui=False)


def create_app(directory: Path = DATA, *, serve_ui: bool = True) -> FastAPI:
    """同一数据目录只允许一个进程执行内置调度，其他进程继续处理请求。"""
    async def schedule() -> None:
        leader = FileLock(directory / "scheduler.lock")
        try:
            while True:
                if not leader.is_locked:
                    try:
                        leader.acquire(timeout=0)
                    except Timeout:
                        await asyncio.sleep(30)
                        continue
                try:
                    await asyncio.to_thread(lab.check_stages, dt.datetime.now(dt.timezone.utc))
                    await asyncio.to_thread(lab.check_discovery, dt.datetime.now(dt.timezone.utc))
                    await asyncio.to_thread(lab.check_daily, dt.datetime.now(dt.timezone.utc))
                    await asyncio.to_thread(lab.events.check)
                    await asyncio.to_thread(lab.check_training, dt.datetime.now(dt.timezone.utc))
                except Exception:
                    logging.exception("自动更新检查失败")
                await asyncio.sleep(30)
        finally:
            leader.release()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        task = asyncio.create_task(schedule())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(title="YouziQuant", version="1.2.0", lifespan=lifespan)
    remote_hosts = [h.strip() for h in server_value("APP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    local_hosts = ["localhost", "127.0.0.1", "testserver"]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=local_hosts + remote_hosts)

    @app.middleware("http")
    async def local_access(request: Request, call_next):
        """默认只接受本机连接。额外主机名必须由部署方显式配置。"""
        if not remote_hosts and request.client and request.client.host not in (*local_hosts, "::1", "testclient"):
            return PlainTextResponse("仅允许本机访问", status_code=403)
        response = await call_next(request)
        if request.url.path in ("/", "/index.html"):
            response.headers["Cache-Control"] = "no-store"
        return response

    repo = Repository(directory)
    lab = Lab(repo)
    app.state.lab = lab
    required = ("calendar.csv", "signals.csv.gz", "tape.csv.gz")
    archive = Archive(directory) if (directory / "research.duckdb").exists() or all(
        (INPUTS / name).exists() for name in required) else None
    app.include_router(create_router(lab, archive, SAMPLE))
    app.state.serve_ui = serve_ui
    if serve_ui and STATIC.is_dir():
        app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app
