"""preflight_check.py — 静态预检

对比 baseline 快照 vs 新版本副本：
1. 语法编译
2. 函数清单（删除 = 错误，新增 = 警告）
3. MODULE_INFO 完整性（只检查「文件有改动」的脚本）

产物：工作区/07_预检报告.md
返回码：0 通过，1 有警告可继续，2 有错误需修复
"""

from __future__ import annotations

import ast
import json
import py_compile
import sys
import types
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
RELEASES_DIR = PROJECT_ROOT / "releases"
CURRENT_FILE = RELEASES_DIR / "current.txt"
SNAPSHOTS_DIR = PROJECT_ROOT / "snapshots"
WORKSPACE_DIR = PROJECT_ROOT / "工作区"


def _read_current() -> str:
    if not CURRENT_FILE.exists():
        return ""
    return CURRENT_FILE.read_text(encoding="utf-8").strip()


def _load_baseline() -> dict:
    p = SNAPSHOTS_DIR / "baseline_LATEST.json"
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def _parse_version(v: str) -> tuple:
    body = v.lstrip("v")
    parts = body.split(".")
    try:
        return tuple(int(p) for p in parts)
    except ValueError:
        return (0,)


def _find_target_version() -> str:
    current = _read_current()
    if not current:
        return ""
    cur_key = _parse_version(current)
    candidates = []
    for d in RELEASES_DIR.iterdir():
        if not d.is_dir() or not d.name.startswith("v") or d.name == current:
            continue
        key = _parse_version(d.name)
        if key > cur_key:
            candidates.append((key, d.name))
    if not candidates:
        return ""
    return min(candidates)[1]


