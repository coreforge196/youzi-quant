"""兼容原命令行入口，并为 Bash 和 Windows 启动器提供统一的端口设置。"""
import argparse
import json
import os
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from youzi_quant.config import BACKEND, STATIC, server_options


def open_when_ready(port: int) -> None:
    """页面和接口都就绪后才打开本机浏览器。"""
    url = f"http://127.0.0.1:{port}/"
    for _ in range(60):
        try:
            with urllib.request.urlopen(url + "api/v1/status", timeout=2) as response:
                status = json.load(response)
            with urllib.request.urlopen(url, timeout=2) as response:
                if "jobs" in status and b"YouziQuant" in response.read(4096):
                    webbrowser.open(url)
                    return
        except (OSError, ValueError):
            pass
        time.sleep(0.3)


def serve(dev: bool, no_open: bool) -> None:
    """旧入口与新脚本共用同一个 ASGI 应用。"""
    port, workers = server_options()
    if not dev and not (STATIC / "index.html").is_file():
        raise SystemExit("未找到正式页面，请先在启动菜单选择“构建并启动正式版”。")
    if not dev and not no_open:
        threading.Thread(target=open_when_ready, args=(port,), daemon=True).start()
    os.environ["YOUZI_MODE"] = "development" if dev else "production"
    uvicorn.run("app.main:app", host="0.0.0.0", port=port, workers=1 if dev else workers,
                reload=dev, reload_dirs=[str(BACKEND / "src")] if dev else None)


def main() -> None:
    parser = argparse.ArgumentParser(description="YouziQuant 个人量化研究工作台")
    parser.add_argument("--no-open", action="store_true", help="不自动打开正式页面")
    parser.add_argument("--dev", action="store_true", help="开发接口热重载")
    parser.add_argument("--settings", action="store_true", help="只输出端口和进程数")
    parser.add_argument("--open", action="store_true", help="等待正式服务就绪并打开浏览器")
    options = parser.parse_args()
    try:
        if options.settings:
            print(*server_options())
        elif options.open:
            open_when_ready(server_options()[0])
        else:
            serve(options.dev, options.no_open)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
