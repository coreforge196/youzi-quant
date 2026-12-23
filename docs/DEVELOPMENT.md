# 开发环境

双击根目录的 启动.bat 选择 1。也可以开两个终端，从项目根目录分别执行以下命令。

## 服务端

```powershell
cd backend
uv sync --frozen --python 3.12
$env:YOUZI_MODE = "development"
$env:APP_PORT = "8765"
uv run uvicorn app.main:app --host 0.0.0.0 --port "$env:APP_PORT" --reload --reload-dir src
```

开发服务只提供 API 与接口文档，默认访问地址为 http://127.0.0.1:8765/ 。Python 依赖、锁文件、解释器版本、测试和虚拟环境均在 backend。开发依赖用 uv add --dev 添加。在该目录执行 uv run --frozen pytest -q 验证服务端。

## 网页端

```powershell
cd frontend
npm ci
npm run dev
```

访问 http://127.0.0.1:5173/ 。手动修改端口时，在前端终端启动 Vite 前也要将 `$env:APP_PORT` 设为相同值。批处理会自动传递端口。Vite 将 /api 代理到开发服务，开发页面不依赖静态产物。组件测试用 npm test，类型检查和正式构建用 npm run build。Vue、TypeScript 配置及依赖全部留在 frontend。

两种运行模式共用本机 data 与同一个后端端口。切换前停止前端和后端进程，避免重复调度。自动测试使用临时数据库。
