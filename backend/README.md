# YouziQuant 服务端

本目录独立管理 Python 3.12、uv 依赖、源码和测试。先执行 `uv sync --frozen`。

- 开发模式从根目录运行 `启动.bat dev`，API 单进程热重载，Vite 独立提供页面。
- 正式模式先构建 frontend，再从根目录执行 `启动.bat prod` 或 `bash backend/start.sh`。两者通过 `uv run uvicorn app.main:app` 提供 API 和 static 页面。端口和进程数由本目录 .env 的 APP_PORT 和 WEB_CONCURRENCY 设置，默认分别为 8765 和 1。
- 执行 `uv run --frozen pytest -q` 运行后端测试。测试使用临时数据库。

[本地部署](../docs/DEPLOYMENT.md) · [接口](../docs/API.md)
