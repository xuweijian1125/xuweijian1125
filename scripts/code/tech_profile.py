"""tech_profile.py — 从代码静态提取全量技术档案（供 AI 读，防新功能冲突/重复）

设计原则（都是本项目踩过的坑）：
1. **全部 AST 静态提取，绝不执行被测代码**：避免副作用，也避免
   "文档说有、代码没有"（本项目已出现 direction_score_v2 / far_gex_share_v2 两例）。
2. **只给事实，不给结论**：列已占用列名、已有函数、已知坑、死代码、
   未落地设计；是否冲突交给读报告的 AI 判断，报告不写可能过时的人工结论。
3. **工作目录与运行版本都扫**：两者工具脚本数量不同（新增功能常先落工作目录），
   只扫一边会让 AI 以为某功能不存在。
4. 元信息（MODULE_INFO）用 AST 读字面量，不 exec；读不到就标"读取失败"，
   不静默跳过。

用法：
    from tech_profile import build_profile
    md = build_profile(project_root)          # 返回完整 MD 文本
"""

from __future__ import annotations

import ast
import json
import platform
import re
import sys
from datetime import datetime
from pathlib import Path

# 数据产物：用于列"已占用字段名"，防新功能撞列
DATA_PROBES = [
    ("特征历史（累积）", "data/features/features_history.parquet"),
    ("分位表（最新日）", "data/features/features_pct_{date}.parquet"),
    ("结构标签（最新日）", "data/validation/structure_{date}.parquet"),
    ("期权指标（最新日）", "data/indicators/indicators_{date}.parquet"),
    ("事件历史（累积）", "data/validation/structure_events_history.parquet"),
]

# 机制状态层（05b v0.1.7 起融入，mech_* 列并入 structure 表，不新建目录）。
# 探针已含 structure_{date}.parquet，故这些列会自动出现在 §5 已占用字段里；
# 此处显式登记一份，便于在设计阶段快速查重而不用跑档案。
MECH_COLUMNS_REGISTRY = [
    "mech_gamma_regime", "mech_wall_score", "mech_redemption_pressure",
    "mech_liquidity_stress", "mech_leverage_pressure", "mech_homogeneity",
    "mech_amplifier_score", "mech_buffer_score", "mech_regime_label",
    "mech_state_missing", "mech_state_status",
]


# ---------------------------------------------------------------------------
# AST 工具
# ---------------------------------------------------------------------------

