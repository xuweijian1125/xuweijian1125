"""init_releases.py — 初始化 releases 目录

做的事：
1. 从 code/00_validate.py 读 SCRIPT_VERSION
2. 复制 code/ 和 config/ 到 releases/v{version}/
3. 首次写 releases/current.txt

不做：
- 不改 code/ 下任何文件
- 不改 config/
- 不改一键运行.bat
- 不做 junction
- 不做检测

用法：
  python code/init_releases.py
  python code/init_releases.py --force
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
RELEASES_DIR = PROJECT_ROOT / "releases"
CURRENT_FILE = RELEASES_DIR / "current.txt"
CODE_DIR = PROJECT_ROOT / "code"
CONFIG_DIR = PROJECT_ROOT / "config"


def _read_version() -> str:
    p = CODE_DIR / "00_validate.py"
    if not p.exists():
        raise FileNotFoundError(f"找不到 {p}")
    text = p.read_text(encoding="utf-8")
    m = re.search(r'SCRIPT_VERSION\s*=\s*["\']([^"\']+)["\']', text)
    if not m:
        raise ValueError(f"在 {p} 中找不到 SCRIPT_VERSION")
    return m.group(1)


def _copy_dir(src: Path, dst: Path) -> int:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(
        src, dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
    )
    return sum(1 for _ in dst.rglob("*") if _.is_file())


def _guard_history_overwrite(version_dir: Path) -> str | None:
    """防止 --force 删掉历史快照。

    背景：发布目录名取自 00_validate.py 的 SCRIPT_VERSION。
    修复后 00 升到 0.2.4，而 releases/v0.2.4 是一个历史快照。
    此时 `1_初始化架构.bat --force` 会 rmtree 掉那份历史代码。

    规则：目标目录已存在、且不是 current.txt 指向的当前版本时，
    视为历史快照，拒绝重建（返回错误信息）。
    """
    if not version_dir.exists():
        return None
    current = ""
    if CURRENT_FILE.exists():
        try:
            current = CURRENT_FILE.read_text(encoding="utf-8").strip()
        except Exception:
            current = ""
    if current and version_dir.name == current:
        return None  # 重建当前版本是正常操作
    return (
        f"[错误] {version_dir.name} 已存在且不是当前版本（current={current or '空'}），"
        f"判定为历史快照，拒绝删除重建。\n"
        f"  原因：发布目录名取自 00_validate.py 的 SCRIPT_VERSION，"
        f"与历史快照编号可能重合。\n"
        f"  请改用 apply_staging.py 生成递增的新版本（推荐），"
        f"或先手动把该历史目录改名备份。"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="初始化 releases 目录")
    parser.add_argument("--force", action="store_true", help="已存在则删除重建")
    args = parser.parse_args()

    if not CODE_DIR.exists():
        print(f"[错误] 找不到 {CODE_DIR}")
        return 1
    if not CONFIG_DIR.exists():
        print(f"[错误] 找不到 {CONFIG_DIR}")
        return 1

    version = _read_version()
    version_dir = RELEASES_DIR / f"v{version}"

    # --force 也不允许删历史快照
    if args.force:
        guard = _guard_history_overwrite(version_dir)
        if guard:
            print(guard)
            return 1

    if version_dir.exists() and not args.force:
        print(f"[跳过] {version_dir} 已存在。如需重建，加 --force")
        if not CURRENT_FILE.exists():
            CURRENT_FILE.write_text(f"v{version}\n", encoding="utf-8")
            print(f"[OK] current.txt 写入 v{version}（补写）")
        return 0

    print(f"[初始化] 版本 v{version}")
    print(f"  code/   → {version_dir / 'code'}")
    print(f"  config/ → {version_dir / 'config'}")

    RELEASES_DIR.mkdir(parents=True, exist_ok=True)
    n_code = _copy_dir(CODE_DIR, version_dir / "code")
    n_config = _copy_dir(CONFIG_DIR, version_dir / "config")

    if not CURRENT_FILE.exists():
        CURRENT_FILE.write_text(f"v{version}\n", encoding="utf-8")
        print(f"[OK] current.txt 写入 v{version}（首次）")
    else:
        existing = CURRENT_FILE.read_text(encoding="utf-8-sig").strip()
        print(f"[保留] current.txt 已存在，内容为 {existing}，不覆盖")

    print(f"[OK] code/   {n_code} 个文件")
    print(f"[OK] config/ {n_config} 个文件")
    print()
    print("[提示] 本批只做隔离层，不改运行路径。下一步请手动验证：")
    print("  1. 运行 一键运行.bat，确认现有流程不受影响")
    print(f"  2. 运行 2_切换版本.bat --to v{version}，确认能切换")
    print("  3. 运行 3_回滚.bat，确认行为符合预期")
    return 0


if __name__ == "__main__":
    sys.exit(main())