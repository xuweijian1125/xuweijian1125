@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [初始化] 创建 releases 目录结构
echo.
python code\init_releases.py %*
echo.
pause