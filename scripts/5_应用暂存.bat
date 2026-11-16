@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem -- 选一个装了 pandas 的 Python（PATH 里的可能是精简运行时）--
set "PY="
for /f "usebackq delims=" %%i in (`python code\pick_python.py 2^>nul`) do set "PY=%%i"
if not defined PY (
    echo [ERROR] 找不到装有 pandas 的 Python。
    echo         请执行: python -m pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)
echo ============================================================
echo   应用暂存 - 生成新版本副本
echo ============================================================
echo.
"%PY%" code\apply_staging.py %*
echo.
pause
