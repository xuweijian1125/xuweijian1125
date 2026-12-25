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
from auto_version import (  # noqa: E402
    is_business_script,
    load_module_info_static,
)

# 项目根不再用 SCRIPT_DIR.parent（2026-12-25 批次3）。
# 本脚本产出的是**证据**（snapshots/baseline_LATEST.json 与 工作区/01_基线报告.md），
# 从 releases/<版本>/code/ 运行时基线会落进版本副本：预检拿副本基线比副本代码，
# 发布链在副本里自洽跑绿，而真实项目根的基线永不更新 —— 分叉那份永远不会被
# 体检发现（双目录一致性只比 .py、不比 .json/.md）。
from common.paths import get_project_root  # noqa: E402

PROJECT_ROOT = get_project_root()
RELEASES_DIR = PROJECT_ROOT / "releases"
CURRENT_FILE = RELEASES_DIR / "current.txt"
WORKSPACE_DIR = PROJECT_ROOT / "工作区"
SNAPSHOTS_DIR = PROJECT_ROOT / "snapshots"


def _discover_scripts(code_dir: Path) -> list[str]:
    """动态发现纳入基线的脚本名：业务脚本（判据同 auto_version）＋两个例外。"""
    names = [p.name for p in sorted(code_dir.glob("*.py")) if is_business_script(p)]
    for extra in _VERSIONED_EXTRA_SCRIPTS:
        if extra not in names and (code_dir / extra).exists():
            names.append(extra)
    return names


# 日报锚点：postflight 用这份清单确认新版 06_report 仍渲染出同样的骨架。
# 2026-12-25 按真实日报（676 行）与源码逐条核实在场性后重建，剔除 3 条：
#   ① "**天气解读**"      —— v0.5.0 已删除该层（06_report.py MODULE_INFO 记载
#                            「天气解读层已删除（纯复述）」），日报里早已不存在；
#   ② "**代理传导（未验证）**" —— 06_report.py:1060 在 `if pd.notna(proxy_n) and proxy_n > 0`
#                            条件内，某天全无代理标的就永久误报；
#   ③ "## 结构标签汇总"   —— :1132 `if df.empty: return` 那一支不 append，同属条件性渲染。
# 另修正 1 条：B区标题实际已扩写为「…行业/主题/商品ETF 与指数旁证」（:1019），
# 故改用**前缀**匹配，标题再扩写也不会又腐烂。「## 数据说明」同理用前缀
# （data_note.py:53 是「## 数据说明（估算与缺失披露）」、06_report.py:1837 是「## 数据说明」）。
# 新增 2 条无条件渲染的骨架：「## AI 阅读协议」(:1809)、「## 利率口径说明」(:1827，
# risk_free.py:407 与 except 分支两处都写)。
REPORT_ANCHORS = [
    "## A区：有自身期权的标的",
    "## B区：无自身期权的行业/主题",
    "**近忧（近月）**",
    "**远虑（远月）**",
    "**伏笔（背离）**",
    "**分位（未验证）**",
    "## AI 阅读协议",
    "## 利率口径说明",
    "## 数据说明",
    "## 附录：背离模式说明",
    "## 附录：术语速查",
]


def _read_current() -> str:
    if not CURRENT_FILE.exists():
        return ""
    return CURRENT_FILE.read_text(encoding="utf-8").strip()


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
    """只返回当前日报真在场的锚点，并对缺失锚点显式告警。

    基线必须只收录在场锚点：若把不存在的锚点写进基线，postflight 必然
    判「锚点丢失」而永久红灯。

    ★缺失必须打印警告。此前是一行列表推导静默丢弃，导致 REPORT_ANCHORS
    腐烂 2 条（B区标题已扩写、「天气解读」v0.5.0 已删除）数月无人察觉，
    基线从 10 条缩到 8 条而全链照常绿 —— 校验能力无声缩水正是这里造成的。
    """
    present = [a for a in REPORT_ANCHORS if a in report_text]
    missing = [a for a in REPORT_ANCHORS if a not in report_text]
    if missing:
        print(f"[警告] {len(missing)} 个锚点在当前日报中未找到"
              f"（基线只收录在场的 {len(present)} 个）：")
        for a in missing:
            print(f"  - {a}")
        print("  → 若是有意重构（标题改写/章节删除）请同步更新 REPORT_ANCHORS；")
        print("    若并非有意，则是日报骨架回归，必须先修复再采集基线。")
    return present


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
        info, mi_keys = load_module_info_static(p)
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
