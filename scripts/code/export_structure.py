"""export_structure.py — 导出当前版本结构摘要

产物（全部在 工作区/）：
- 工作区/02_项目结构.md      文件清单 + 函数清单 + 结构地图 + 判断规则
- 工作区/03_关键函数.md      key_functions 声明的函数全文
- 工作区/04_改动模板.json    changes.json 模板
- 工作区/05_当前版本.txt     当前版本号
"""

from __future__ import annotations

import ast
import json
import sys
import types
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
RELEASES_DIR = PROJECT_ROOT / "releases"
CURRENT_FILE = RELEASES_DIR / "current.txt"
WORKSPACE_DIR = PROJECT_ROOT / "工作区"

BUSINESS_SCRIPTS = [
    "00_validate.py", "02_compute_indicators.py", "03_spot_features.py",
    "04_percentile.py", "05_validate_leadlag.py", "06_report.py",
    "07_scorecard.py", "05b_structure_validation.py", "run_all.py", "update_map.py",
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


def _analyze(path: Path) -> Dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {"functions": [], "structure_map": []}

    functions = []
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        doc = ast.get_docstring(node) or ""
        n_branches = sum(
            1 for n in ast.walk(node)
            if isinstance(n, (ast.If, ast.For, ast.While, ast.Try))
        )
        n_lines = node.end_lineno - node.lineno + 1  # type: ignore[operator]
        functions.append({
            "name": node.name,
            "lineno": node.lineno,
            "end_lineno": node.end_lineno,
            "n_lines": n_lines,
            "n_branches": n_branches,
            "doc": doc.strip().split("\n")[0] if doc else "",
        })

    structure_map = []
    prev_end = 0
    for fn in functions:
        if fn["lineno"] > prev_end + 1:
            if prev_end > 0:
                structure_map.append({
                    "start": prev_end + 1, "end": fn["lineno"] - 1,
                    "label": "（模块级代码 / 常量 / MODULE_INFO）",
                })
            else:
                structure_map.append({
                    "start": 1, "end": fn["lineno"] - 1,
                    "label": "（模块 docstring / import / 常量）",
                })
        structure_map.append({
            "start": fn["lineno"], "end": fn["end_lineno"],
            "label": f"函数 `{fn['name']}`",
        })
        prev_end = fn["end_lineno"]

    return {"functions": functions, "structure_map": structure_map}


def _render_structure(version: str, scripts_data: Dict[str, Dict]) -> str:
    lines = ["# 项目结构摘要\n"]
    lines.append(f"> 版本：{version}")
    lines.append(f"> 生成：{datetime.now():%Y-%m-%d %H:%M:%S}")
    lines.append("")
    lines.append("> 本文档供 AI 定位改动位置。")
    lines.append("> AI 读完后按末尾「判断规则」决定「摘要够不够」：够就写 changes.json，不够就请用户跑 4b_导出完整源码.bat。\n")
    lines.append("---\n")

    for script_name, data in scripts_data.items():
        mi = data["module_info"]
        analysis = data["analysis"]
        lines.append(f"## {script_name}（v{mi.get('version', '?')}）\n")

        consts = data.get("constants", [])
        if consts:
            lines.append("### 模块级常量\n")
            lines.append("| 名称 | 值 | 行号 |")
            lines.append("|---|---|---|")
            for c in consts:
                lines.append(f"| `{c['name']}` | `{c['value']}` | {c['lineno']} |")
            lines.append("")

        funcs = analysis["functions"]
        if funcs:
            lines.append("### 函数清单\n")
            lines.append("| 函数 | 行号 | 行数 | 分支数 | docstring |")
            lines.append("|---|---|---|---|---|")
            for f in funcs:
                lines.append(
                    f"| `{f['name']}` | {f['lineno']}–{f['end_lineno']} "
                    f"| {f['n_lines']} | {f['n_branches']} | {f['doc']} |"
                )
            lines.append("")

        sm = analysis["structure_map"]
        if sm:
            lines.append("### 结构地图\n")
            lines.append("```text")
            for block in sm:
                lines.append(f"{block['start']:>4}–{block['end']:<4}  {block['label']}")
            lines.append("```")
            lines.append("")

        if mi:
            lines.append("### MODULE_INFO\n")
            lines.append(f"- name: `{mi.get('name', '')}`")
            lines.append(f"- version: `{mi.get('version', '')}`")
            if "key_functions" in mi:
                lines.append(f"- key_functions: {len(mi['key_functions'])} 个")
            if "known_pitfalls" in mi:
                lines.append(f"- known_pitfalls: {len(mi['known_pitfalls'])} 条")
            lines.append("")

        lines.append("---\n")

    lines.append("## AI 判断规则（必读）\n")
    lines.append("### 摘要够用（直接写 changes.json）的条件：\n")
    lines.append("- 改动只涉及：新增函数 / 新增文件 / 改常量 / 改 import / 改 MODULE_INFO")
    lines.append("- 如果涉及「替换函数」：该函数在 `03_关键函数.md` 里有全文")
    lines.append("- 如果涉及「替换私有函数」（不在 key_functions 里）：该函数 **行数 <20 且分支 <5**")
    lines.append("- 不需要「改函数内部某几行」（只能替换整个函数）")
    lines.append("- 不需要「拆文件/合并文件/调整函数顺序」")
    lines.append("")
    lines.append("### 摘要不够（要求用户跑 4b_导出完整源码.bat）的情况：\n")
    lines.append("- 替换的函数行数 >50 或分支 >10")
    lines.append("- 需要改函数内部逻辑（不是替换整个函数）")
    lines.append("- 需要结构性重构（拆文件/合并文件/调整顺序）")
    lines.append("")
    lines.append("### 操作类型对照表\n")
    lines.append("| 需求 | op | 备注 |")
    lines.append("|---|---|---|")
    lines.append("| 替换一个函数 | `replace_function` | code 给完整新函数 |")
    lines.append("| 在某函数后加新函数 | `insert_function_after` | anchor 指定锚点 |")
    lines.append("| 在某函数前加新函数 | `insert_function_before` | anchor 指定锚点 |")
    lines.append("| 删函数 | `delete_function` | name 指定 |")
    lines.append("| 改常量 | `update_constant` | value 给新值 |")
    lines.append("| 加 import | `add_import` | code 给 import 语句 |")
    lines.append("| 改 MODULE_INFO | `replace_module_info` | code 给完整 dict |")
    lines.append("")
    lines.append("> 不支持：函数内部行级修改、函数顺序调整、拆文件、合并文件。这些走 `mode: full_file`。")
    return "\n".join(lines)


def _render_key_functions(version: str, scripts_data: Dict[str, Dict]) -> str:
    lines = ["# 关键函数全文\n"]
    lines.append(f"> 版本：{version}")
    lines.append(f"> 生成：{datetime.now():%Y-%m-%d %H:%M:%S}")
    lines.append("")
    lines.append("> 只包含 `MODULE_INFO.key_functions` 里声明的函数全文。")
    lines.append("> 私有辅助函数只给签名和 docstring，在 `02_项目结构.md` 里。\n")
    lines.append("---\n")

    for script_name, data in scripts_data.items():
        mi = data["module_info"]
        key_funcs = mi.get("key_functions", [])
        if not key_funcs:
            continue

        source_lines = data["source_lines"]
        func_map = {f["name"]: f for f in data["analysis"]["functions"]}

        lines.append(f"## {script_name}（v{mi.get('version', '?')}）\n")
        for fn_name in key_funcs:
            if fn_name not in func_map:
                lines.append(f"### `{fn_name}`\n\n_（该函数当前不存在）_\n")
                continue
            fn = func_map[fn_name]
            lines.append(f"### `{fn_name}`（{fn['lineno']}–{fn['end_lineno']} 行）\n")
            lines.append("```python")
            lines.append("\n".join(source_lines[fn["lineno"] - 1:fn["end_lineno"]]))
            lines.append("```\n")
        lines.append("")

    return "\n".join(lines)


def _render_template() -> str:
    """生成 04_改动模板.json（新版多文件 schema）。

    files 数组内每个条目对应一个目标文件，一次声明可跨多个文件，
    整批只吃一个版本号。旧的单文件 {target, operations} 格式仍被
    apply_staging 兼容消费，但模板只出新格式。
    """
    template = {
        "mode": "incremental",
        "files": [
            {
                "target": "06_report.py",
                "operations": [
                    {
                        "op": "replace_function",
                        "name": "weather_commentary",
                        "expected_signature": "def weather_commentary(r):",
                        "code": "def weather_commentary(r):\n    \"\"\"天气解读\"\"\"\n    # ... AI 填完整新函数 ...\n    pass\n",
                    },
                ],
            },
        ],
    }
    return json.dumps(template, ensure_ascii=False, indent=2)


def _extract_constants(text: str) -> List[Dict[str, Any]]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    result = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    try:
                        value = ast.literal_eval(node.value)
                    except Exception:
                        continue
                    if isinstance(value, (str, int, float, bool, type(None))):
                        result.append({
                            "name": target.id,
                            "value": repr(value),
                            "lineno": node.lineno,
                        })
    return result


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    version = _read_current()
    if not version:
        print(f"[错误] current.txt 不存在")
        return 1

    version_dir = RELEASES_DIR / version
    code_dir = version_dir / "code"
    if not code_dir.exists():
        print(f"[错误] {code_dir} 不存在")
        return 1

    print(f"[导出] 版本: {version}")

    scripts_data = {}
    for name in BUSINESS_SCRIPTS:
        p = code_dir / name
        if not p.exists():
            continue
        mi = _load_module_info(p)
        analysis = _analyze(p)
        text = p.read_text(encoding="utf-8")
        scripts_data[name] = {
            "module_info": mi,
            "analysis": analysis,
            "source_lines": text.split("\n"),
            "constants": _extract_constants(text),
        }
        print(f"  {name}: {len(analysis['functions'])} 函数")

    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

    structure_file = WORKSPACE_DIR / "02_项目结构.md"
    structure_file.write_text(_render_structure(version, scripts_data), encoding="utf-8")
    print(f"[OK] {structure_file}")

    key_file = WORKSPACE_DIR / "03_关键函数.md"
    key_file.write_text(_render_key_functions(version, scripts_data), encoding="utf-8")
    print(f"[OK] {key_file}")

    template_file = WORKSPACE_DIR / "04_改动模板.json"
    template_file.write_text(_render_template(), encoding="utf-8")
    print(f"[OK] {template_file}")

    version_file = WORKSPACE_DIR / "05_当前版本.txt"
    version_file.write_text(version + "\n", encoding="utf-8")
    print(f"[OK] {version_file}")

    print()
    print("[下一步] 把 02_项目结构.md + 03_关键函数.md + 04_改动模板.json + 05_当前版本.txt 一起给 AI")
    return 0


if __name__ == "__main__":
    sys.exit(main())
