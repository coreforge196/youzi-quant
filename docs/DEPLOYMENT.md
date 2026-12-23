# Windows 本地部署

在可写目录中安装 uv。前端构建还需 Node.js 和 npm。Python 版本由 backend/.python-version 固定为 3.12。首次获取依赖需要联网。

1. 在根目录双击 启动.bat 选择 2，或运行 `启动.bat build`。Vite 编译页面到 backend/static，成功后仅启动 FastAPI。构建失败不会启动旧页面。
2. 后续双击选择 3，或运行 `启动.bat prod`。已有产物时无需 Node.js。页面和 API 默认由 http://127.0.0.1:8765/ 提供。批处理可附加 --no-open。
3. 修改前端后需要重新选择 2。更新前端依赖后先在 frontend 执行 npm ci。开发模式选择 1，详见 [开发环境](DEVELOPMENT.md)。

## 后端启动参数

Windows 批处理和 Git Bash 的 `bash backend/start.sh` 均读取 backend/.env。APP_PORT 默认 8765，WEB_CONCURRENCY 默认 1，同名进程环境变量优先。开发模式固定使用单进程热重载。修改配置后重启服务。

也可以在新的 Bash 终端手动指定变量。Shell 在启动 Uvicorn 前就会展开这些变量。

```bash
cd backend
export APP_PORT=8765 WEB_CONCURRENCY=1
uv run uvicorn app.main:app --host 0.0.0.0 --port "$APP_PORT" --workers "$WEB_CONCURRENCY" &
wait "$!"
```

服务监听所有 IPv4 网卡，应用默认仅允许本机访问。仅在可信网络内需要局域网访问时，在 backend/.env 将 APP_ALLOWED_HOSTS 设为访问用的服务器 IP 或域名，多个用逗号分隔，不带协议和端口。此配置会放开本机来源限制，主机名校验不能代替用户认证，请通过防火墙限制来源，不要暴露到公网。

## 自动任务与升级

在“计划任务 → 设置时间与重试”开启自动选股并保存。系统只在本地后端运行时执行计划，关闭浏览器后仍可继续。关闭服务窗口或关机后停止执行。下次启动将按设置补查最近一期。

升级前停止服务。备份 data 和 research/baseline。旧根目录虚拟环境不能直接搬迁，需在 backend 使用 uv sync --frozen 重建。再按 [迁移说明](../README.md) 核对本地记录、报告和计划。
