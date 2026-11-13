@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found
    pause
    exit /b 1
)

python code\run_active.py --open-dir %*
set EXITCODE=%ERRORLEVEL%
echo.
if %EXITCODE% neq 0 (
    echo [FAILED] exit code %EXITCODE%
) else (
    echo [DONE]
)
pause
exit /b %EXITCODE%