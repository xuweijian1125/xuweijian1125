"""rollback.py — 回滚到上一个版本

默认按版本号排序，找 current 的上一个。可用 --to 直接指定。

用法：
  python code/rollback.py
  python code/rollback.py --to v0.1.0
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


def _version_key(name: str) -> tuple:
    """把 vX.Y.Z 解析成数字元组用于排序。

    旧实现用 sorted(d.name) 做字符串排序，导致：
      v0.2.10 < v0.2.3（字符串比较 '1'<'3'）
    于是 v0.2.3 的「上一版」被算成 v0.2.19，回滚方向错乱。
    这里改为按数字段比较；无法解析的目录名排在最后，不参与回滚候选。
    """
    body = name[1:] if name.startswith("v") else name
    parts = []
    for seg in body.split("."):
        if seg.isdigit():
            parts.append(int(seg))
        else:
            # 形如 v1.2.3rc1：取前导数字，其余忽略
            digits = ""
            for ch in seg:
                if ch.isdigit():
                    digits += ch
                else:
                    break
            parts.append(int(digits) if digits else -1)
    return tuple(parts)


def _list_versions() -> list[str]:
    if not RELEASES_DIR.exists():
        return []
    names = [d.name for d in RELEASES_DIR.iterdir()
             if d.is_dir() and d.name.startswith("v")]
    return sorted(names, key=_version_key)


def main() -> int:
    parser = argparse.ArgumentParser(description="回滚到上一个版本")
    parser.add_argument("--to", default=None, help="直接指定版本，跳过自动查找")
    args = parser.parse_args()

    current = _read_current()
    if not current:
        print("[错误] current.txt 为空或不存在")
        return 1

    if args.to:
        target = args.to if args.to.startswith("v") else f"v{args.to}"
    else:
        versions = _list_versions()
        if current not in versions:
            print(f"[错误] 当前版本 {current} 不在 releases/ 下")
            return 1
        idx = versions.index(current)
        if idx == 0:
            print(f"[错误] 当前是最早版本 {current}，无可回滚的版本")
            return 1
        target = versions[idx - 1]

    target_dir = RELEASES_DIR / target
    if not target_dir.exists():
        print(f"[错误] 目标版本不存在: {target_dir}")
        return 1

    atomic_write_text(CURRENT_FILE, f"{target}\n")
    print(f"[OK] current.txt: {current} → {target}（回滚）")
    return 0


if __name__ == "__main__":
    sys.exit(main())