def _analyze_functions(path: Path) -> set[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return set()
    return {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


def _load_module_info(script_path: Path) -> dict:
    mod_name = f"_probe_{script_path.stem}"
    try:
        source = script_path.read_text(encoding="utf-8")
        mod = types.ModuleType(mod_name)
        mod.__file__ = str(script_path)
        mod.__name__ = mod_name
        sys.modules[mod_name] = mod
        try:
            exec(compile(source, str(script_path), "exec"), mod.__dict__)
            return mod.__dict__.get("MODULE_INFO") or {}
        finally:
            sys.modules.pop(mod_name, None)
    except Exception:
        return {}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    baseline = _load_baseline()
    if not baseline:
        print(f"[错误] 找不到 {SNAPSHOTS_DIR / 'baseline_LATEST.json'}")
        print("  先跑 4_开始改动.bat 生成基线")
        return 2

    target = _find_target_version()
    if not target:
        print("[错误] 没有待预检的新版本（releases/ 下只有 current）")
        print("  先跑 5_应用暂存.bat 生成新版本")
        return 2

    target_dir = RELEASES_DIR / target
    code_dir = target_dir / "code"
    if not code_dir.exists():
        print(f"[错误] {code_dir} 不存在")
        return 2

    errors: list[str] = []
    warnings: list[str] = []
    lines = [
        f"# 预检报告\n",
        f"> 生成：{datetime.now():%Y-%m-%d %H:%M:%S}",
        f"> 基线：{baseline['version']}",
        f"> 目标：{target}",
        "",
    ]

    print(f"[预检] 基线 {baseline['version']}  vs  目标 {target}")

    # 1. 语法编译
    syntax_errors = 0
    py_files = [p for p in code_dir.rglob("*.py") if "__pycache__" not in str(p)]
    for py in py_files:
        try:
            py_compile.compile(str(py), doraise=True)
        except py_compile.PyCompileError as e:
            errors.append(f"语法错误: {py.relative_to(code_dir)}: {e.msg}")
            syntax_errors += 1
    lines.append(f"## 语法编译\n\n- 检查 {len(py_files)} 个文件")
    lines.append(f"- 错误 {syntax_errors} 个\n")

    # 2. 函数清单
    func_removed = 0
    func_added = 0
    lines.append("## 函数清单\n")
    for script_name, base_info in baseline["scripts"].items():
        target_script = code_dir / script_name
        if not target_script.exists():
            errors.append(f"{script_name}: 脚本消失")
            lines.append(f"- ❌ `{script_name}`: 脚本消失")
            continue
        base_funcs = {f["name"] for f in base_info["functions"]}
        tgt_funcs = _analyze_functions(target_script)
        removed = base_funcs - tgt_funcs
        added = tgt_funcs - base_funcs
        if removed:
            for fn in sorted(removed):
                errors.append(f"{script_name}: 删除函数 `{fn}`")
                lines.append(f"- ❌ `{script_name}`: 删除函数 `{fn}`")
                func_removed += 1
        if added:
            for fn in sorted(added):
                warnings.append(f"{script_name}: 新增函数 `{fn}`")
                lines.append(f"- ⚠️ `{script_name}`: 新增函数 `{fn}`")
                func_added += 1
    lines.append(f"\n- 删除 {func_removed} 个，新增 {func_added} 个\n")

    # 3. MODULE_INFO 完整性（只检查有改动的文件）
    lines.append("## MODULE_INFO\n")
    base_dir = RELEASES_DIR / baseline["version"] / "code"
    for script_name in baseline["scripts"]:
        target_script = code_dir / script_name
        if not target_script.exists():
            continue

        base_ver = baseline["scripts"][script_name]["module_info_version"]

        if not base_ver:
            lines.append(f"- 跳过 `{script_name}`: 该脚本无 MODULE_INFO（工具脚本）")
            continue

        base_script = base_dir / script_name
        if base_script.exists() and base_script.read_bytes() == target_script.read_bytes():
            lines.append(f"- 跳过 `{script_name}`: 文件未改动")
            continue

        info = _load_module_info(target_script)
        if not info:
            errors.append(f"{script_name}: MODULE_INFO 读取失败（baseline 有 v{base_ver}）")
            lines.append(f"- ❌ `{script_name}`: MODULE_INFO 读取失败（baseline 有 v{base_ver}）")
            continue

        for required in ("name", "version"):
            if required not in info:
                errors.append(f"{script_name}: MODULE_INFO 缺 `{required}`")
                lines.append(f"- ❌ `{script_name}`: 缺 `{required}`")

        tgt_ver = info.get("version", "")
        if tgt_ver == base_ver:
            warnings.append(f"{script_name}: 版本号未变（{tgt_ver}）")
            lines.append(f"- ⚠️ `{script_name}`: 版本号未变（{tgt_ver}）")
        elif tgt_ver:
            lines.append(f"- ✅ `{script_name}`: {base_ver} -> {tgt_ver}")
    lines.append("")

    # 4. 结论
    lines.append("## 结论\n")
    if errors:
        lines.append(f"❌ **失败**（{len(errors)} 错误，{len(warnings)} 警告）")
        lines.append("\n**错误**：")
        for e in errors:
            lines.append(f"- {e}")
        lines.append("\n**允许替换前必须先修复上述错误。**")
    elif warnings:
        lines.append(f"⚠️ **通过（有警告）**（{len(warnings)} 警告）")
        lines.append("\n**警告**：")
        for w in warnings:
            lines.append(f"- {w}")
        lines.append("\n**警告不阻断替换，但请确认这些变化是否符合预期。**")
    else:
        lines.append("✅ **通过**（无错误无警告）")

    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    report_file = WORKSPACE_DIR / "07_预检报告.md"
    report_file.write_text("\n".join(lines), encoding="utf-8")
    print(f"[OK] 预检报告 -> {report_file}")

    if errors:
        print(f"\n[失败] {len(errors)} 错误，{len(warnings)} 警告")
        for e in errors[:5]:
            print(f"  - {e}")
        return 2
    if warnings:
        print(f"\n[通过·有警告] {len(warnings)} 警告")
        return 1
    print(f"\n[通过] 无问题")
    return 0


if __name__ == "__main__":
    sys.exit(main())