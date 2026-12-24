"""pick_date.py — 输出 data/raw 中最新的数据日期（YYYYMMDD）。

供 bat 入口取默认日期。与 run_all.extract_date 同逻辑：
取 raw 文件名里所有 20YYYYMMDD 的最大值。无数据时输出空。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"


def latest_date() -> str:
    if not RAW_DIR.exists():
        return ""
    dates = set()
    for f in RAW_DIR.iterdir():
        for m in re.finditer(r"(20\d{6})", f.stem):
            dates.add(m.group(1))
    return max(dates) if dates else ""


if __name__ == "__main__":
    sys.stdout.write(latest_date())