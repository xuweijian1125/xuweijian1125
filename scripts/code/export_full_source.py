"""export_full_source.py — 导出当前版本完整源码

产物：
- 工作区/完整源码/code/*.py
- 工作区/完整源码/config/settings.json
- 工作区/09_完整源码清单.md
"""

from __future__ import annotations

import shutil
import sys
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
RELEASES_DIR = PROJECT_ROOT / "releases"
CURRENT_FILE = RELEASES_DIR / "current.txt"
WORKSPACE_DIR = PROJECT_ROOT / "工作区"
FULL_SOURCE = WORKSPACE_DIR / "完整源码"


def _read_current() -> str:
    if not CURRENT_FILE.exists():
        return ""
    return CURRENT_FILE.read_text(encoding="utf-8").strip()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    version = _read_current()
    if not version:
        print(f"[错误] current.txt 不存在")
        return 1

    version_dir = RELEASES_DIR / version
    if not version_dir.exists():
        print(f"[错误] {version_dir} 不存在")
        return 1

    print(f"[导出] 版本: {version}")

    if FULL_SOURCE.exists():
        shutil.rmtree(FULL_SOURCE)

    code_src = version_dir / "code"
    config_src = version_dir / "config"
    code_dst = FULL_SOURCE / "code"
    config_dst = FULL_SOURCE / "config"

    shutil.copytree(
        code_src, code_dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
    )
    if config_src.exists():
        shutil.copytree(config_src, config_dst)

    py_files = sorted(code_dst.rglob("*.py"))
    total_lines = 0
    manifest_lines = [
        f"# 完整源码清单\n",
        f"> 版本：{version}",
        f"> 生成：{datetime.now():%Y-%m-%d %H:%M:%S}",
        "",
        "| 文件 | 行数 |",
        "|---|---|",
    ]
    for p in py_files:
        n = len(p.read_text(encoding="utf-8").splitlines())
        total_lines += n
        rel = p.relative_to(FULL_SOURCE)
        manifest_lines.append(f"| `{rel}` | {n} |")
    manifest_lines.append(f"| **合计** | **{total_lines}** |")

    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    manifest = WORKSPACE_DIR / "09_完整源码清单.md"
    manifest.write_text("\n".join(manifest_lines), encoding="utf-8")

    print(f"[OK] {FULL_SOURCE}/")
    print(f"     {len(py_files)} 个 .py 文件，共 {total_lines} 行")
    print(f"[OK] {manifest}")
    print()
    print("[下一步] 把 工作区/完整源码/ 里的内容给 AI")
    return 0


if __name__ == "__main__":
    sys.exit(main())