"""verify_dual_dir_consistency.py — 工作目录 vs 运行副本一致性检查（体检项）

为什么需要这一项（用户 2026-11-29 指出）：
    本系统有双目录机制：
      - `code/`                      → 工作目录（改动先落这里）
      - `releases/<版本>/code/`      → 实际运行副本（run_active 读 current.txt 决定）
    这意味着：改了 code/ 但没发布，体检测的可能是 releases/ 里的旧代码；
    或反过来发布了但 code/ 又改了。两种情况下「体检通过」都不代表
    实际运行的那份代码通过了体检。

本检查做的事：
    把 code/ 与 releases/current/code/ 下所有 .py 逐文件比对内容哈希，
    列出：
      - 只在工作目录有（未发布的新文件）
      - 只在运行副本有（已废弃但仍在跑的文件）
      - 两边都有但内容不同（改过未发布，或发布后又被改）

判定：
    - 完全一致 → 通过
    - 有任何差异 → 失败，并明确指出「体检测的是工作目录 code/，
      而实际运行的是 releases/<版本>/code/，两者不一致意味着
      本次体检结论不适用于线上运行的那份代码」

例外（不算失败的已知差异）：
    __pycache__ 之类的编译产物不参与比对。
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

SCRIPT_VERSION = "0.1.0"

SCRIPT_DIR = Path(__file__).resolve().parent
import os as _os
_ROOT_ENV = _os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_ROOT_ENV) if _ROOT_ENV else SCRIPT_DIR.parent

WS_CODE = PROJECT_ROOT / "code"
REL_ROOT = PROJECT_ROOT / "releases"


def _read_current() -> str:
    f = REL_ROOT / "current.txt"
    if not f.exists():
        return ""
    try:
        # utf-8-sig：带 BOM 时会留下 \ufeff，拼出的目录不存在
        return f.read_text(encoding="utf-8-sig").strip()
    except Exception:
        return ""


def _hash_dir(d: Path) -> dict:
    """返回 {相对路径: sha256} ——只收 .py 文件。"""
    out = {}
    if not d.exists():
        return out
    for p in sorted(d.rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        try:
            out[str(p.relative_to(d)).replace("\\", "/")] = \
                hashlib.sha256(p.read_bytes()).hexdigest()
        except Exception:
            continue
    return out


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ver = _read_current()
    if not ver:
        print("[提示] 无 releases/current.txt，未启用版本隔离，跳过一致性检查")
        print("总体: 通过（未启用双目录，无需比对）")
        return 0

    rel_code = REL_ROOT / ver / "code"
    if not rel_code.exists():
        print(f"[失败] current.txt 指向 {ver}，但 {rel_code} 不存在")
        print("总体: 失败（版本指针失效）")
        return 1

    print(f"[1/2] 比对工作目录与运行副本（{ver}）...")
    ws = _hash_dir(WS_CODE)
    rel = _hash_dir(rel_code)
    print(f"      工作目录 {len(ws)} 个 .py ｜ 运行副本 {len(rel)} 个 .py")

    only_ws = sorted(set(ws) - set(rel))
    only_rel = sorted(set(rel) - set(ws))
    common = sorted(set(ws) & set(rel))
    diff = [f for f in common if ws[f] != rel[f]]

    if not (only_ws or only_rel or diff):
        print("[2/2] 内容一致")
        print()
        print("总体: 通过（工作目录与运行副本完全一致）")
        return 0

    print("[2/2] 发现差异")
    print()
    if only_ws:
        print(f"  仅在【工作目录】有（未发布的新文件，运行时不生效）{len(only_ws)} 个：")
        for f in only_ws:
            print(f"    + {f}")
    if only_rel:
        print(f"  仅在【运行副本】有（线上仍在跑，工作区已删）{len(only_rel)} 个：")
        for f in only_rel:
            print(f"    - {f}")
    if diff:
        print(f"  两边都有但【内容不同】{len(diff)} 个：")
        for f in diff:
            print(f"    ~ {f}")

    print()
    print(f"[失败] 工作目录 code/ 与运行副本 releases/{ver}/code/ 不一致")
    print("       体检实际跑的是工作目录 code/；线上跑的是运行副本。")
    print("       本次体检结论**不适用于线上运行的那份代码**。")
    print("       要么发布（5_应用暂存 → 2_切换版本），要么回滚工作目录改动。")
    print(f"总体: 失败（{len(only_ws) + len(only_rel) + len(diff)} 处差异）")
    return 1


if __name__ == "__main__":
    sys.exit(main())