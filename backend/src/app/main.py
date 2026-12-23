"""使用 uv run uvicorn app.main:app 启动，开发模式只提供接口。"""
import os

from youzi_quant.config import DATA, ROOT
from youzi_quant.main import create_app

legacy = ROOT / "experiments_v3" / "web" / "data" / "lab.sqlite"
if legacy.exists() and not (DATA / "lab.sqlite").exists():
    raise RuntimeError("发现旧版数据库，请按 README.md 迁移后再启动，避免生成空库。")

app = create_app(serve_ui=os.getenv("YOUZI_MODE") != "development")
