@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist "最新日报.md" (
    echo [错误] 还没有最新日报，先跑一次一键运行
    pause
    exit /b 1
)

start "" "最新日报.md"