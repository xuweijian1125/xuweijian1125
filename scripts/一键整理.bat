@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

where python >nul 2>nul
if errorlevel 1 goto nopython

set "PY="
for /f "usebackq delims=" %%i in (`python code\pick_python.py 2^>nul`) do set "PY=%%i"
if not defined PY set "PY=python"

echo ============================================================
echo   Storage Cleanup (preview first, reversible)
echo ============================================================
echo.
echo   P = Preview only (no changes)
echo   S = Delete regenerable junk (__pycache__/.pytest_cache/verify_tmp/*.pyc/*.part)
echo   A = Archive duplicated reports inside releases/ to backups/ (movable back)
echo   N = Cancel
echo.
echo   Protected: data/, reports/, logs/, backups/, .git, config/, source .py
echo.
set /p GO=Choose (P/S/A/N):

if /i "!GO!"=="P" goto preview
if /i "!GO!"=="S" goto safe
if /i "!GO!"=="A" goto archive
echo [Cancel] nothing done.
pause
exit /b 0

:preview
"!PY!" code\cleanup_storage.py --preview
echo.
pause
exit /b 0

:safe
echo.
echo   [S] will DELETE regenerable junk only. Data/reports/logs untouched.
set /p CF=Type yes to confirm:
if /i not "!CF!"=="yes" goto cancel
"!PY!" code\cleanup_storage.py --apply-safe
echo.
pause
exit /b 0

:archive
echo.
echo   [A] will MOVE duplicated release reports to backups/ (reversible).
set /p CF=Type yes to confirm:
if /i not "!CF!"=="yes" goto cancel
"!PY!" code\cleanup_storage.py --archive-reports
echo.
pause
exit /b 0

:cancel
echo [Cancel] nothing done.
pause
exit /b 0

:nopython
echo [ERROR] Python not found. Install Python 3.14+ and add it to PATH.
pause
exit /b 1
