@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

rem -- B2B simplified market-structure report (compliance edition) --
rem -- Usage: double-click to run for latest date, or pass --date YYYYMMDD --
rem -- Silent mode: 生成B2B日报.bat /silent  (no pause, for scheduled tasks) --

set "SILENT="
if /i "%~1"=="/silent" set "SILENT=1"

rem -- pick a Python that has pandas installed --
set "PY="
for /f "usebackq delims=" %%i in (`python code\pick_python.py 2^>nul`) do set "PY=%%i"
if not defined PY (
    echo [ERROR] No Python with pandas found.
    echo         Run: python -m pip install -r requirements.txt
    if defined SILENT goto :eof
    pause
    exit /b 1
)

rem -- default date = latest trading date found in data\raw --
set "DDATE="
for /f "usebackq delims=" %%d in (`"%PY%" code\pick_date.py 2^>nul`) do set "DDATE=%%d"

rem -- allow override: 生成B2B日报.bat --date 20261120 --
:parse_args
if "%~1"=="" goto run
if /i "%~1"=="--date" (
    set "DDATE=%~2"
    shift
    shift
    goto parse_args
)
if /i "%~1"=="/silent" (
    shift
    goto parse_args
)
shift
goto parse_args

:run
if not defined DDATE (
    echo [ERROR] No data date found in data\raw. Run 一键运行 first.
    if defined SILENT goto :eof
    pause
    exit /b 1
)

rem -- Step 1: fetch margin data for this date BEFORE reporting.
rem -- Existing files are skipped, so no duplicate downloads.
rem -- Exchange publishes previous trading day only; today's data is not
rem -- available until next morning (SSE rule art.51). Failure never blocks.
echo [STEP 1] Fetch margin data for %DDATE% ...
"%PY%" code\fetch_margin.py --date %DDATE%
echo.

rem -- Step 2: generate the report (MD / PDF / PNG / article) --
echo [STEP 2] B2B report for date %DDATE% ...
"%PY%" code\06b_b2b_report.py --date %DDATE%
set EXITCODE=%ERRORLEVEL%
echo.
if %EXITCODE% neq 0 (
    echo [FAILED] exit code %EXITCODE%
) else (
    echo [DONE] B2B report generated.
)
if defined SILENT goto :eof
pause
exit /b %EXITCODE%