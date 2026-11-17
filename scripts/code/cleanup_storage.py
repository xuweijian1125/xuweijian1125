"""cleanup_storage.py — 存储卫生一键整理（先预览、再确认、可回退）

设计原则（与项目"诚实、可回退"纪律一致）：
1. 默认只预览（--preview），不写不删。
2. 删除仅针对"可再生"垃圾（--apply-safe）：__pycache__ / .pytest_cache /
   verify_tmp / *.pyc / *.part / .atomic_* 残留。这些删了可重新生成，安全。
3. releases 里的重复日报不删除，而是"移动归档"（--archive-reports）到
   backups/releases_reports_archive_<时间戳>/，保留目录结构，可整体移回，可回退。
4. 白名单保护：绝不触碰 data 的 raw/validated/indicators/features/validation/
   scorecard、reports/、logs/、backups/、.git、config/、以及任何源码 .py。
5. 每次实际动作写审计日志 logs/cleanup_<时间戳>.log。

用法：
  python code\\cleanup_storage.py                 # 预览
  python code\\cleanup_storage.py --preview
  python code\\cleanup_storage.py --apply-safe     # 删可再生垃圾
  python code\\cleanup_storage.py --archive-reports# 归档 releases 重复日报
  python code\\cleanup_storage.py --root <目录>    # 指定根（测试用）
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

# 整目录视为可再生垃圾（记录后不再深入）
TARGET_DIRS = {"__pycache__", ".pytest_cache", "verify_tmp"}
# 单文件视为可再生垃圾
LEFTOVER_SUFFIX = (".pyc", ".part")
LEFTOVER_PREFIX = (".atomic_",)
# 绝不进入/绝不删除的目录名（保护数据与审计痕迹）
EXCLUDE = {
    ".git", "backups",
    "raw", "validated", "indicators", "features", "validation", "scorecard",
    "reports", "logs", "config",
}


def _size(p: Path) -> int:
    if p.is_file():
        try:
            return p.stat().st_size
        except OSError:
            return 0
    total = 0
    for f in p.rglob("*"):
        if f.is_file():
            try:
                total += f.stat().st_size
            except OSError:
                pass
    return total


def scan(root: Path):
    """返回 (可再生目录, 可再生文件, releases重复日报)。只读。"""
    dirs, files = [], []
    for cur, dnames, fnames in os.walk(root):
        keep = []
        for d in dnames:
            if d in TARGET_DIRS:
                dirs.append(Path(cur) / d)
            elif d in EXCLUDE:
                continue  # 剪枝，保护数据
            else:
                keep.append(d)
        dnames[:] = keep
        for f in fnames:
            if f.endswith(LEFTOVER_SUFFIX) or f.startswith(LEFTOVER_PREFIX):
                files.append(Path(cur) / f)

    dup = []
    rel = root / "releases"
    if rel.exists():
        for v in sorted(rel.iterdir()):
            if v.is_dir() and v.name.startswith("v"):
                rp = v / "reports"
                if rp.exists():
                    dup.append(rp)
                lj = v / "最新日报.md"
                if lj.exists():
                    dup.append(lj)
    return dirs, files, dup


def _mb(n: int) -> str:
    return f"{n / 1024 / 1024:.2f} MB"


def preview(root: Path) -> None:
    dirs, files, dup = scan(root)
    a_bytes = sum(_size(p) for p in dirs) + sum(_size(p) for p in files)
    b_bytes = sum(_size(p) for p in dup)
    print("=" * 64)
    print("  存储卫生预览（只读，未做任何改动）")
    print("=" * 64)
    print(f"\n[A] 可再生垃圾（--apply-safe 会删除，删后可重新生成）")
    print(f"    目录 {len(dirs)} 个 + 文件 {len(files)} 个，合计 {_mb(a_bytes)}")
    for p in dirs[:8]:
        print(f"      [dir ] {p.relative_to(root)}  {_mb(_size(p))}")
    for p in files[:8]:
        print(f"      [file] {p.relative_to(root)}")
    if len(dirs) + len(files) > 16:
        print(f"      ... 其余 {len(dirs) + len(files) - 16} 项略")
    print(f"\n[B] releases 重复日报（--archive-reports 会移动归档，可回退）")
    print(f"    {len(dup)} 项，合计 {_mb(b_bytes)}")
    for p in dup[:8]:
        print(f"      {p.relative_to(root)}  {_mb(_size(p))}")
    if len(dup) > 8:
        print(f"      ... 其余 {len(dup) - 8} 项略")
    print(f"\n[保护] 绝不触碰: data(raw/validated/indicators/features/validation/")
    print(f"       scorecard)、reports/、logs/、backups/、.git、config/、源码.py")
    print("=" * 64)


def _log(root: Path, lines: list[str]) -> Path:
    ts = time.strftime("%Y%m%d_%H%M%S")
    lg = root / "logs" / f"cleanup_{ts}.log"
    lg.parent.mkdir(parents=True, exist_ok=True)
    lg.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lg


def apply_safe(root: Path) -> int:
    dirs, files, _ = scan(root)
    lines = [f"[apply-safe] {time.strftime('%Y-%m-%d %H:%M:%S')}"]
    freed = 0
    for p in dirs:
        n = _size(p)
        shutil.rmtree(p, ignore_errors=True)
        freed += n
        lines.append(f"rmtree {p.relative_to(root)} {_mb(n)}")
        print(f"  [删目录] {p.relative_to(root)}  {_mb(n)}")
    for p in files:
        n = _size(p)
        try:
            p.unlink()
        except OSError:
            continue
        freed += n
        lines.append(f"unlink {p.relative_to(root)} {_mb(n)}")
    lines.append(f"total freed {_mb(freed)}")
    lg = _log(root, lines)
    print(f"\n[完成] 删除可再生垃圾 {len(dirs)} 目录 + {len(files)} 文件，释放 {_mb(freed)}")
    print(f"[审计] {lg}")
    return 0


def archive_reports(root: Path) -> int:
    _, _, dup = scan(root)
    if not dup:
        print("[提示] releases 下没有重复日报，无需归档。")
        return 0
    ts = time.strftime("%Y%m%d_%H%M%S")
    arc = root / "backups" / f"releases_reports_archive_{ts}"
    lines = [f"[archive-reports] {time.strftime('%Y-%m-%d %H:%M:%S')} -> {arc}"]
    moved = 0
    freed = 0
    rel_root = root / "releases"
    for p in dup:
        n = _size(p)
        rel = p.relative_to(rel_root)
        dest = arc / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(dest))
        moved += 1
        freed += n
        lines.append(f"move {rel} {_mb(n)}")
        print(f"  [归档] {rel}  {_mb(n)}")
    lines.append(f"total moved {moved} items {_mb(freed)}")
    lg = _log(root, lines)
    print(f"\n[完成] 归档 {moved} 项（{_mb(freed)}）到 {arc.name}/")
    print(f"[回退] 如需恢复，把 {arc.name}/ 下内容按原路径移回 releases/ 即可")
    print(f"[审计] {lg}")
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="存储卫生一键整理")
    ap.add_argument("--root", default=None, help="项目 scripts 根目录（默认自动定位）")
    ap.add_argument("--preview", action="store_true", help="只预览（默认）")
    ap.add_argument("--apply-safe", action="store_true", help="删除可再生垃圾")
    ap.add_argument("--archive-reports", action="store_true", help="归档 releases 重复日报")
    args = ap.parse_args()

    root = Path(args.root) if args.root else Path(__file__).resolve().parent.parent
    # 安全闸：根必须看起来像本项目，避免误扫误删别的目录
    if not (root / "code").exists():
        print(f"[错误] {root} 下没有 code/，不像项目根，拒绝操作。")
        return 1

    if args.apply_safe:
        return apply_safe(root)
    if args.archive_reports:
        return archive_reports(root)
    preview(root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
