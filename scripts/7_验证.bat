@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   动态验证 - 跑 06 对比锚点
echo ============================================================
echo.
python code\postflight_check.py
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