"""switch_version.py — 切换 current.txt 到指定版本

用法：
  python code/switch_version.py --to v0.1.0
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from atomic_write import atomic_write_text

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
RELEASES_DIR = PROJECT_ROOT / "releases"
CURRENT_FILE = RELEASES_DIR / "current.txt"


def _read_current() -> str:
    if not CURRENT_FILE.exists():
        return ""
    return CURRENT_FILE.read_text(encoding="utf-8").strip()


def _list_versions() -> list[str]:
    if not RELEASES_DIR.exists():
        return []
    return sorted(d.name for d in RELEASES_DIR.iterdir() if d.is_dir() and d.name.startswith("v"))


def main() -> int:
    parser = argparse.ArgumentParser(description="切换版本")
    parser.add_argument("--to", required=True, help="目标版本，如 v0.1.0")
    args = parser.parse_args()

    target = args.to.strip()
    if not target.startswith("v"):
        target = f"v{target}"

    target_dir = RELEASES_DIR / target
    if not target_dir.exists():
        print(f"[错误] 目标版本不存在: {target_dir}")
        versions = _list_versions()
        if versions:
            print("  可用版本：")
            for v in versions:
                print(f"    - {v}")
        return 1

    old = _read_current()
    atomic_write_text(CURRENT_FILE, f"{target}\n")
    print(f"[OK] current.txt: {old or '（空）'} → {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())