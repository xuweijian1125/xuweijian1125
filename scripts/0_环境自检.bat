@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

echo ============================================================
echo   Environment Check
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 goto nopython

python code\check_env.py
set EXITCODE=%ERRORLEVEL%
echo.
if %EXITCODE% neq 0 goto missing
echo [OK] Environment ready. You can run YiJianYunXing.bat now.
goto done

:missing
echo [MISSING] Some packages are missing.
echo   Run this once in a terminal:
echo       python -m pip install -r requirements.txt
goto done

:nopython
echo [ERROR] Python not found. Install Python 3.14+ and add it to PATH.
set EXITCODE=1

:done
echo.
pause
exit /b %EXITCODE%
