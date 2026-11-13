@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   应用暂存 - 生成新版本副本
echo ============================================================
echo.
python code\apply_staging.py %*
echo.
pause