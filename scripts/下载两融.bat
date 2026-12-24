@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

rem Silent mode (scheduled task, unattended) goes to :silentrun and must NOT pause.
if /i "%~1"=="/silent" goto silentrun

rem ===== manual double-click =====
where python >nul 2>nul
if errorlevel 1 goto nopython
set "PY="
for /f "usebackq delims=" %%i in (`python code\pick_python.py 2^>nul`) do set "PY=%%i"
if not defined PY set "PY=python"
"!PY!" code\fetch_margin.py
echo.
echo [RATE] fetch + cross-validate risk-free rate ...
"!PY!" code\fetch_rates.py
echo.
echo ------------------------------------------------------------
echo   Done.
echo ------------------------------------------------------------
pause
exit /b 0

:nopython
echo [ERROR] Python not found. Install Python 3.14+ and add it to PATH.
pause
exit /b 1

rem ===== silent branch: scheduled task, output to log, never pause =====
:silentrun
set "LOGDIR=%~dp0logs"
set "LOGFILE=%LOGDIR%\fetch_margin.log"
if not exist "%LOGDIR%" mkdir "%LOGDIR%"
echo ===== %DATE% %TIME% ===== >> "%LOGFILE%"
where python >nul 2>nul
if errorlevel 1 goto silent_nopy
set "PY="
for /f "usebackq delims=" %%i in (`python code\pick_python.py 2^>nul`) do set "PY=%%i"
if not defined PY set "PY=python"
"!PY!" code\fetch_margin.py >> "%LOGFILE%" 2>&1
echo [RATE] fetch + cross-validate risk-free rate >> "%LOGFILE%"
"!PY!" code\fetch_rates.py >> "%LOGFILE%" 2>&1
goto :eof

:silent_nopy
echo [ERROR] python not found >> "%LOGFILE%"
goto :eof
