@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not "%~1"=="" (
    python code\switch_version.py %*
    pause
    exit /b 0
)

echo ============================================================
echo   切换版本
echo ============================================================
echo.
echo 当前版本:
type releases\current.txt
echo.
echo 可用版本:
if exist "releases" (
    for /d %%d in (releases\v*) do echo   %%~nxd
)
echo.
set /p VERSION=请输入目标版本号（如 v0.2.7）: 
if "%VERSION%"=="" (
    echo [取消] 未输入版本号
    pause
    exit /b 1
)
python code\switch_version.py --to %VERSION%
echo.
pause