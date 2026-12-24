@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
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

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found
    pause
    exit /b 1
)

rem -- Data freshness (margin + risk-free rate) is handled by the
rem -- "download margin" scheduled task (09:30) / 下载两融.bat, which now
rem -- fetches AND cross-validates the rate in the same run.
rem -- 一键运行 only consumes the cached data; it no longer fetches here.
echo [NOTE] margin + rate are fetched by 下载两融.bat / scheduled task.
echo.

rem -- Full pipeline: 00..07 + 06b (B2B MD / PDF / PNG / article) --
"%PY%" code\run_active.py --open-dir %*
set EXITCODE=%ERRORLEVEL%
echo.
if %EXITCODE% neq 0 (
    echo [FAILED] exit code %EXITCODE%
) else (
    echo [DONE] 5 outputs: latest full report + B2B MD/PDF/PNG + article
)
pause
exit /b %EXITCODE%
