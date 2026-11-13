@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   开始改动 - 生成基线 + 结构摘要
echo ============================================================
echo.
python code\capture_baseline.py
if errorlevel 1 goto :fail
echo.
python code\export_structure.py
if errorlevel 1 goto :fail
echo.
echo ============================================================
echo   完成
echo ============================================================
echo   工作区/ 文件：
echo     01_基线报告.md      - 你看
echo     02_项目结构.md      - 给 AI
echo     03_关键函数.md      - 给 AI
echo     04_改动模板.json    - 给 AI
echo     05_当前版本.txt     - 给 AI
echo ============================================================
echo.
pause
exit /b 0

:fail
echo.
echo [失败] 上一步出错，请查看输出
pause
exit /b 1