"""pick_python.py — 挑一个装了 pandas 的 Python，把路径打印到 stdout。

为什么需要它：
本机 PATH 里的 python 可能指向不含 pandas 的精简运行时，
双击 bat 时直接 `python xxx.py` 会 ModuleNotFoundError 后闪退。
本脚本按候选顺序探测，选出第一个能 import pandas 的解释器。

只读探测，不安装任何东西、不改环境变量。
输出：仅一行绝对路径（供 bat 用 for /f 接收）；找不到则输出空并非零退出。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _candidates() -> list[Path]:
    out: list[Path] = []
    # 1) 显式指定优先
    env = os.environ.get("OPTION_PYTHON", "").strip()
    if env:
        out.append(Path(env))
    # 2) 当前解释器
    out.append(Path(sys.executable))
    # 3) 常见用户级安装位置（本机实测系统 Python 在此）
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    if local:
        for pat in ("Python/pythoncore-*/python.exe",
                    "Programs/Python/Python*/python.exe"):
            out.extend(sorted(local.glob(pat), reverse=True))
    # 4) PATH 里的 python / py
    import shutil
    for name in ("python.exe", "python3.exe"):
        w = shutil.which(name)
        if w:
            out.append(Path(w))
    # 去重保序
    seen = set()
    uniq = []
    for p in out:
        try:
            k = str(p.resolve()).lower()
        except Exception:
            k = str(p).lower()
        if k in seen or not p.exists():
            continue
        seen.add(k)
        uniq.append(p)
    return uniq


def _has_pandas(py: Path) -> bool:
    try:
        r = subprocess.run(
            [str(py), "-c", "import pandas, numpy, pyarrow"],
            capture_output=True, timeout=60,
        )
        return r.returncode == 0
    except Exception:
        return False


def main() -> int:
    for py in _candidates():
        if _has_pandas(py):
            sys.stdout.write(str(py))
            return 0
    sys.stdout.write("")
    return 1


if __name__ == "__main__":
    sys.exit(main())