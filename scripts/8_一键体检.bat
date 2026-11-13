@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

where python >nul 2>nul
if errorlevel 1 goto nopython

python code\run_checks.py
echo.
pause
exit /b %ERRORLEVEL%

:nopython
echo [ERROR] Python not found. Please install Python 3.14+ and add it to PATH.
pause
exit /b 1
