@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   静态预检
echo ============================================================
echo.
python code\preflight_check.py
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