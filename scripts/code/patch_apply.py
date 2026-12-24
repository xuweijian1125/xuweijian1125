"""patch_apply.py — 增量合并器（核心）

输入：一个 changes.json（AI 写的操作声明）+ 一个源文件
输出：合并后的新文件内容

核心原理：
1. ast.parse 找目标函数/常量的 lineno 和 end_lineno
2. 读源文件所有行
3. 用新代码替换 [lineno-1:end_lineno] 这些行
4. 其他行一个字节不动
5. 每次操作后重新 parse（因为行号会变）

支持的操作：
- replace_function         替换整个函数
- insert_function_after    在指定函数后插入新函数
- insert_function_before   在指定函数前插入新函数
- delete_function          删除函数
- update_constant          改模块级常量（单行赋值）
- add_import               在 import 区末尾插入 import
- replace_module_info      替换整个 MODULE_INFO = {...}

三层校验：
1. 前置：expected_signature / expected_old 校验（防 AI 凭记忆写错）
2. 后置：未声明改动的函数 hash 必须不变（防 patch_apply 自身 bug）
3. 语法：生成后 py_compile（防语法错）

不做：
- 不做函数内部行级修改（退化为 replace_function）
- 不做函数顺序调整
- 不做拆文件/合并文件
"""

from __future__ import annotations

import ast
import hashlib
import json
import py_compile
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# 读源文件
# ---------------------------------------------------------------------------

