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
import types
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
RELEASES_DIR = PROJECT_ROOT / "releases"
CURRENT_FILE = RELEASES_DIR / "current.txt"
WORKSPACE_DIR = PROJECT_ROOT / "工作区"
SNAPSHOTS_DIR = PROJECT_ROOT / "snapshots"

BUSINESS_SCRIPTS = [
    "00_validate.py", "02_compute_indicators.py", "03_spot_features.py",
    "04_percentile.py", "05_validate_leadlag.py", "06_report.py",
    "07_scorecard.py","05b_structure_validation.py", "run_all.py", "update_map.py",
]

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
    for name in BUSINESS_SCRIPTS:
        p = code_dir / name
        if not p.exists():
            continue
        ast_info = _analyze_ast(p)
        info = _load_module_info(p)
        scripts_data[name] = {
            "functions": ast_info["functions"],
            "module_info_version": info.get("version", ""),
            "module_info_keys": sorted(info.keys()) if info else [],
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
