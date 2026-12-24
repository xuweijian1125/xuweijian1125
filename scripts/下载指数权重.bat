@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

rem 下载中证指数成分股权重（沪深300/上证50/中证500/科创50）
rem 用途：指数调样会让跟踪ETF发生机械申赎，污染份额信号；有了名单可事前标记事件窗口。
rem 注意：创业板指(399006)由深证信息发布，不在中证体系，本脚本抓不到，需手动放入
rem       D:\...\data\index_weights\manual\399006.xls

if /i "%~1"=="/silent" goto silentrun

where python >nul 2>nul
if errorlevel 1 goto nopython
set "PY="
for /f "usebackq delims=" %%i in (`python code\pick_python.py 2^>nul`) do set "PY=%%i"
if not defined PY set "PY=python"

"!PY!" code\fetch_index_weights.py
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

:silentrun
set "LOGDIR=%~dp0logs"
set "LOGFILE=%LOGDIR%\fetch_index_weights.log"
if not exist "%LOGDIR%" mkdir "%LOGDIR%"
echo ===== %DATE% %TIME% ===== >> "%LOGFILE%"
where python >nul 2>nul
if errorlevel 1 goto silent_nopy
set "PY="
for /f "usebackq delims=" %%i in (`python code\pick_python.py 2^>nul`) do set "PY=%%i"
if not defined PY set "PY=python"
"!PY!" code\fetch_index_weights.py >> "%LOGFILE%" 2>&1
goto :eof

:silent_nopy
echo [ERROR] Python not found >> "%LOGFILE%"
goto :eof