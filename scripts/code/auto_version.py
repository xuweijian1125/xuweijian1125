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
from typing import Optional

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
