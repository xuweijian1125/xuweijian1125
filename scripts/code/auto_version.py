"""auto_version.py — 自动统一并递增版本号

解决的问题：
改动代码后必须手动递增 SCRIPT_VERSION 和 MODULE_INFO.version，
两者还得一致，漏一个就被 6_预检 拦住。对不懂代码的人不友好。

本模块在 5_应用暂存 生成新版本时自动完成：
1. 找出本次真正被改动的脚本（与上一版逐字节比对）
2. 递增其 SCRIPT_VERSION 的末位（0.4.14 -> 0.4.15）
3. 把 MODULE_INFO.version 同步成同一个值
4. 若 AI/用户已经自己改过版本号，则尊重其值，只保证两处一致

只做版本号，不碰任何业务逻辑。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any, Optional

# 只处理业务脚本（00/02/03/...），工具脚本不参与版本管理
_BUSINESS_PATTERN = re.compile(r"^\d\d[a-z]?_.*\.py$")


def is_business_script(path: Path) -> bool:
    return bool(_BUSINESS_PATTERN.match(path.name))


def bump_patch(version: str) -> str:
    """0.4.14 -> 0.4.15；无法解析时原样返回。"""
    parts = version.split(".")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1}"
    return version


def read_script_version(text: str) -> Optional[str]:
    """读顶层 SCRIPT_VERSION 字面量。"""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "SCRIPT_VERSION":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        return node.value.value
    return None


def read_module_version(text: str) -> Optional[str]:
    """读 MODULE_INFO 里的 version。

    支持两种写法：
      "version": "0.4.14"          字面量
      "version": SCRIPT_VERSION    引用常量
    引用形式返回 None（表示天然一致，无需处理）。
    """
    m = re.search(r'MODULE_INFO\s*=\s*\{', text)
    if not m:
        return None
    seg = text[m.end():m.end() + 4000]
    lit = re.search(r'"version"\s*:\s*"([^"]+)"', seg)
    if lit:
        return lit.group(1)
    return None


def _replace_script_version(text: str, new_ver: str) -> str:
    return re.sub(
        r'(^SCRIPT_VERSION\s*=\s*)(["\'])([^"\']*)\2',
        lambda m: f"{m.group(1)}{m.group(2)}{new_ver}{m.group(2)}",
        text, count=1, flags=re.MULTILINE,
    )


def _replace_module_version(text: str, new_ver: str) -> str:
    """只替换 MODULE_INFO 段内的 version 字面量，不动其它字典。"""
    m = re.search(r'MODULE_INFO\s*=\s*\{', text)
    if not m:
        return text
    start = m.end()
    seg = text[start:start + 4000]
    new_seg, n = re.subn(
        r'("version"\s*:\s*")([^"]+)(")',
        lambda mm: f"{mm.group(1)}{new_ver}{mm.group(3)}",
        seg, count=1,
    )
    if n == 0:
        return text
    return text[:start] + new_seg + text[start + 4000:]


def sync_file(path: Path, *, bump: bool = True) -> Optional[dict]:
    """统一单个文件的版本号。

    bump=True  : 递增 SCRIPT_VERSION 末位，再同步 MODULE_INFO
    bump=False : 不递增，只把两处对齐（以 SCRIPT_VERSION 为准）

    返回 {name, old, new, module_old} 或 None（无需改动/非业务脚本）。
    """
    if not is_business_script(path) or not path.exists():
        return None
    text = path.read_text(encoding="utf-8")
    sv = read_script_version(text)
    if sv is None:
        return None  # 没有版本常量，跳过

    mv = read_module_version(text)
    new_sv = bump_patch(sv) if bump else sv

    # 若调用方已把 SCRIPT_VERSION 提上去了，但 MODULE_INFO 还是旧值，
    # 这里只对齐、不再二次递增（避免版本号跳两级）。
    if mv is not None and mv != sv and bump:
        # SCRIPT_VERSION 比 MODULE_INFO 新 → 认为已手动递增过
        if _ver_tuple(sv) > _ver_tuple(mv):
            new_sv = sv

    changed = False
    new_text = text
    if new_sv != sv:
        new_text = _replace_script_version(new_text, new_sv)
        changed = True
    if mv is not None and mv != new_sv:
        new_text = _replace_module_version(new_text, new_sv)
        changed = True

    if not changed:
        return None

    # 语法校验后才落盘，避免写坏文件
    try:
        ast.parse(new_text)
    except SyntaxError as e:
        raise ValueError(f"{path.name}: 版本号替换后语法错误，已放弃写入: {e}") from e
    path.write_text(new_text, encoding="utf-8")
    return {"name": path.name, "old": sv, "new": new_sv, "module_old": mv}


def _ver_tuple(v: str) -> tuple:
    parts = v.split(".")
    try:
        return tuple(int(p) for p in parts)
    except ValueError:
        return (0,)


def sync_changed_scripts(new_code_dir: Path, old_code_dir: Path) -> list[dict]:
    """对新版本目录中「相对上一版真正改动过」的业务脚本自动统一版本号。

    未改动的文件一个字节都不碰。
    """
    results = []
    for path in sorted(new_code_dir.glob("*.py")):
        if not is_business_script(path):
            continue
        old_path = old_code_dir / path.name
        if old_path.exists() and old_path.read_bytes() == path.read_bytes():
            continue  # 内容没变，不动版本号
        info = sync_file(path, bump=True)
        if info:
            results.append(info)
    return results


# ---------------------------------------------------------------------------
# 共享工具：preflight / postflight / capture_baseline 的单一真相源
# ---------------------------------------------------------------------------
# 这三处此前各写一份同类逻辑并发生口径漂移，造成两个「校验器自身不可信」缺陷：
#   ① postflight 用 max(≠current) 选版本 —— current 已是最高版时会选中更旧的
#      版本并跑出「验证通过」，实测选中 v0.3.46 而 current 是 v0.3.47；
#   ② preflight 用 exec 加载 MODULE_INFO —— 「只读预检」会真实触发导入期副作用
#      （06_report.py 顶层调 get_latest_reports_dir() → paths._ensure_dir → mkdir）。
# 统一收敛到本模块的理由：它是工具脚本（无数字前缀、无 SCRIPT_VERSION），改它
# 不烧业务版本号；且它本就是「版本号规则」的真相源，版本选择规则天然属于它。


def parse_release_name(name: str) -> tuple:
    """把 releases/ 目录名（如 "v0.3.47"）解析为可比较元组。

    与 sync_file 内部用的 _ver_tuple 同源，只多剥一个 "v" 前缀
    （_ver_tuple 直接吃 "v0.3.47" 会因 int("v0") 失败而退化成 (0,)）。
    """
    return _ver_tuple(name.lstrip("v"))


def find_pending_release(releases_dir: Path, current: str) -> str:
    """选出「待校验的新版本」：严格大于 current 的版本目录中取最小者。

    preflight_check 与 postflight_check 必须共用本函数，禁止各自再实现一份。
    没有更高版本时返回 ""，由调用方明确报错 —— 绝不回落到更旧的版本，
    否则会对旧代码跑校验并报「通过」（假绿灯）。
    """
    if not current or not releases_dir.exists():
        return ""
    cur_key = parse_release_name(current)
    candidates: list[tuple] = []
    for d in releases_dir.iterdir():
        if not d.is_dir() or not d.name.startswith("v") or d.name == current:
            continue
        key = parse_release_name(d.name)
        if key > cur_key:
            candidates.append((key, d.name))
    if not candidates:
        return ""
    return min(candidates)[1]


def top_level_constants(tree: ast.Module) -> dict:
    """收顶层字面量常量（用于解析 `"version": SCRIPT_VERSION` 这类引用形式）。"""
    consts: dict = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name):
                    consts.setdefault(tgt.id, node.value.value)
    return consts


_UNRESOLVED = object()


def _resolve_literal(node: ast.AST, consts: dict) -> Any:
    """把 MODULE_INFO 的值节点解析为字面量；解析不了返回 _UNRESOLVED。绝不 exec。

    Constant 直取；Name 回溯顶层常量；List/Tuple 若元素全部可解析则逐项解析。
    ★key_functions / outputs / known_pitfalls / preserved_features 都是纯字符串
    列表，旧版只取标量会把它们整体丢掉 —— 对 export_structure 渲染
    03_关键函数.md 而言等于又一处静默降级（拿不到 key_functions 就渲染空文件）。
    含函数调用、推导式等不可静态求值的节点一律判为未解析，保持「不 exec」原则。
    """
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return consts.get(node.id, _UNRESOLVED)
    if isinstance(node, (ast.List, ast.Tuple)):
        out = []
        for elt in node.elts:
            val = _resolve_literal(elt, consts)
            if val is _UNRESOLVED:
                return _UNRESOLVED
            out.append(val)
        return out if isinstance(node, ast.List) else tuple(out)
    return _UNRESOLVED


def load_module_info_static(script_path: Path) -> tuple[dict, list[str]]:
    """静态提取 MODULE_INFO：返回 (可解析字段, 键名有序清单)。绝不 exec。

    扫描面是全部业务脚本，exec 会在导入期触发各脚本顶层副作用
    （06_report.py 顶层 get_latest_reports_dir() → paths._ensure_dir → mkdir，
    实测「只读预检」真的建了目录）。这里只做 AST：取 MODULE_INFO 字典的键清单
    与字面量可解析的值；version 若是引用 SCRIPT_VERSION 的形式，回溯顶层常量。

    读不到（文件缺失 / 语法错误 / 无 MODULE_INFO）返回 ({}, [])，不抛异常。

    ★用 utf-8-sig 读：本仓库确实存在带 BOM 的 .py（实测 capture_baseline.py、
    export_structure.py），BOM 会让 ast.parse 抛
    「invalid non-printable character U+FEFF」而被这里吞成「该脚本无 MODULE_INFO」。
    """
    try:
        tree = ast.parse(script_path.read_text(encoding="utf-8-sig"))
    except (SyntaxError, OSError, UnicodeDecodeError, ValueError):
        return {}, []

    info_node = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "MODULE_INFO":
                    info_node = node.value
    if not isinstance(info_node, ast.Dict):
        return {}, []

    consts = top_level_constants(tree)
    info: dict = {}
    keys: list[str] = []
    for k, v in zip(info_node.keys, info_node.values):
        if not isinstance(k, ast.Constant) or not isinstance(k.value, str):
            continue
        keys.append(k.value)
        val = _resolve_literal(v, consts)
        if val is not _UNRESOLVED:
            info[k.value] = val
    return info, keys
