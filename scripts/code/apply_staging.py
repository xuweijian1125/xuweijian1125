"""apply_staging.py — 应用改动到新版本副本

两种模式：
- 增量模式（路 B）：工作区/06_改动声明.json 存在且有 operations → 调 patch_apply.py 合并
- 完整文件模式（路 A 兜底）：staging/code/*.py 存在 → 完整文件复制

两者都有 → 报错，不允许混用。
应用成功后，06_改动声明.json 重置为模板。

产物：releases/v新版本/
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
RELEASES_DIR = PROJECT_ROOT / "releases"
CURRENT_FILE = RELEASES_DIR / "current.txt"
WORKSPACE_DIR = PROJECT_ROOT / "工作区"
STAGING_DIR = PROJECT_ROOT / "staging"
CHANGES_FILE = WORKSPACE_DIR / "06_改动声明.json"


def _read_current() -> str:
    if not CURRENT_FILE.exists():
        return ""
    return CURRENT_FILE.read_text(encoding="utf-8").strip()


def _next_version(current: str) -> str:
    body = current.lstrip("v")
    parts = body.split(".")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        major, minor, patch = (int(p) for p in parts)
        return f"v{major}.{minor}.{patch + 1}"
    return f"{current}_next"


def _read_changes() -> dict | None:
    if not CHANGES_FILE.exists():
        return None
    try:
        data = json.loads(CHANGES_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[警告] 读 {CHANGES_FILE} 失败: {e}")
        return None
    if not data.get("operations"):
        return None
    return data


def _reset_changes_template() -> None:
    """应用成功后重置为模板。"""
    template = {
        "target": "06_report.py",
        "mode": "incremental",
        "operations": [],
    }
    CHANGES_FILE.write_text(
        json.dumps(template, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"  [重置] {CHANGES_FILE.name} -> 空模板")


def _apply_incremental(current_dir: Path, new_dir: Path, changes: dict) -> None:
    """增量模式：复制 + patch_apply。"""
    target_name = changes.get("target", "")
    if not target_name:
        raise ValueError("changes.json 缺 target 字段")
    if "/" in target_name or "\\" in target_name:
        # 支持 common/config.py 这种子路径
        target_path = new_dir / "code" / target_name
    else:
        target_path = new_dir / "code" / target_name

    if not target_path.exists():
        raise ValueError(f"目标文件不存在: {target_path.relative_to(new_dir)}")

    # 写临时 changes 文件，供 patch_apply 读
    tmp_changes = new_dir / ".changes_tmp.json"
    tmp_changes.write_text(json.dumps(changes, ensure_ascii=False, indent=2), encoding="utf-8")

    try:
        import patch_apply
        print(f"  [合并] {target_name}")
        patch_apply.apply_changes_file(target_path, tmp_changes)
        print(f"  [完成] {target_name}")
    finally:
        if tmp_changes.exists():
            tmp_changes.unlink()


def _apply_full_file(current_dir: Path, new_dir: Path) -> None:
    """完整文件模式：复制 staging/code/* 到 new_dir/code/。"""
    staged_code = STAGING_DIR / "code"
    staged_config = STAGING_DIR / "config"
    if staged_code.exists():
        for src in staged_code.rglob("*"):
            if not src.is_file() or "__pycache__" in str(src):
                continue
            rel = src.relative_to(STAGING_DIR)
            dst = new_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            print(f"  [覆盖] {rel}")
    if staged_config.exists():
        for src in staged_config.rglob("*"):
            if not src.is_file():
                continue
            rel = src.relative_to(STAGING_DIR)
            dst = new_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            print(f"  [覆盖] {rel}")


def _sync_version_back_to_workspace(new_code_dir: Path, bumped: list) -> list:
    """把发布副本里递增后的版本号回写工作目录 code/。

    只替换 SCRIPT_VERSION 与 MODULE_INFO.version 两处字面量，
    不整文件覆盖——工作目录可能有尚未发布的改动，不能被盖掉。

    返回成功回写的文件名列表。
    """
    import auto_version

    workspace_code = PROJECT_ROOT / "code"
    done = []
    for b in bumped:
        name = b["name"]
        dst = workspace_code / name
        if not dst.exists():
            continue
        try:
            text = dst.read_text(encoding="utf-8")
            new_text = auto_version._replace_script_version(text, b["new"])
            new_text = auto_version._replace_module_version(new_text, b["new"])
            if new_text != text:
                import ast
                ast.parse(new_text)  # 语法校验后才落盘
                dst.write_text(new_text, encoding="utf-8")
                done.append(name)
        except Exception as e:
            print(f"  [警告] 回写 {name} 版本号失败（不影响发布）: {e}")
    return done


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    current = _read_current()
    if not current:
        print(f"[错误] current.txt 不存在或为空: {CURRENT_FILE}")
        return 1

    current_dir = RELEASES_DIR / current
    if not current_dir.exists():
        print(f"[错误] 当前版本目录不存在: {current_dir}")
        return 1

    changes = _read_changes()
    has_full_file = (STAGING_DIR / "code").exists() and any((STAGING_DIR / "code").rglob("*.py"))

    if changes and has_full_file:
        print("[错误] 增量模式和完整文件模式同时存在，不允许混用")
        print(f"  - 增量：{CHANGES_FILE}")
        print("  - 完整文件：staging/ 目录已废弃（v1.2）")
        print("  请删除 staging 目录，只用增量模式")
        return 1

    if not changes and not has_full_file:
        print("[错误] 没有可应用的改动")
        print(f"  - 把操作声明保存到 {CHANGES_FILE}（增量模式）")
        print("  - 支持：replace_function / insert_function_after /")
        print("    insert_function_before / delete_function / update_constant /")
        print("    add_import / replace_module_info")
        print("  - 完整文件模式已废弃（v1.2），不再往 staging 放文件")
        return 1

    new_version = _next_version(current)
    new_dir = RELEASES_DIR / new_version
    if new_dir.exists():
        print(f"[错误] 目标版本已存在: {new_dir}")
        print(f"  请先删除，或手动改名")
        return 1

    if changes:
        print(f"[应用·增量] {current} -> {new_version}")
        print(f"[应用·增量] target: {changes.get('target', '?')}")
        print(f"[应用·增量] operations: {len(changes.get('operations', []))} 个")
    else:
        print(f"[应用·完整文件] {current} -> {new_version}")

    shutil.copytree(
        current_dir, new_dir,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
    )
    print(f"  [OK] 复制 releases/{current}/ -> releases/{new_version}/")

    try:
        if changes:
            _apply_incremental(current_dir, new_dir, changes)
        else:
            _apply_full_file(current_dir, new_dir)
    except Exception as e:
        print(f"\n[失败] {e}")
        print(f"  回滚：删除 {new_dir}")
        shutil.rmtree(new_dir, ignore_errors=True)
        return 2

    if changes:
        _reset_changes_template()

    # 自动统一版本号：改过的脚本自动递增 SCRIPT_VERSION 并同步 MODULE_INFO，
    # 用户/AI 漏写也不会被 6_预检 拦住。
    try:
        import auto_version
        bumped = auto_version.sync_changed_scripts(
            new_dir / "code", current_dir / "code"
        )
        if bumped:
            print()
            print("  [版本号自动统一]")
            for b in bumped:
                mo = b.get("module_old")
                extra = f"（MODULE_INFO 原为 {mo}，已对齐）" if mo and mo != b["new"] else ""
                print(f"    {b['name']}: {b['old']} -> {b['new']}{extra}")
            # v1.1: 把递增后的版本号回写工作目录 code/。
            # 根因修复：auto_version 只改发布副本，用户/AI 随后用工作目录
            # 覆盖发布副本时会把版本号退回旧值（本项目已发生两次）。
            # 回写后两处同源，单向覆盖不再丢失递增结果。
            wrote = _sync_version_back_to_workspace(new_dir / "code", bumped)
            if wrote:
                print("  [回写工作目录] " + ", ".join(wrote))
        else:
            print("  [版本号] 无需调整（改动未涉及带版本号的业务脚本）")
    except Exception as e:
        print(f"  [警告] 版本号自动统一失败: {e}")
        print(f"         请手动确认 SCRIPT_VERSION 与 MODULE_INFO.version 一致")

    print()
    print(f"[OK] 已生成 releases/{new_version}/")
    print(f"[下一步] 双击 6_预检.bat")
    return 0


if __name__ == "__main__":
    sys.exit(main())
