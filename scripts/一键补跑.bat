@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

echo ============================================================
echo   一键全量补跑
echo ============================================================
echo.

rem -- 选一个装了 pandas 的 Python（PATH 里的可能是精简运行时）--
set "PY="
for /f "usebackq delims=" %%i in (`python code\pick_python.py 2^>nul`) do set "PY=%%i"
if not defined PY (
    echo [ERROR] 找不到装有 pandas 的 Python。
    echo         请在命令行执行: python -m pip install pandas numpy pyarrow
    echo.
    pause
    exit /b 1
)
echo   使用的解释器: !PY!
echo.
echo   规则（写死，不可跳过）:
echo     - 先抓齐两融+利率（raw全部交易日，已存在自动跳过）
echo     - 日期 = raw 现货池全部交易日，从最早到最新
echo     - 每日跑全部 10 个脚本 00/02/03/04/05/05b/06_report/06b/06r/07
echo     - 不管跑过没有，一律重算覆盖
echo     - 任一步失败立即停止
echo     - 累积表先归档再清空，由本次全量重建
echo.
echo   会覆盖 data\ 与 reports\ 下的产物；raw 原始数据不动。
echo   累积表改前自动备份到 backups\backfill_时间戳\
echo.
echo   先看计划不写数据: 选 D
echo   直接开始全量补跑: 选 Y
echo   放弃:             选 N
echo.
set "GO="
set /p GO=请选择 (D/Y/N):

if /i "!GO!"=="D" (
    echo.
    echo [计划模式] 不写任何数据
    "!PY!" code\run_backfill.py --dry-run
    echo.
    pause
    exit /b 0
)
if /i not "!GO!"=="Y" (
    echo [取消] 未执行任何操作
    echo.
    pause
    exit /b 0
)

echo.
"!PY!" code\run_backfill.py
set EXITCODE=%ERRORLEVEL%
echo.
if %EXITCODE% neq 0 (
    echo [FAILED] exit code %EXITCODE%
    echo          详情见 logs\backfill_*.log
) else (
    echo [DONE] 全部完成
)
echo.
echo 窗口不会自动关闭，看完再按任意键退出。
pause
exit /b %EXITCODE%
