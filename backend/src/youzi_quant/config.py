"""源码部署路径统一以项目目录为基准，不依赖启动时的工作目录。"""
import os
from pathlib import Path

from dotenv import dotenv_values

PACKAGE = Path(__file__).resolve().parent
BACKEND = PACKAGE.parents[1]
ROOT = BACKEND.parent
DATA = Path(os.environ.get("YOUZI_DATA_DIR") or ROOT / "data").resolve()
BASELINE = ROOT / "research" / "baseline"
SAMPLE = DATA / "screener" / "example"
STATIC = BACKEND / "static"


def server_value(name: str, default: str) -> str:
    """启动参数优先读取进程环境，其次读取后端 .env，不把整个文件导入子进程。"""
    if name in os.environ:
        return os.environ[name].strip()
    values = dotenv_values(BACKEND / ".env", encoding="utf-8-sig", interpolate=False)
    return (values.get(name) or default).strip()


def server_options() -> tuple[int, int]:
    """启动脚本只接收校验过的十进制整数。"""
    port = server_value("APP_PORT", "8765")
    workers = server_value("WEB_CONCURRENCY", "1")
    if not port.isascii() or not port.isdecimal() or len(port) > 5 or not 1 <= int(port) <= 65535:
        raise ValueError("APP_PORT 必须是 1 至 65535 的整数")
    if not workers.isascii() or not workers.isdecimal() or int(workers) < 1:
        raise ValueError("WEB_CONCURRENCY 必须是正整数")
    return int(port), int(workers)
