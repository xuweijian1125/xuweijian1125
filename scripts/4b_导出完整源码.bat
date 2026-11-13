@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   导出完整源码
echo ============================================================
echo.
python code\export_full_source.py
echo.
pause