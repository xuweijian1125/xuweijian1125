"""capture_baseline.py — 开始改动时生成基线快照

产物：
- snapshots/baseline_LATEST.json   （机器可读，供预检对比）
- 工作区/01_基线报告.md             （人看的，当前功能清单）

同时创建 工作区/ 目录。
"""

from __future__ import annotations

import ast
import json
import sys
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
RELEASES_DIR = PROJECT_ROOT / "releases"
CURRENT_FILE = RELEASES_DIR / "current.txt"
WORKSPACE_DIR = PROJECT_ROOT / "工作区"
SNAPSHOTS_DIR = PROJECT_ROOT / "snapshots"

# 基线白名单不再写死（v0.3.48）。
# 原 BUSINESS_SCRIPTS 只有 10 项，06c/06r/06b/04b/04c 全部漏检 ——
# 2026-12-25 实测：06c 改完后预检仍报「无问题」（假绿灯），
# 因为基线里没有这个脚本，函数清单与 MODULE_INFO 两项校验直接跳过。
# 现改为动态发现：凡 auto_version.is_business_script 认定的业务脚本全部纳入，
# 判据与版本号递增共用同一真相源，新增业务脚本自动进基线，不会再漂移。
# 另加两个无数字前缀、但确实参与版本管理的脚本。
_VERSIONED_EXTRA_SCRIPTS = ["run_all.py", "update_map.py"]

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from auto_version import is_business_script  # noqa: E402


def _discover_scripts(code_dir: Path) -> list[str]:
    """动态发现纳入基线的脚本名：业务脚本（判据同 auto_version）＋两个例外。"""
    names = [p.name for p in sorted(code_dir.glob("*.py")) if is_business_script(p)]
    for extra in _VERSIONED_EXTRA_SCRIPTS:
        if extra not in names and (code_dir / extra).exists():
            names.append(extra)
    return names

REPORT_ANCHORS = [
    "## A区：有自身期权的标的",
    "## B区：无自身期权的行业/主题ETF",
    "**近忧（近月）**",
    "**远虑（远月）**",
    "**伏笔（背离）**",
    "**分位（未验证）**",
    "**天气解读**",
    "**代理传导（未验证）**",
    "## 附录：背离模式说明",
    "## 附录：术语速查",
]


def _read_current() -> str:
    if not CURRENT_FILE.exists():
        return ""
    return CURRENT_FILE.read_text(encoding="utf-8").strip()


def _top_level_constants(tree: ast.Module) -> dict:
    """收顶层字面量常量（用于解析 `"version": SCRIPT_VERSION` 这类引用形式）。"""
    consts: dict = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    consts.setdefault(tgt.id, node.value.value)
    return consts


def _load_module_info(script_path: Path) -> tuple[dict, list[str]]:
    """静态提取 MODULE_INFO：返回 (可解析字段, 键名有序清单)。

    v0.3.48 起白名单从写死 10 项扩到全部业务脚本，扫描面变大；
    继续用 exec 会在导入期触发各脚本顶层副作用 —— preflight_check 早已
    因同一理由（「执行整个模块会触发副作用，如 02 的配置加载」）放弃 exec。
    这里同样改静态 AST：只取 MODULE_INFO 字典的键清单与字面量可解析的值，
    version 若是引用 SCRIPT_VERSION 的形式，回溯顶层常量字面量。
    """
    try:
        tree = ast.parse(script_path.read_text(encoding="utf-8"))
    except (SyntaxError, OSError, UnicodeDecodeError):
        return {}, []

    info_node = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "MODULE_INFO":
                    info_node = node.value
    if not isinstance(info_node, ast.Dict):
        return {}, []

    consts = _top_level_constants(tree)
    info: dict = {}
    keys: list[str] = []
    for k, v in zip(info_node.keys, info_node.values):
        if not isinstance(k, ast.Constant) or not isinstance(k.value, str):
            continue
        keys.append(k.value)
        if isinstance(v, ast.Constant):
            info[k.value] = v.value
        elif isinstance(v, ast.Name) and v.id in consts:
            info[k.value] = consts[v.id]
    return info, keys


def _analyze_ast(path: Path) -> dict:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return {"functions": []}
    funcs = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            doc = ast.get_docstring(node) or ""
            funcs.append({
                "name": node.name,
                "n_args": len(node.args.args),
                "doc_first_line": doc.strip().split("\n")[0] if doc else "",
            })
    return {"functions": funcs}


def _parquet_summary(scripts_root: Path) -> dict:
    try:
        import pandas as pd
    except ImportError:
        return {}
    result = {}
    for p in sorted((scripts_root / "data").rglob("*.parquet")):
        try:
            df = pd.read_parquet(p)
            result[str(p.relative_to(scripts_root))] = {
                "rows": len(df),
                "columns": list(df.columns),
            }
        except Exception:
            continue
    return result


