@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "LOGDIR=%~dp0logs"
set "LOGFILE=%LOGDIR%\fetch_margin.log"

set "SILENT=0"
if /i "%~1"=="/silent" set "SILENT=1"

where python >nul 2>nul
if errorlevel 1 goto nopython

REM pick a python that has pandas (same as backfill entry)
set "PY="
for /f "usebackq delims=" %%i in (`python code\pick_python.py 2^>nul`) do set "PY=%%i"
if not defined PY set "PY=python"

if not exist "%LOGDIR%" mkdir "%LOGDIR%"

if !SILENT!==1 goto silentrun

REM manual double-click: show output in window
"!PY!" code\fetch_margin.py
set "EC=!ERRORLEVEL!"
echo.
echo ------------------------------------------------------------
echo   Done. exit code = !EC!
echo ------------------------------------------------------------
pause
exit /b !EC!

:silentrun
REM scheduled task: silent, all output goes to log file
echo ===== %DATE% %TIME% ===== >> "%LOGFILE%"
"!PY!" code\fetch_margin.py >> "%LOGFILE%" 2>&1
set "EC=!ERRORLEVEL!"
echo [DONE] exit=!EC! >> "%LOGFILE%"
exit /b !EC!

:nopython
if !SILENT!==1 exit /b 1
echo [ERROR] Python not found. Install Python 3.14+ and add it to PATH.
pause
exit /b 1
