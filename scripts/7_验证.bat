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
echo   动态验证 - 跑 06 对比锚点
echo ============================================================
echo.
"%PY%" code\postflight_check.py
set EXITCODE=%ERRORLEVEL%
echo.
if %EXITCODE% neq 0 (
    echo [结果] 失败 - 锚点丢失，建议不替换
) else (
    echo [结果] 通过
)
echo.
pause
exit /b %EXITCODE%
