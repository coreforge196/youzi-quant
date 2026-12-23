@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
if not exist "backend\start.zh-CN.txt" (
  echo YouziQuant - missing backend\start.zh-CN.txt
  if "%~1"=="" pause
  exit /b 1
)
for /f "usebackq tokens=1,* delims==" %%K in ("backend\start.zh-CN.txt") do set "YZ_%%K=%%L"
where uv >nul 2>nul || (
  echo %YZ_need_uv%
  goto fail
)
if /i "%~1"=="dev" goto dev
if /i "%~1"=="build" goto build
if /i "%~1"=="prod" goto prod
echo.
echo   YouziQuant
echo.
echo   1. %YZ_dev%
echo   2. %YZ_build%
echo   3. %YZ_prod%
echo   0. %YZ_quit%
echo.
choice /c 1230 /n /m "%YZ_choose% [1/2/3/0] "
if errorlevel 255 goto fail
if errorlevel 4 exit /b 0
if errorlevel 3 goto prod
if errorlevel 2 goto build
if errorlevel 1 goto dev
exit /b 0

:dev
call :node || goto fail
call :settings || goto fail
set "YOUZI_MODE=development"
set "WEB_CONCURRENCY=1"
start "YouziQuant API" /D "%~dp0backend" uv run uvicorn app.main:app --host 0.0.0.0 --port "%APP_PORT%" --reload --reload-dir src
call npm.cmd --prefix frontend run dev -- --open
if errorlevel 1 goto fail
exit /b 0

:build
call :node || goto fail
call npm.cmd --prefix frontend run build
if errorlevel 1 goto fail
:prod
if not exist "backend\static\index.html" (
  echo %YZ_need_build%
  goto fail
)
call :settings || goto fail
cd /d "%~dp0backend" || goto fail
set "YOUZI_MODE=production"
if /i not "%~2"=="--no-open" start "" /b uv run --frozen python -m youzi_quant.cli --open
uv run uvicorn app.main:app --host 0.0.0.0 --port "%APP_PORT%" --workers "%WEB_CONCURRENCY%"
if errorlevel 1 goto fail
exit /b 0

:settings
set "UV_FROZEN=1"
uv sync --project backend --frozen --python 3.12 || exit /b 1
set "PORT_READY="
for /f "tokens=1,2" %%P in ('uv run --project backend --frozen python -m youzi_quant.cli --settings') do (
  set "APP_PORT=%%P"
  set "WEB_CONCURRENCY=%%Q"
  set "PORT_READY=1"
)
if not defined PORT_READY exit /b 1
echo %YZ_url% http://127.0.0.1:%APP_PORT%/
exit /b 0

:node
where npm.cmd >nul 2>nul || (
  echo %YZ_need_node%
  exit /b 1
)
if not exist "frontend\node_modules\.bin\vite.cmd" (
  call npm.cmd --prefix frontend ci --no-audit --no-fund
  if errorlevel 1 exit /b 1
)
exit /b 0

:fail
echo %YZ_failed%
if "%~1"=="" pause
exit /b 1