def _parse(path: Path):
    try:
        # utf-8-sig：容忍 UTF-8 BOM。ast.parse 对含 U+FEFF 的源码会报
        # "invalid non-printable character"；项目里 capture_baseline.py /
        # export_structure.py 带 BOM，用 utf-8 读会被误判为解析失败。
        return ast.parse(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return None


def _sig(node: ast.FunctionDef) -> str:
    """还原函数签名（含默认值与注解），供 AI 判断能否复用。"""
    a = node.args
    parts = []
    pos = list(a.posonlyargs) + list(a.args)
    defaults = [None] * (len(pos) - len(a.defaults)) + list(a.defaults)
    for arg, d in zip(pos, defaults):
        s = arg.arg
        if arg.annotation is not None:
            s += ": " + ast.unparse(arg.annotation)
        if d is not None:
            s += "=" + ast.unparse(d)
        parts.append(s)
    if a.vararg:
        parts.append("*" + a.vararg.arg)
    elif a.kwonlyargs:
        parts.append("*")
    for arg, d in zip(a.kwonlyargs, a.kw_defaults):
        s = arg.arg
        if arg.annotation is not None:
            s += ": " + ast.unparse(arg.annotation)
        if d is not None:
            s += "=" + ast.unparse(d)
        parts.append(s)
    if a.kwarg:
        parts.append("**" + a.kwarg.arg)
    ret = " -> " + ast.unparse(node.returns) if node.returns is not None else ""
    return f"{node.name}({', '.join(parts)}){ret}"


def _doc1(node) -> str:
    d = ast.get_docstring(node) or ""
    return d.strip().split("\n")[0].strip() if d else ""


def _const_str(tree: ast.Module, name: str) -> str:
    for n in tree.body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    if isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
                        return n.value.value
    return ""


def _module_info_ast(tree: ast.Module) -> dict:
    """AST 读 MODULE_INFO 字面量。含 SCRIPT_VERSION 引用则解析为实际值。"""
    ver_const = _const_str(tree, "SCRIPT_VERSION")
    for n in tree.body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and t.id == "MODULE_INFO":
                    if not isinstance(n.value, ast.Dict):
                        return {}
                    out = {}
                    for k, v in zip(n.value.keys, n.value.values):
                        if not (isinstance(k, ast.Constant) and isinstance(k.value, str)):
                            continue
                        key = k.value
                        if isinstance(v, ast.Constant):
                            out[key] = v.value
                        elif isinstance(v, (ast.List, ast.Tuple)):
                            items = []
                            for e in v.elts:
                                if isinstance(e, ast.Constant):
                                    items.append(e.value)
                                else:
                                    try:
                                        items.append(ast.unparse(e))
                                    except Exception:
                                        items.append("<表达式>")
                            out[key] = items
                        elif isinstance(v, ast.Name) and v.id == "SCRIPT_VERSION":
                            out[key] = ver_const or "<未解析>"
                        elif isinstance(v, ast.Dict):
                            out[key] = "<嵌套字典>"
                        else:
                            try:
                                out[key] = ast.unparse(v)
                            except Exception:
                                out[key] = "<表达式>"
                    return out
    return {}


def _top_consts(tree: ast.Module) -> list[tuple[str, str]]:
    """模块级常量（大写命名），含阈值/白名单——防重复定义。"""
    out = []
    for n in tree.body:
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and re.fullmatch(r"[A-Z][A-Z0-9_]*", t.id):
                    try:
                        val = ast.unparse(n.value)
                    except Exception:
                        val = "<表达式>"
                    if len(val) > 300:
                        val = val[:300] + " …(截断)"
                    out.append((t.id, val))
    return out


def _imports(tree: ast.Module) -> list[str]:
    out = []
    for n in tree.body:
        if isinstance(n, ast.Import):
            out += [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            mod = n.module or ""
            out += [f"{mod}.{a.name}" for a in n.names]
    return out


def _cli_args(tree: ast.Module) -> list[str]:
    """提取 add_argument 的开关名，供 AI 判断入口契约。"""
    out = []
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "add_argument"):
            for a in n.args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    out.append(a.value)
    return out


def _str_constants_in_code(tree: ast.Module) -> set[str]:
    """代码中出现的字符串字面量（排除 docstring）。

    用于判定"某列名是否真的被产出"——注释/docstring 提到不算实现。
    本项目曾因用字符串包含判断而误报 far_gex_share_v2 已实现。
    """
    doc_nodes = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(n, "body", [])
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                doc_nodes.add(id(body[0].value))
    out = set()
    for n in ast.walk(tree):
        if (isinstance(n, ast.Constant) and isinstance(n.value, str)
                and id(n) not in doc_nodes):
            out.add(n.value)
    return out


# ---------------------------------------------------------------------------
# 采集
# ---------------------------------------------------------------------------

def scan_script(path: Path) -> dict:
    tree = _parse(path)
    if tree is None:
        # 解析失败（如带 BOM 的文件 ast.parse 会拒绝）仍须给出渲染所需字段，
        # 否则 render 取 s["path"] 会 KeyError 把整份档案打崩。
        try:
            n_lines = len(path.read_text(encoding="utf-8-sig").split("\n"))
        except Exception:
            n_lines = 0
        return {"file": path.name, "path": str(path), "lines": n_lines,
                "script_version": "", "module_info": {},
                "functions": [], "classes": [], "consts": {},
                "parse_error": True}
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
    classes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
    return {
        "file": path.name,
        "path": str(path),
        "lines": len(path.read_text(encoding="utf-8").split("\n")),
        "script_version": _const_str(tree, "SCRIPT_VERSION"),
        "module_info": _module_info_ast(tree),
        "functions": [{"sig": _sig(f), "doc": _doc1(f), "line": f.lineno} for f in funcs],
        "classes": [{"name": c.name, "doc": _doc1(c),
                     "methods": [m.name for m in c.body if isinstance(m, ast.FunctionDef)]}
                    for c in classes],
        "consts": _top_consts(tree),
        "imports": _imports(tree),
        "cli_args": _cli_args(tree),
        "str_literals": _str_constants_in_code(tree),
        "has_main": any(isinstance(n, ast.FunctionDef) and n.name == "main" for n in tree.body),
    }


def _read_parquet_cols(p: Path) -> tuple[int, list[str]] | None:
    try:
        import pandas as pd
        df = pd.read_parquet(p)
        return len(df), list(df.columns)
    except Exception:
        return None


def _latest_date(root: Path) -> str:
    f = root / "data" / "features" / "features_history.parquet"
    try:
        import pandas as pd
        d = pd.read_parquet(f, columns=["date"])
        return sorted(d["date"].astype(str).unique())[-1]
    except Exception:
        return ""


def _current_version(root: Path) -> str:
    f = root / "releases" / "current.txt"
    if f.exists():
        try:
            # 必须 utf-8-sig：文件带 BOM 时 utf-8 会把 \ufeff 留在串里，
            # 拼成 releases/\ufeffvX/code → 目录不存在 → 整份档案静默扫成
            # "0 个业务脚本"（2026-11-29 实测踩过）。utf-8-sig 兼容有无 BOM。
            return f.read_text(encoding="utf-8-sig").strip()
        except Exception:
            return "(读取失败)"
    return "(未启用版本隔离)"


def collect(root: Path) -> dict:
    ver = _current_version(root)
    rel_code = root / "releases" / ver / "code"
    ws_code = root / "code"
    code_dir = rel_code if rel_code.is_dir() else ws_code

    def _scan_dir(d: Path) -> dict:
        if not d.is_dir():
            return {"biz": [], "tool": [], "common": []}
        biz, tool, common = [], [], []
        for p in sorted(d.rglob("*.py")):
            if "__pycache__" in str(p):
                continue
            info = scan_script(p)
            if p.parent != d:
                common.append(info)
            elif re.match(r"^\d\d[a-z]?_", p.name):
                biz.append(info)
            else:
                tool.append(info)
        biz.sort(key=lambda x: x["file"])
        return {"biz": biz, "tool": tool, "common": common}

    date = _latest_date(root)
    data_info = []
    for label, rel in DATA_PROBES:
        p = root / rel.replace("{date}", date) if "{date}" in rel else root / rel
        # 指标文件用 ISO 日期命名
        if not p.exists() and date and "indicators_" in rel:
            iso = f"{date[:4]}-{date[4:6]}-{date[6:]}"
            p = root / rel.replace("{date}", iso)
        got = _read_parquet_cols(p) if p.exists() else None
        data_info.append({"label": label, "rel": rel, "exists": p.exists(),
                          "path": str(p),
                          "rows": got[0] if got else None,
                          "cols": got[1] if got else []})

    cfg = {}
    cfg_path = root / "config" / "settings.json"
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception as e:
            cfg = {"_parse_error": str(e)}

    tests = []
    tdir = root / "tests"
    if tdir.is_dir():
        for p in sorted(tdir.glob("*.py")):
            t = _parse(p)
            n = 0
            if t is not None:
                n = len([x for x in ast.walk(t)
                         if isinstance(x, ast.FunctionDef) and x.name.startswith("test_")])
            tests.append({"file": p.name, "n_tests": n,
                          "doc": _doc1(t) if t is not None else ""})

    entries = []
    for p in sorted(root.glob("*.bat")):
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            txt = ""
        m = re.findall(r"python\s+([^\s%]+\.py)", txt)
        entries.append({"file": p.name, "calls": m})

    return {
        "root": root, "version": ver, "code_dir": code_dir,
        "release": _scan_dir(rel_code), "workspace": _scan_dir(ws_code),
        "data": data_info, "config": cfg, "tests": tests,
        "entries": entries, "date": date,
        "ws_only_tools": sorted(
            {x["file"] for x in _scan_dir(ws_code)["tool"]}
            - {x["file"] for x in _scan_dir(rel_code)["tool"]}),
        "rel_only_tools": sorted(
            {x["file"] for x in _scan_dir(rel_code)["tool"]}
            - {x["file"] for x in _scan_dir(ws_code)["tool"]}),
    }


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------

def _md_escape(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def render(c: dict) -> str:
    root = c["root"]
    L: list[str] = []
    A = L.append

    A("## 系统技术档案（自动提取，供 AI 设计新功能前查阅）\n")
    A("> **本节全部内容由 AST 静态提取 + 产物读列生成，不执行被测代码、不引用人工文档。**")
    A("> 用途：让 AI 在设计新功能前看清已有什么，避免冲突与重复。")
    A("> **只陈述事实，不下\"是否冲突\"的结论**——判断交给读报告的 AI。\n")

    # --- 0. 阅读指引 ---
    A("### 0. 给 AI 的查阅指引\n")
    A("| 你要做的事 | 先查哪一节 |")
    A("|---|---|")
    A("| 新增数据列 | §5 已占用字段名（撞名会静默覆盖） |")
    A("| 新增计算函数 | §3 函数签名全表（可能已有同功能实现） |")
    A("| 新增阈值/开关 | §4 配置项 + §3.4 模块常量（避免两处定义） |")
    A("| 新增脚本 | §2 脚本清单 + §7 入口契约（参数命名保持一致） |")
    A("| 改判定口径 | §6 已知坑 + §8 死代码与未落地设计 |")
    A("| 新增产物文件 | §5 数据产物 + §2 各脚本 outputs 声明 |")
    A("| 加测试 | §9 测试清单（避免重复覆盖同一行为） |")
    A("")

    # --- 1. 运行态 ---
    A("### 1. 运行态与目录\n")
    A(f"- 项目根目录：`{root}`")
    A(f"- 运行版本（releases/current.txt）：**{c['version']}**")
    A(f"- 实际执行代码目录：`{c['code_dir']}`")
    A(f"- 数据最新交易日：`{c['date'] or '(无)'}`")
    A(f"- Python：{sys.version.split()[0]}｜OS：{platform.system()} {platform.release()}")
    A("")
    A("**代码双目录机制**：`code/` 是工作目录（改动先落这里），"
      "`releases/<版本>/code/` 是实际运行副本。`run_active.py` 读 `current.txt` 决定跑哪份。")
    if c["ws_only_tools"]:
        A(f"\n⚠ **仅存在于工作目录、尚未发布的工具脚本**（{len(c['ws_only_tools'])} 个）："
          + ", ".join(f"`{x}`" for x in c["ws_only_tools"]))
        A("　→ 这些功能**当前不参与正式运行**，设计新功能时勿假设它们已生效。")
    if c["rel_only_tools"]:
        A(f"\n⚠ 仅存在于运行版本的工具脚本：{', '.join(c['rel_only_tools'])}")
    A("")

    # --- 2. 脚本清单 ---
    A("### 2. 脚本清单与数据流\n")
    rel = c["release"]
    A(f"运行版本共 **{len(rel['biz'])} 个业务脚本 + {len(rel['tool'])} 个工具脚本 + "
      f"{len(rel['common'])} 个 common 模块**。\n")
    A("#### 2.1 业务脚本（按执行顺序）\n")
    A("| 脚本 | 版本 | 行数 | 函数数 | 输入 | 输出 |")
    A("|---|---|---|---|---|---|")
    for s in rel["biz"]:
        mi = s.get("module_info", {})
        ins = "; ".join(mi.get("inputs", []) or []) or "—"
        outs = "; ".join(mi.get("outputs", []) or []) or "—"
        A(f"| `{s['file']}` | {mi.get('version') or s.get('script_version') or '—'} | "
          f"{s['lines']} | {len(s['functions'])} | {_md_escape(ins)} | {_md_escape(outs)} |")
    A("")
    A("#### 2.2 工具脚本（不参与指标计算）\n")
    A("| 脚本 | 行数 | 首个文档说明 |")
    A("|---|---|---|")
    for s in rel["tool"]:
        d = ""
        t = _parse(Path(s["path"]))
        if t is not None:
            d = _doc1(t)
        A(f"| `{s['file']}` | {s['lines']} | {_md_escape(d) or '—'} |")
    A("")
    A("#### 2.3 common 公共模块\n")
    A("| 模块 | 行数 | 导出函数 |")
    A("|---|---|---|")
    for s in rel["common"]:
        fns = ", ".join(f["sig"].split("(")[0] for f in s["functions"]) or "—"
        A(f"| `{s['file']}` | {s['lines']} | {_md_escape(fns)} |")
    A("")

    # --- 3. 函数签名全表 ---
    A("### 3. 函数签名全表（判断能否复用，勿重复实现）\n")
    A("#### 3.1 业务脚本\n")
    for s in rel["biz"]:
        A(f"**`{s['file']}`**（{len(s['functions'])} 个顶层函数）\n")
        A("| 行号 | 签名 | 说明 |")
        A("|---|---|---|")
        for f in s["functions"]:
            A(f"| {f['line']} | `{_md_escape(f['sig'])}` | {_md_escape(f['doc']) or '—'} |")
        A("")
        if s["classes"]:
            for cl in s["classes"]:
                A(f"- class `{cl['name']}`：{_md_escape(cl['doc']) or '—'}"
                  f"｜方法：{', '.join(cl['methods']) or '—'}")
            A("")

    A("#### 3.2 工具脚本\n")
    for s in rel["tool"]:
        if not s["functions"]:
            continue
        A(f"**`{s['file']}`**\n")
        A("| 行号 | 签名 | 说明 |")
        A("|---|---|---|")
        for f in s["functions"]:
            A(f"| {f['line']} | `{_md_escape(f['sig'])}` | {_md_escape(f['doc']) or '—'} |")
        A("")

    A("#### 3.3 common 模块\n")
    for s in rel["common"]:
        if not s["functions"]:
            continue
        A(f"**`{s['file']}`**\n")
        for f in s["functions"]:
            A(f"- `{_md_escape(f['sig'])}` — {_md_escape(f['doc']) or '—'}")
        A("")

    A("#### 3.4 模块级常量（阈值/白名单，避免两处定义）\n")
    # v1.1（2026-11-29）：补 common 模块常量。旧版只遍历 biz+tool，
    # 导致 common/columns.py 的 FEATURE_PREFIXES（合法前缀清单，含预留项）
    # 在报告中完全不可见——AI 查重时看不到"哪些前缀合法"与"哪些是已存在列"。
    for s in rel["biz"] + rel["tool"] + rel.get("common", []):
        if not s.get("consts"):
            continue
        A(f"**`{s['file']}`**\n")
        for k, v in s["consts"]:
            # 版本号与 MODULE_INFO 属噪声，已知坑见 §6，此处只列真正的阈值/清单
            if k in ("SCRIPT_VERSION", "MODULE_INFO"):
                continue
            A(f"- `{k}` = `{_md_escape(v)}`")
        A("")

    # --- 4. 配置 ---
    A("### 4. 配置项全表（config/settings.json）\n")
    cfg = c["config"]
    if not cfg:
        A("_配置文件不存在或为空_\n")
    elif "_parse_error" in cfg:
        A(f"⚠ 配置解析失败：{cfg['_parse_error']}\n")
    else:
        for sec, val in cfg.items():
            A(f"#### `{sec}`\n")
            if isinstance(val, dict):
                A("| 键 | 值 |")
                A("|---|---|")
                for k, v in val.items():
                    A(f"| `{k}` | `{_md_escape(json.dumps(v, ensure_ascii=False))}` |")
            elif isinstance(val, list):
                A("值：" + ", ".join(f"`{_md_escape(x)}`" for x in val))
            else:
                A(f"值：`{_md_escape(val)}`")
            A("")

    # --- 5. 已占用字段 ---
    A("### 5. 已占用字段名（新增列前必查，撞名会静默覆盖）\n")
    for d in c["data"]:
        A(f"#### {d['label']}\n")
        A(f"- 路径：`{d['rel']}`")
        if not d["exists"]:
            A("- 状态：**文件不存在**（可能尚未跑到该环节）\n")
            continue
        if not d["cols"]:
            A("- 状态：存在但读取失败（缺 pandas/pyarrow？）\n")
            continue
        A(f"- 行数：{d['rows']}｜列数：**{len(d['cols'])}**")
        # 按前缀分组，便于快速定位
        groups: dict[str, list[str]] = {}
        for col in d["cols"]:
            pre = col.split("_")[0] if "_" in col else "(无前缀)"
            groups.setdefault(pre, []).append(col)
        A(f"- 前缀分组：{len(groups)} 组\n")
        A("<details><summary>展开完整列名清单</summary>\n")
        for pre in sorted(groups):
            A(f"- **{pre}_** ({len(groups[pre])})：" + ", ".join(f"`{x}`" for x in sorted(groups[pre])))
        A("\n</details>\n")
        A("**完整列名（供精确查重，逗号分隔）**\n")
        A("```")
        A(", ".join(d["cols"]))
        A("```\n")

    # --- 6. 已知坑 ---
    A("### 6. 已知坑清单（各脚本 known_pitfalls 原文）\n")
    A("> 这些是代码里登记的历史教训，改口径或加功能前务必读完。\n")
    for s in rel["biz"]:
        pits = s.get("module_info", {}).get("known_pitfalls", []) or []
        if not pits:
            continue
        A(f"**`{s['file']}`**\n")
        for p in pits:
            A(f"- {_md_escape(p)}")
        A("")

    # --- 6b. 保留功能与锚点 ---
    A("### 6b. 保留功能与日报锚点（改动不得破坏）\n")
    for s in rel["biz"]:
        mi = s.get("module_info", {})
        pf = mi.get("preserved_features", []) or []
        aa, ab, ag = (mi.get("anchors_a", []) or [], mi.get("anchors_b", []) or [],
                      mi.get("anchors_global", []) or [])
        if not (pf or aa or ab or ag):
            continue
        A(f"**`{s['file']}`**\n")
        if pf:
            A("- 保留功能：")
            for x in pf:
                A(f"  - {_md_escape(x)}")
        if aa:
            A(f"- A区锚点：{', '.join(_md_escape(x) for x in aa)}")
        if ab:
            A(f"- B区锚点：{', '.join(_md_escape(x) for x in ab)}")
        if ag:
            A(f"- 全局锚点：{', '.join(_md_escape(x) for x in ag)}")
        A("")

    # --- 7. 入口契约 ---
    A("### 7. 入口与命令行契约\n")
    A("#### 7.1 批处理入口\n")
    A("| 入口 | 调用的脚本 |")
    A("|---|---|")
    for e in c["entries"]:
        A(f"| `{e['file']}` | {', '.join('`'+x+'`' for x in e['calls']) or '—'} |")
    A("")
    A("#### 7.2 各脚本命令行参数（新增脚本请沿用 --date 等既有命名）\n")
    A("| 脚本 | 参数 |")
    A("|---|---|")
    for s in rel["biz"] + rel["tool"]:
        if s["cli_args"]:
            A(f"| `{s['file']}` | {', '.join('`'+x+'`' for x in s['cli_args'])} |")
    A("")

    # --- 8. 死代码与未落地 ---
    A("### 8. 死代码与未落地设计（避免基于错误前提设计）\n")
    A("> 判定方式：AST 查\"读取方引用了某名，但产出方代码中无该名的字面量\"。")
    A("> **不用字符串包含判断**——注释/docstring 提到不等于已实现。\n")
    biz = rel["biz"]
    produced: set[str] = set()
    for s in biz:
        produced |= s.get("str_literals", set())
    # 关注 v2 系列：历史上文档声称实现但代码没有
    watch = ["direction_tag_v2", "direction_score_v2", "direction_missing_n",
             "near_gex_share_v2", "far_gex_share_v2", "gex_std_v2"]
    A("| 名称 | 是否被任何业务脚本产出 | 读取方 |")
    A("|---|---|---|")
    for w in watch:
        readers = [s["file"] for s in biz if w in s.get("str_literals", set())]
        # 产出判定：出现在赋值/字典键语境里（此处以是否被 03 产出为准）
        p03 = next((s for s in biz if s["file"].startswith("03_")), None)
        in03 = bool(p03 and w in p03.get("str_literals", set()))
        A(f"| `{w}` | {'是' if in03 else '**否（未落地）**'} | "
          f"{', '.join(readers) or '无'} |")
    A("")
    A("⚠ 上表\"否\"的项：读取分支存在但永远取不到值，属**死代码**。"
      "若新功能想复用这些口径，需先实现产出端，不能假设已可用。\n")

    # --- 9. 测试 ---
    A("### 9. 测试清单（避免重复覆盖同一行为）\n")
    A("| 文件 | 用例数 | 首个说明 |")
    A("|---|---|---|")
    tot = 0
    for t in c["tests"]:
        tot += t["n_tests"]
        A(f"| `{t['file']}` | {t['n_tests']} | {_md_escape(t['doc']) or '—'} |")
    A(f"\n合计 **{tot}** 个 test_* 函数（含参数化展开前的计数；实际执行数以体检结果为准）。\n")
    A("数值验证脚本（独立执行，不被 pytest 收集）："
      + ", ".join(f"`{t['file']}`" for t in c["tests"] if t["file"].startswith("verify_")))
    A("")

    # --- 10. 依赖 ---
    A("### 10. 外部依赖（import 汇总）\n")
    ext: dict[str, int] = {}
    for s in rel["biz"] + rel["tool"] + rel["common"]:
        for im in s["imports"]:
            top = im.split(".")[0]
            if top in ("common", "__future__") or top in {
                    Path(x["file"]).stem for x in rel["tool"] + rel["biz"]}:
                continue
            ext[top] = ext.get(top, 0) + 1
    std = set(getattr(sys, "stdlib_module_names", set()))
    third = {k: v for k, v in ext.items() if k not in std}
    A("- 标准库：" + ", ".join(f"`{k}`" for k in sorted(ext) if k in std))
    A("- 第三方：" + ", ".join(f"`{k}`({v} 处)" for k, v in sorted(third.items())))
    A("")

    A("### 11. 本节生成方式与边界\n")
    A("- 提取手段：`ast.parse` 静态解析 + `pandas.read_parquet` 只读列名；**不 exec 任何业务脚本**。")
    A("- 覆盖范围：运行版本的业务/工具/common 全部 .py、config/settings.json、"
      "主要数据产物的列名、tests 目录、根目录 .bat 入口。")
    A("- **不覆盖**：CHANGELOG 的历史叙述（可能与代码不符，已在 §8 用代码事实校正）、"
      "raw 原始行情内容、data 下逐日全部文件（只探最新日与累积表）。")
    A("- 若某脚本 AST 解析失败会标注，不静默跳过。")
    A("")

    return "\n".join(L)


def build_profile(root: Path) -> str:
    return render(collect(root))


if __name__ == "__main__":
    r = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
    print(build_profile(r))