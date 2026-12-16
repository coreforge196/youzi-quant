@echo off
setlocal
cd /d "%~dp0experiments_v3\screener" || exit /b 1
where py >nul 2>&1
if errorlevel 1 (
 python -X utf8 test_screen.py
) else (
 py -3 -X utf8 test_screen.py
)
if errorlevel 1 echo Check Python 3.11+ and screen.log for details.
pause
