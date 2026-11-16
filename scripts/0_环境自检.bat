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

echo ============================================================
echo   Environment Check
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 goto nopython

"%PY%" code\check_env.py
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
