"""本机工作台 API 与前端静态资源。"""
import asyncio
from contextlib import asynccontextmanager
import datetime as dt
import json
import logging
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Path as Parameter, Query
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.archive import Archive, INPUTS, chart as archive_chart, coverage
from backend.repository import Repository
from backend.service import Lab, ROOT, now


def create_app(directory: Path = ROOT / "data") -> FastAPI:
    """启动单进程服务。测试使用临时库。"""
    async def schedule() -> None:
        while True:
            try:
                await asyncio.to_thread(lab.check_daily, dt.datetime.now(dt.timezone.utc))
            except Exception:
                logging.exception("自动更新检查失败")
            await asyncio.sleep(30)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        task = asyncio.create_task(schedule())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(title="YouziQuant", version="1.1", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
    repo = Repository(directory)
    lab = Lab(repo)
    app.state.lab = lab
    required = ("calendar.csv", "signals.csv.gz", "tape.csv.gz")
    archive = Archive(directory) if (directory / "research.duckdb").exists() or all(
        (INPUTS / name).exists() for name in required) else None
    sample = ROOT.parent / "screener" / "example"

    @app.get("/api/v1/status")
    def status() -> dict:
        """读取最近采集批次和操作日志。"""
        return repo.status()

    @app.get("/api/v1/records")
    def records() -> list[dict]:
        """按日期和生成顺序倒序展示，样例仅在无归档时预览。"""
        history = repo.records()
        if history or not (sample / "summary.json").is_file():
            return history
        return [dict(id="example", stamp="", **json.loads((sample / "summary.json").read_text("utf8")))]

    @app.get("/api/v1/archive")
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

    @app.get("/api/v1/coverage")
    def market_coverage() -> dict:
        """完整行情独立于研究输入和日常收盘选股。"""
        market = directory / "ashare_pit.duckdb"
        if market.exists():
            return coverage(market)
        size = sum(p.stat().st_size for p in (directory / "parts").glob("*.bin"))
        return {"full": False, "downloaded": size}

    @app.get("/api/v1/archive/{code}/{day}")
    def past_chart(day: dt.date, code: str = Parameter(pattern="^[0-9]{6}$")) -> list:
        """查看指定历史日期之前的行情。"""
        rows = archive_chart(directory / "ashare_pit.duckdb", code, day)
        if not rows:
            raise HTTPException(404, "暂无完整日线")
        return rows

    @app.get("/api/v1/chart/{batch}/{code}")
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

    @app.post("/api/v1/jobs/{kind}", status_code=202)
    def submit(kind: Literal["collect", "select"], tasks: BackgroundTasks,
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

    static = ROOT / "backend" / "static"
    if static.is_dir():
        app.mount("/", StaticFiles(directory=static, html=True))
    return app
