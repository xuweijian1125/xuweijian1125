@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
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

where python >nul 2>nul
if errorlevel 1 goto nopython

"%PY%" code\git_menu.py
echo.
pause
exit /b 0

:nopython
echo [ERROR] Python not found. Please install Python 3.14+ and add it to PATH.
pause
exit /b 1
