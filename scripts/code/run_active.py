"""run_active.py — 根据 current.txt 跑对应版本的 run_all.py

原理：
1. 读 scripts/releases/current.txt
2. 设置环境变量 OPTION_PROJECT_ROOT=scripts/
3. 调用 scripts/releases/{version}/code/run_all.py
4. 透传所有命令行参数

兜底：
- current.txt 不存在或 releases/ 缺失 → 走旧路径 scripts/code/run_all.py
- 目标版本的 run_all.py 不存在 → 报错退出，不静默 fallback

不做什么：
- 不改任何文件
- 不做版本切换
- 不做回滚
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent      # scripts/code
PROJECT_ROOT = SCRIPT_DIR.parent                   # scripts
RELEASES_DIR = PROJECT_ROOT / "releases"
CURRENT_FILE = RELEASES_DIR / "current.txt"


def _read_current() -> str:
    if not CURRENT_FILE.exists():
        return ""
    try:
        return CURRENT_FILE.read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def _run_legacy(args: list[str]) -> int:
    """兜底：current.txt 不存在时走旧路径。"""
    run_all = SCRIPT_DIR / "run_all.py"
    if not run_all.exists():
        print(f"[错误] {run_all} 不存在")
        return 1
    print(f"[隔离层] 未启用（current.txt 不存在），走旧路径: code/run_all.py")
    cmd = [sys.executable, str(run_all)] + args
    proc = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
    return proc.returncode


def _run_release(version: str, args: list[str]) -> int:
    version_dir = RELEASES_DIR / version
    run_all = version_dir / "code" / "run_all.py"
    if not run_all.exists():
        print(f"[错误] 目标版本 {version} 的 run_all.py 不存在: {run_all}")
        print(f"  可用版本：")
        if RELEASES_DIR.exists():
            for d in sorted(RELEASES_DIR.iterdir()):
                if d.is_dir() and d.name.startswith("v"):
                    print(f"    - {d.name}")
        return 1

    env = os.environ.copy()
    env["OPTION_PROJECT_ROOT"] = str(PROJECT_ROOT)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    print(f"[隔离层] 版本: {version}")
    print(f"[隔离层] 代码: releases/{version}/code/")
    print(f"[隔离层] 数据: data/（共享，不随版本切换）")
    print()

    cmd = [sys.executable, str(run_all)] + args
    proc = subprocess.run(cmd, cwd=str(PROJECT_ROOT), env=env)
    return proc.returncode


def main() -> int:
    current = _read_current()
    if not current:
        return _run_legacy(sys.argv[1:])
    return _run_release(current, sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())