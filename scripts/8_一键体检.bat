@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

set "PY="
for /f "usebackq delims=" %%i in (`python code\pick_python.py 2^>nul`) do set "PY=%%i"
if not defined PY (
    echo [ERROR] 找不到装有 pandas 的 Python。
    echo         请执行: python -m pip install pandas numpy pyarrow
    echo.
    pause
    exit /b 1
)

"!PY!" code\run_checks.py
set EXITCODE=%ERRORLEVEL%
echo.
echo 报告已刷新到 工作区\10_体检报告.md
echo 窗口不会自动关闭，看完再按任意键退出。
pause
exit /b %EXITCODE%
