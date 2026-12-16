@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0experiments_v3\web" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
  where uv >nul 2>nul
  if not errorlevel 1 (
    uv venv --python 3.12 --seed || goto fail
  ) else (
    where py >nul 2>nul
    if errorlevel 1 (
      python -m venv .venv || goto fail
    ) else (
      py -3 -m venv .venv || goto fail
    )
  )
)
".venv\Scripts\python.exe" -X utf8 launch.py %*
if errorlevel 1 goto fail
exit /b 0
:fail
echo 启动失败，请检查上方错误及 README.md。
pause
exit /b 1
