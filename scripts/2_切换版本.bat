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

if not "%~1"=="" (
    "%PY%" code\switch_version.py %*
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
"%PY%" code\switch_version.py --to %VERSION%
echo.
pause
