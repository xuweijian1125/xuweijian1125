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
echo   静态预检
echo ============================================================
echo.
"%PY%" code\preflight_check.py
set EXITCODE=%ERRORLEVEL%
echo.
if %EXITCODE% equ 2 (
    echo [结果] 失败 - 有错误，不允许替换
) else if %EXITCODE% equ 1 (
    echo [结果] 通过·有警告 - 可替换，但请确认警告
) else (
    echo [结果] 通过
)
echo.
pause
exit /b %EXITCODE%