def _extract_anchors(report_text: str) -> list[str]:
    return [a for a in REPORT_ANCHORS if a in report_text]


def _render_report(data: dict) -> str:
    lines = ["# 基线报告（开始改动前）\n"]
    lines.append(f"> 生成时间：{data['timestamp']}")
    lines.append(f"> 当前版本：{data['version']}")
    lines.append("")
    lines.append("## 脚本清单\n")
    lines.append("| 脚本 | 版本 | 函数数 |")
    lines.append("|---|---|---|")
    for name, info in data["scripts"].items():
        lines.append(f"| `{name}` | {info['module_info_version']} | {len(info['functions'])} |")
    lines.append("")
    lines.append("## 关键函数（按脚本）\n")
    for name, info in data["scripts"].items():
        if not info["functions"]:
            continue
        lines.append(f"### `{name}`\n")
        for f in info["functions"]:
            lines.append(f"- `{f['name']}`  {f['doc_first_line']}")
        lines.append("")
    lines.append("## 日报锚点\n")
    if data["report_anchors"]:
        lines.append(f"当前日报包含 {len(data['report_anchors'])} 个锚点：")
        for a in data["report_anchors"]:
            lines.append(f"- {a}")
    else:
        lines.append("_未找到最新日报，锚点清单为空_")
    lines.append("")
    lines.append("## 数据文件\n")
    if data["parquet"]:
        lines.append("| 文件 | 行数 | 列数 |")
        lines.append("|---|---|---|")
        for f, info in data["parquet"].items():
            lines.append(f"| `{f}` | {info['rows']} | {len(info['columns'])} |")
    else:
        lines.append("_无 parquet 文件_")
    return "\n".join(lines)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    current = _read_current()
    if not current:
        print(f"[错误] current.txt 不存在或为空: {CURRENT_FILE}")
        return 1

    version_dir = RELEASES_DIR / current
    if not version_dir.exists():
        print(f"[错误] 当前版本目录不存在: {version_dir}")
        return 1

    code_dir = version_dir / "code"
    scripts_root = SCRIPT_DIR.parent

    print(f"[基线] 扫描版本: {current}")
    print(f"[基线] 代码目录: releases/{current}/code/")

    scripts_data = {}
    names = _discover_scripts(code_dir)
    print(f"[基线] 纳入脚本: {len(names)} 个（动态发现，判据同 auto_version.is_business_script）")
    for name in names:
        p = code_dir / name
        if not p.exists():
            continue
        ast_info = _analyze_ast(p)
        info, mi_keys = _load_module_info(p)
        scripts_data[name] = {
            "functions": ast_info["functions"],
            "module_info_version": info.get("version", ""),
            "module_info_keys": mi_keys,
        }
        print(f"  {name}: {len(ast_info['functions'])} 函数, v{info.get('version', '?')}")

    # 2026-12-24 报告迁移：「最新日报.md」已从项目根移到「日报」文件夹。
    # 复用 common.paths 的探测（env OPTION_LATEST_REPORTS_DIR > 探测「日报」 > 项目根回落），
    # 与 06_report.py 的落盘口径同源，避免锚点采集位置与写盘位置分叉。
    # 兼容：新位置没有时回落项目根（迁移前的旧基线/旧副本）。
    try:
        from common.paths import get_latest_reports_dir
        _latest_dir = get_latest_reports_dir(scripts_root)
    except Exception:
        _latest_dir = scripts_root
    latest_report = _latest_dir / "最新日报.md"
    if not latest_report.exists() and (scripts_root / "最新日报.md").exists():
        latest_report = scripts_root / "最新日报.md"
    anchors = []
    if latest_report.exists():
        anchors = _extract_anchors(latest_report.read_text(encoding="utf-8"))
        print(f"[基线] 最新日报锚点: {len(anchors)} 个")
    else:
        print(f"[基线] 未找到 {latest_report}，锚点为空")

    data = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "version": current,
        "scripts": scripts_data,
        "report_anchors": anchors,
        "parquet": _parquet_summary(scripts_root),
    }

    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

    snapshot_file = SNAPSHOTS_DIR / "baseline_LATEST.json"
    snapshot_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] 机器快照 -> {snapshot_file}")

    report_file = WORKSPACE_DIR / "01_基线报告.md"
    report_file.write_text(_render_report(data), encoding="utf-8")
    print(f"[OK] 基线报告 -> {report_file}")

    print()
    print("[下一步] 看 工作区/01_基线报告.md，然后跑 4_开始改动.bat 的下一步（导出结构摘要）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
