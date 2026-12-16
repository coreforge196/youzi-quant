"""Windows 单机启动，首次安装依赖，后续离线可用。"""
import json
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8765/"


def ready() -> bool:
    """避免重复启动覆盖正在执行的任务。"""
    try:
        with urllib.request.urlopen(URL + "api/v1/status", timeout=2) as response:
            data = json.load(response)
            return "latest" in data and "jobs" in data
    except (OSError, ValueError):
        return False


def prepare() -> None:
    """安装缺少的依赖，源码比静态入口新时重建。"""
    requirements = ROOT / "requirements.txt"
    try:
        lines = requirements.read_text("utf8").splitlines()
        installed = all(version(key) == pin for key, pin in (s.split("==") for s in lines if s))
    except PackageNotFoundError:
        installed = False
    if not installed:
        installer = ["uv", "pip", "install", "--python", sys.executable] if shutil.which("uv") else [
            sys.executable, "-m", "pip", "install"]
        subprocess.run([*installer, "-r", str(requirements)], check=True)
    source = ROOT / "frontend"
    index = ROOT / "backend/static/index.html"
    inputs = [source / name for name in ("index.html","package-lock.json","package.json","vite.config.ts")]
    inputs.extend(p for p in source.joinpath("src").rglob("*") if p.is_file() and not p.name.endswith(".test.ts"))
    if not index.exists() or any(f.stat().st_mtime > index.stat().st_mtime for f in inputs):
        lock = source / "package-lock.json"
        modules = source / "node_modules/.package-lock.json"
        if not modules.exists() or modules.stat().st_mtime < lock.stat().st_mtime:
            subprocess.run(["npm.cmd", "ci", "--no-audit", "--no-fund"], cwd=source, check=True)
        subprocess.run(["npm.cmd", "run", "build"], cwd=source, check=True)


def open_when_ready() -> None:
    for _ in range(60):
        if ready():
            webbrowser.open(URL)
            return
        time.sleep(0.3)


if __name__ == "__main__":
    auto_open = "--no-open" not in sys.argv
    print("YouziQuant", URL, flush=True)
    if ready():
        if auto_open:
            webbrowser.open(URL)
        sys.exit(0)
    prepare()
    import uvicorn
    if auto_open:
        threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("backend.main:create_app", factory=True, host="127.0.0.1", port=8765)
