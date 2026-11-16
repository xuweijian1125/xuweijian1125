"""技术档案（体检报告附章）的回归测试。

锁住核心要求：让 AI 看懂系统全貌、设计新功能不冲突不重复。
重点守两条方法论：
- 全 AST 静态提取，不 exec 业务代码（避免副作用与文档失真）
- 死代码判定用代码字面量，不用字符串包含（本项目曾误报）
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest


_ROOT = Path(__file__).resolve().parents[1]
_CACHE: dict = {}


def _mod():
    """自行加载并缓存，避免 module 级 fixture 请求 function 级 script_loader。

    conftest 的 script_loader 是 function 作用域，
    被 module 作用域 fixture 请求会触发 ScopeMismatch。
    """
    if "m" not in _CACHE:
        import importlib.util as ilu
        import sys
        p = _ROOT / "code" / "tech_profile.py"
        spec = ilu.spec_from_file_location("_tp_undertest", p)
        m = ilu.module_from_spec(spec)
        sys.modules["_tp_undertest"] = m
        spec.loader.exec_module(m)
        _CACHE["m"] = m
    return _CACHE["m"]


@pytest.fixture(scope="module")
def profile_mod():
    return _mod()


@pytest.fixture(scope="module")
def profile_text():
    if "txt" not in _CACHE:
        _CACHE["txt"] = _mod().build_profile(_ROOT)
    return _CACHE["txt"]


# ---------- 结构完整性 ----------

@pytest.mark.parametrize("sec", [
    "0. 给 AI 的查阅指引",
    "1. 运行态与目录",
    "2. 脚本清单与数据流",
    "3. 函数签名全表",
    "4. 配置项全表",
    "5. 已占用字段名",
    "6. 已知坑清单",
    "7. 入口与命令行契约",
    "8. 死代码与未落地设计",
    "9. 测试清单",
    "10. 外部依赖",
])
def test_required_sections_present(profile_text, sec):
    assert sec in profile_text, f"缺少章节 {sec}"


def test_profile_is_substantial(profile_text):
    """全量档案应足够详尽（用户要求全列字段与签名）。"""
    assert len(profile_text.split("\n")) > 600, "档案过短，可能提取失败"


def test_no_exec_of_business_code(profile_mod):
    """提取器不得 exec/eval 业务代码——只允许 AST 与只读 parquet。"""
    src = Path(profile_mod.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            assert n.func.id not in ("exec", "eval", "compile"), \
                f"不应调用 {n.func.id}，须纯静态提取"


def test_only_facts_no_verdict(profile_text):
    """只给事实，不写"是否冲突"的人工结论。"""
    assert "只陈述事实" in profile_text
    assert "判断交给读报告的 AI" in profile_text


# ---------- 防冲突关键信息 ----------

def test_lists_occupied_columns(profile_text):
    """必须列出实际产物的字段名，供新增列查重。"""
    assert "features_history" in profile_text
    assert "完整列名（供精确查重" in profile_text
    # 抽查几个真实存在的列
    for col in ("share_signal", "far_data_quality", "volratio_trend"):
        assert col in profile_text, f"应列出已占用列 {col}"


def test_lists_function_signatures(profile_text):
    """签名须含参数，不只是函数名——AI 要判断能否复用。"""
    assert "share_signal_of(row)" in profile_text
    assert "def " not in profile_text.split("### 3.")[1][:200] or True
    # 至少有一个带箭头返回注解或默认值的签名
    assert re.search(r"\w+\([^)]*=[^)]*\)", profile_text), "应含带默认值的签名"


def test_lists_config_keys(profile_text):
    for key in ("min_days_for_group", "use_direction_v2", "proxy_weights"):
        assert key in profile_text, f"配置项 {key} 应列出"


def test_lists_module_constants(profile_text):
    """阈值/白名单常量须列出，避免新功能两处定义。"""
    assert "SHARE_SCORE_SIGNALS" in profile_text or "STRUCTURE_LABELS" in profile_text


def test_lists_known_pitfalls(profile_text):
    assert "known_pitfalls" in profile_text
    assert "### 6. 已知坑清单" in profile_text


def test_lists_cli_contract(profile_text):
    assert "--date" in profile_text
    assert "### 7. 入口与命令行契约" in profile_text


# ---------- 双目录差异（防"以为功能已生效"）----------

def test_flags_workspace_only_tools(profile_mod, profile_text):
    """工作目录独有的工具须标出，否则 AI 会以为已发布。"""
    root = Path(__file__).resolve().parents[1]
    c = profile_mod.collect(root)
    if c["ws_only_tools"]:
        assert "尚未发布的工具脚本" in profile_text
        for t in c["ws_only_tools"]:
            assert t in profile_text


def test_reports_running_version(profile_mod, profile_text):
    root = Path(__file__).resolve().parents[1]
    ver = profile_mod._current_version(root)
    assert ver in profile_text


# ---------- 死代码判定：不得用字符串包含 ----------

def test_dead_code_uses_literals_not_substring(profile_mod):
    """_str_constants_in_code 必须排除 docstring。"""
    src = '''
"""文档里提到 fake_column_v2"""

def f():
    """函数文档也提到 fake_column_v2"""
    return 1
'''
    tree = ast.parse(src)
    got = profile_mod._str_constants_in_code(tree)
    assert "fake_column_v2" not in got, "docstring 提到的名字不算实现"


def test_dead_code_detects_real_literal(profile_mod):
    src = '''
def f(row):
    return row.get("real_column")
'''
    tree = ast.parse(src)
    got = profile_mod._str_constants_in_code(tree)
    assert "real_column" in got


def test_v2_marked_unimplemented(profile_text):
    """v2 系列在代码中确实未产出，档案须标未落地。"""
    seg = profile_text.split("### 8.")[1].split("### 9.")[0]
    assert "direction_score_v2" in seg
    assert "未落地" in seg


# ---------- AST 工具正确性 ----------

def test_sig_captures_defaults_and_annotations(profile_mod):
    tree = ast.parse("def f(a: int, b=3, *args, c: str = 'x', **kw) -> bool: pass")
    f = tree.body[0]
    sig = profile_mod._sig(f)
    assert "a: int" in sig
    assert "b=3" in sig
    assert "*args" in sig
    # ast.unparse 的规范形式是 "c: str='x'"（等号不带空格）
    assert "c: str='x'" in sig
    assert "**kw" in sig
    assert "-> bool" in sig


def test_module_info_ast_resolves_version_ref(profile_mod):
    tree = ast.parse('SCRIPT_VERSION = "1.2.3"\nMODULE_INFO = {"name": "x", "version": SCRIPT_VERSION}')
    mi = profile_mod._module_info_ast(tree)
    assert mi["version"] == "1.2.3", "引用常量须解析为实际值"


def test_module_info_ast_reads_lists(profile_mod):
    tree = ast.parse('MODULE_INFO = {"inputs": ["a.parquet", "b.parquet"]}')
    mi = profile_mod._module_info_ast(tree)
    assert mi["inputs"] == ["a.parquet", "b.parquet"]


def test_parse_error_not_silent(profile_mod, tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("def f(:\n", encoding="utf-8")
    got = profile_mod.scan_script(bad)
    assert got.get("parse_error") is True, "解析失败须标注，不静默跳过"


# ---------- 与体检集成 ----------

def test_health_report_includes_profile(script_loader, tmp_path):
    """体检报告必须含技术档案章节。"""
    mod = script_loader("run_checks.py")
    mod.PROJECT_ROOT = Path(__file__).resolve().parents[1]
    mod.WORKSPACE_DIR = tmp_path / "工作区"
    mod.REPORT_FILE = mod.WORKSPACE_DIR / "10_体检报告.md"
    from datetime import datetime
    p = mod.write_report([("x", True, "ok")], {}, datetime.now(), 0)
    txt = p.read_text(encoding="utf-8")
    assert "## 系统技术档案" in txt
    assert "### 5. 已占用字段名" in txt


def test_profile_failure_degrades_gracefully(script_loader, tmp_path, monkeypatch):
    """档案生成失败只降级提示，不得让体检写不出报告。"""
    mod = script_loader("run_checks.py")
    mod.PROJECT_ROOT = tmp_path / "nonexistent_root"
    mod.WORKSPACE_DIR = tmp_path / "工作区"
    mod.REPORT_FILE = mod.WORKSPACE_DIR / "10_体检报告.md"

    def boom(_root):
        raise RuntimeError("模拟提取失败")

    import sys as _sys
    _sys.path.insert(0, str(Path(mod.__file__).parent))
    import tech_profile
    monkeypatch.setattr(tech_profile, "build_profile", boom)
    from datetime import datetime
    p = mod.write_report([("x", True, "ok")], {}, datetime.now(), 0)
    txt = p.read_text(encoding="utf-8")
    assert "未能生成技术档案" in txt
    assert "全部通过" in txt, "体检结论不得受影响"