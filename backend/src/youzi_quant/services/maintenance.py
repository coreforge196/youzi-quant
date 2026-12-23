"""固定维护操作。网页不接受脚本、文件路径、命令或下载地址。"""
from collections.abc import Callable
import logging
from pathlib import Path
import subprocess
import sys

from youzi_quant.config import BASELINE, BACKEND, SAMPLE
from youzi_quant.services.download_history import download


def run_maintenance(kind: str, directory: Path, report: Callable[[str], None]) -> str:
    """网络下载与离线复核互相独立，所有复核都在独立进程执行。"""
    if kind == "history":
        installed = (directory / "ashare_pit.duckdb").is_file()
        report("正在核验本地历史库，不下载" if installed else "正在下载历史库，保留已完成分片")
        download(directory)
        return "历史日线库 SHA-256 核验通过"
    if kind == "baseline":
        script = BASELINE / "verify_baseline.py"
        if not all((BASELINE / part).is_dir() for part in ("inputs", "library", "results")):
            raise ValueError("本机缺少冻结基线文件，请检查 research/baseline")
        report("在临时目录重放第二轮研究基线")
        message = "原研究基线 9 张参考表一致"
    elif kind == "verify":
        script = BACKEND / "tests" / "test_screen.py"
        if not (SAMPLE / "snapshot.json").is_file():
            raise ValueError("本机未安装 R 规则样例，请检查 data/screener/example")
        report("离线复核 R 规则与历史快照")
        message = "R 规则离线验证通过"
    else:
        raise ValueError("不支持该任务")
    try:
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(script)], cwd=BACKEND,
            capture_output=True, encoding="utf8", errors="replace", timeout=600,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("验证超过 10 分钟，任务已停止") from exc
    if result.returncode or "skipped=" in result.stderr:
        logging.error("复核失败 %s %s", kind, result.stderr[-1500:])
        raise ValueError("验证未通过，请检查本地文件和服务日志")
    return message
