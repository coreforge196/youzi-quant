"""在 Windows 真实命令解释器中检查菜单，不启动服务器或访问外网。"""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = ROOT / "启动.bat"
MESSAGES = ROOT / "backend" / "start.zh-CN.txt"


def test_launcher_separates_utf8_text_from_batch_commands():
    """防止编辑器改为 LF 后，中文命令被 cmd.exe 跨行截断。"""
    assert LAUNCHER.read_bytes().isascii()
    assert MESSAGES.read_text(encoding="utf-8").startswith("need_uv=")


@pytest.mark.skipif(sys.platform != "win32", reason="需要 Windows 原生命令解释器")
@pytest.mark.parametrize("newline", [b"\r\n", b"\n"], ids=["crlf", "lf"])
@pytest.mark.parametrize(("key", "expected"), [
    ("0", "请选择 [1/2/3/0]"),
    ("1", "UV sync --project backend --frozen --python 3.12"),
    ("2", "NPM --prefix frontend run build"),
    ("3", "请先在启动菜单选择 2 构建正式页面"),
])
def test_windows_menu(tmp_path, newline, key, expected):
    """用仅含测试工具的目录验证按键对应的第一步，遇到实际启动操作前退出。"""
    root = tmp_path / "中文 项目"
    (root / "backend").mkdir(parents=True)
    (root / LAUNCHER.name).write_bytes(LAUNCHER.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", newline))
    shutil.copyfile(MESSAGES, root / "backend" / MESSAGES.name)
    vite = root / "frontend" / "node_modules" / ".bin" / "vite.cmd"
    vite.parent.mkdir(parents=True)
    vite.touch()
    for tool in ("uv", "npm"):
        (root / f"{tool}.cmd").write_text(f"@echo {tool.upper()} %*\n@exit /b 1\n", encoding="ascii")
    system = Path(os.environ["SystemRoot"]) / "System32"
    env = dict(os.environ, PATH=os.pathsep.join((str(root), str(system))))
    result = subprocess.run(
        [str(system / "cmd.exe"), "/d", "/c", "call 启动.bat"],
        cwd=root, env=env, input=(key + "\r\n\r\n").encode("ascii"),
        capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    output = result.stdout.decode("utf-8")
    assert result.stderr == b""
    assert result.returncode == (0 if key == "0" else 1), output
    for label in ("1. 开发模式", "2. 正式模式", "3. 仅启动后端", "0. 退出", "请选择 [1/2/3/0]"):
        assert output.count(label) == 1, output
    assert expected in output