def _read_source(path: Path) -> tuple[str, bool]:
    """读源码。返回 (统一 \\n 的文本, 原文件是否 CRLF)。"""
    with open(path, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    is_crlf = "\r\n" in text
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text, is_crlf


def _write_source(path: Path, text: str, is_crlf: bool) -> None:
    """原子写。is_crlf=True 时写 CRLF，否则写 LF。"""
    import os
    path.parent.mkdir(parents=True, exist_ok=True)
    if is_crlf:
        text = text.replace("\n", "\r\n")
    fd, tmp = tempfile.mkstemp(prefix=".patch_", dir=str(path.parent))
    os.close(fd)
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
        os.replace(tmp, path)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise


def _split_lines(text: str) -> List[str]:
    """按 \n 切行，每行不带 \n。"""
    lines = text.split("\n")
    # 如果原文件以 \n 结尾，split 会多一个空串；去掉它，join 时统一加
    if lines and lines[-1] == "":
        lines = lines[:-1]
    return lines


def _join_lines(lines: List[str]) -> str:
    """行列表 -> 文本，每行加 \n。"""
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# AST 辅助
# ---------------------------------------------------------------------------

def _find_top_function(tree: ast.Module, name: str) -> Optional[ast.FunctionDef]:
    """只在模块顶层找函数（不进 class / 函数内部）。"""
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    return None


def _func_start_line(node: ast.FunctionDef) -> int:
    """函数（含装饰器）的起始行，0-indexed。"""
    start = node.lineno - 1
    if node.decorator_list:
        start = min(d.lineno - 1 for d in node.decorator_list)
    return start


def _func_end_line(node: ast.FunctionDef) -> int:
    """函数最后一行的下一行（0-indexed 切片终点）。"""
    return node.end_lineno  # type: ignore[return-value]


def _snapshot_functions(source_text: str) -> Dict[str, str]:
    """{函数名: 源码 hash}，用于后置校验。"""
    try:
        tree = ast.parse(source_text)
    except SyntaxError:
        return {}
    hashes = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            lines = _split_lines(source_text)
            start = _func_start_line(node)
            end = _func_end_line(node)
            text = "\n".join(lines[start:end])
            hashes[node.name] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return hashes


def _find_constant_line(tree: ast.Module, name: str) -> Optional[tuple[int, int]]:
    """找模块级单行常量赋值，返回 (start_0idx, end_0idx)。"""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    return (node.lineno - 1, node.end_lineno)  # type: ignore[return-value]
    return None


def _find_import_block_end(tree: ast.Module) -> Optional[int]:
    """找最后一个模块级 import 的结束行（0-indexed 切片终点）。"""
    last_end = None
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            last_end = node.end_lineno  # type: ignore[assignment]
    return last_end


def _find_module_info_range(tree: ast.Module) -> Optional[tuple[int, int]]:
    """找 MODULE_INFO = {...} 的行范围。"""
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "MODULE_INFO":
                    return (node.lineno - 1, node.end_lineno)  # type: ignore[return-value]
    return None


# ---------------------------------------------------------------------------
# 操作实现（每个返回新的 lines）
# ---------------------------------------------------------------------------

def _op_replace_function(lines: List[str], op: Dict[str, Any]) -> List[str]:
    name = op["name"]
    expected_sig = op.get("expected_signature", "").strip()
    new_code = op["code"]

    text = _join_lines(lines)
    tree = ast.parse(text)
    node = _find_top_function(tree, name)
    if node is None:
        raise ValueError(f"replace_function: 找不到函数 `{name}`")

    if expected_sig:
        actual_line = lines[node.lineno - 1].strip()
        if not actual_line.startswith(expected_sig.rstrip(":")):
            raise ValueError(
                f"replace_function: `{name}` 签名不匹配\n"
                f"  期望: {expected_sig}\n"
                f"  实际: {actual_line}"
            )

    start = _func_start_line(node)
    end = _func_end_line(node)

    new_lines = new_code.rstrip("\n").split("\n")
    return lines[:start] + new_lines + lines[end:]


def _op_insert_function_after(lines: List[str], op: Dict[str, Any]) -> List[str]:
    anchor = op["anchor"]
    new_code = op["code"]

    text = _join_lines(lines)
    tree = ast.parse(text)
    node = _find_top_function(tree, anchor)
    if node is None:
        raise ValueError(f"insert_function_after: 找不到锚点函数 `{anchor}`")

    pos = _func_end_line(node)
    new_lines = new_code.rstrip("\n").split("\n")

    # 锚点后加一个空行分隔
    insert = [""] + new_lines
    return lines[:pos] + insert + lines[pos:]


def _op_insert_function_before(lines: List[str], op: Dict[str, Any]) -> List[str]:
    anchor = op["anchor"]
    new_code = op["code"]

    text = _join_lines(lines)
    tree = ast.parse(text)
    node = _find_top_function(tree, anchor)
    if node is None:
        raise ValueError(f"insert_function_before: 找不到锚点函数 `{anchor}`")

    pos = _func_start_line(node)
    new_lines = new_code.rstrip("\n").split("\n")

    # 新函数后加一个空行分隔
    insert = new_lines + [""]
    return lines[:pos] + insert + lines[pos:]


def _op_delete_function(lines: List[str], op: Dict[str, Any]) -> List[str]:
    name = op["name"]
    text = _join_lines(lines)
    tree = ast.parse(text)
    node = _find_top_function(tree, name)
    if node is None:
        raise ValueError(f"delete_function: 找不到函数 `{name}`")

    start = _func_start_line(node)
    end = _func_end_line(node)

    # 如果删除后前后都是空行，留一个空行
    result = lines[:start] + lines[end:]
    # 简单清理：如果 start-1 和 start 都是空行，删一个
    if 0 < start < len(result) and result[start - 1] == "" and result[start] == "":
        result = result[:start] + result[start + 1:]
    return result


def _op_update_constant(lines: List[str], op: Dict[str, Any]) -> List[str]:
    name = op["name"]
    expected_old = op.get("expected_old", "")
    new_value = op["value"]

    text = _join_lines(lines)
    tree = ast.parse(text)
    rng = _find_constant_line(tree, name)
    if rng is None:
        raise ValueError(f"update_constant: 找不到模块级常量 `{name}`")

    start, end = rng
    old_line = lines[start]

    if expected_old:
        if expected_old not in old_line:
            raise ValueError(
                f"update_constant: `{name}` 当前值不匹配\n"
                f"  期望包含: {expected_old}\n"
                f"  实际: {old_line}"
            )

    # 用 f-string 风格重写：name = new_value
    # 保持原缩进（顶层是 0）
    new_line = f"{name} = {new_value}"
    return lines[:start] + [new_line] + lines[end:]


def _op_add_import(lines: List[str], op: Dict[str, Any]) -> List[str]:
    new_code = op["code"].rstrip("\n")
    text = _join_lines(lines)
    tree = ast.parse(text)
    pos = _find_import_block_end(tree)
    if pos is None:
        raise ValueError("add_import: 找不到 import 区")

    new_lines = new_code.split("\n")
    return lines[:pos] + new_lines + lines[pos:]


def _op_replace_module_info(lines: List[str], op: Dict[str, Any]) -> List[str]:
    new_code = op["code"]
    text = _join_lines(lines)
    tree = ast.parse(text)
    rng = _find_module_info_range(tree)
    if rng is None:
        raise ValueError("replace_module_info: 找不到 MODULE_INFO")

    start, end = rng
    new_lines = new_code.rstrip("\n").split("\n")
    return lines[:start] + new_lines + lines[end:]


OP_DISPATCH = {
    "replace_function": _op_replace_function,
    "insert_function_after": _op_insert_function_after,
    "insert_function_before": _op_insert_function_before,
    "delete_function": _op_delete_function,
    "update_constant": _op_update_constant,
    "add_import": _op_add_import,
    "replace_module_info": _op_replace_module_info,
}


# ---------------------------------------------------------------------------
# 后置校验：未声明改动的函数 hash 必须不变
# ---------------------------------------------------------------------------

def _verify_unchanged(
    before_hashes: Dict[str, str],
    after_source: str,
    operations: List[Dict[str, Any]],
) -> None:
    after_hashes = _snapshot_functions(after_source)

    declared_changed: set[str] = set()
    declared_added: set[str] = set()
    declared_deleted: set[str] = set()

    for op in operations:
        op_type = op["op"]
        if op_type == "replace_function":
            declared_changed.add(op["name"])
        elif op_type in ("insert_function_after", "insert_function_before"):
            # 从 code 里提取新函数名
            try:
                code_tree = ast.parse(op["code"])
                for node in code_tree.body:
                    if isinstance(node, ast.FunctionDef):
                        declared_added.add(node.name)
            except SyntaxError:
                pass
        elif op_type == "delete_function":
            declared_deleted.add(op["name"])

    errors = []

    for name, old_hash in before_hashes.items():
        if name in declared_deleted:
            continue
        if name in declared_changed:
            continue
        if name not in after_hashes:
            errors.append(f"函数 `{name}` 消失了（未在删除声明里）")
        elif after_hashes[name] != old_hash:
            errors.append(f"函数 `{name}` 的源码变了（未在改动声明里）")

    for name in after_hashes:
        if name not in before_hashes and name not in declared_added:
            errors.append(f"函数 `{name}` 是新出现的（未在新增声明里）")

    if errors:
        raise ValueError(
            "后置校验失败：有未声明的函数变化\n  - " + "\n  - ".join(errors)
        )


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def apply_changes_to_text(
    source_text: str,
    changes: Dict[str, Any],
) -> str:
    """核心 API：源文本 + changes dict -> 新文本。"""
    operations = changes.get("operations", [])
    if not operations:
        raise ValueError("changes.json 里没有 operations")

    before_hashes = _snapshot_functions(source_text)

    lines = _split_lines(source_text)
    for i, op in enumerate(operations, 1):
        op_type = op.get("op", "")
        handler = OP_DISPATCH.get(op_type)
        if handler is None:
            raise ValueError(f"操作 {i}: 不支持 op = `{op_type}`")

        try:
            lines = handler(lines, op)
        except Exception as e:
            raise ValueError(f"操作 {i} ({op_type}) 失败: {e}") from e

    result = _join_lines(lines)

    # 语法校验
    try:
        ast.parse(result)
    except SyntaxError as e:
        raise ValueError(f"合并后语法错误: {e}") from e

    # 后置校验
    _verify_unchanged(before_hashes, result, operations)

    return result


def apply_changes_file(
    source_path: Path,
    changes_path: Path,
    output_path: Optional[Path] = None,
) -> Path:
    """文件级 API。"""
    source_text, is_crlf = _read_source(source_path)
    with open(changes_path, "r", encoding="utf-8") as f:
        changes = json.load(f)

    target = changes.get("target", "")
    # 2026-12-01 最小修正（用户批准）：apply_staging 声明支持 common/xxx.py
    # 这类子目录 target，但原校验用全路径与文件名比对，子目录模块永远
    # 被拦。改为按文件名（basename）比对——安全语义不变：声明目标仍必须
    # 与实际源文件同名，只是允许带目录前缀。
    if target and Path(target.replace("\\", "/")).name != source_path.name:
        raise ValueError(
            f"changes.json 的 target=`{target}` 与源文件 `{source_path.name}` 不一致"
        )

    new_text = apply_changes_to_text(source_text, changes)

    if output_path is None:
        output_path = source_path

    _write_source(output_path, new_text, is_crlf)

    try:
        py_compile.compile(str(output_path), doraise=True)
    except py_compile.PyCompileError as e:
        raise ValueError(f"生成文件编译失败: {e}") from e

    return output_path


def main() -> int:
    import argparse
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="增量合并器")
    parser.add_argument("--source", required=True, help="源 .py 文件")
    parser.add_argument("--changes", required=True, help="changes.json")
    parser.add_argument("--output", default=None, help="输出路径，默认覆盖 source")
    args = parser.parse_args()

    source = Path(args.source).resolve()
    changes = Path(args.changes).resolve()
    output = Path(args.output).resolve() if args.output else None

    if not source.exists():
        print(f"[错误] 源文件不存在: {source}")
        return 1
    if not changes.exists():
        print(f"[错误] changes 不存在: {changes}")
        return 1

    print(f"[合并] 源: {source.name}")
    print(f"[合并] 声明: {changes.name}")

    try:
        out = apply_changes_file(source, changes, output)
        print(f"[OK] 输出: {out}")
        return 0
    except Exception as e:
        print(f"[失败] {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())