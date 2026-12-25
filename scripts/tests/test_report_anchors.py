"""守护测试：日报锚点不腐烂 + 版本选择/模块解析的单一真相源。

2026-12-25 三个「校验器自身不可信」缺陷的防复发锁：

P0-1  postflight_check._find_target_version 用 max(≠current) 选版本。
      current 已是最高版时它会选中**更旧**的版本，于是「验证通过」校验的
      其实是旧代码。实测 current=v0.3.47 时它选中 v0.3.46 并报绿灯。
P0-2  preflight_check._load_module_info 用 exec 编译执行目标模块。
      「只读预检」会真实触发导入期副作用：06_report.py 顶层调
      get_latest_reports_dir() → paths._ensure_dir → mkdir。
P0-3  capture_baseline.REPORT_ANCHORS 腐烂 2 条（B区标题已扩写、
      「天气解读」v0.5.0 已删除），而 _extract_anchors 用列表推导
      **静默丢弃**缺失锚点 ⇒ 基线从 10 条缩到 8 条而全链照常绿。
      tests/ 对 REPORT_ANCHORS/_extract_anchors 零引用，这是腐烂数月
      无人察觉的机制性原因。

★锁的是稳定不变量，不锁真实日报内容（会随数据日变化）。
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
CODE_DIR = SCRIPTS_DIR / "code"
COMMON_DIR = CODE_DIR / "common"

if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from auto_version import (  # noqa: E402
    find_pending_release,
    load_module_info_static,
    parse_release_name,
)


# ---------------------------------------------------------------------------
# 夹具与工具
# ---------------------------------------------------------------------------

@pytest.fixture
def cb(script_loader):
    """capture_baseline 模块（顶层只有常量与 import，加载无副作用）。

    作用域必须是 function：conftest 的 script_loader 是 function-scoped，
    module-scoped 夹具请求它会触发 ScopeMismatch。
    """
    return script_loader("capture_baseline.py")


@pytest.fixture(scope="module")
def anchor_sources() -> dict[str, str]:
    """锚点应能在其中找到的源码文本池：06_report + common/*.py。

    日报正文由这些脚本拼接产出，锚点字面量必在其中之一。
    """
    pool: dict[str, str] = {}
    report = CODE_DIR / "06_report.py"
    assert report.exists(), f"缺少 {report}"
    pool[report.name] = report.read_text(encoding="utf-8")
    for p in sorted(COMMON_DIR.glob("*.py")):
        pool[p.name] = p.read_text(encoding="utf-8")
    return pool


def _read_source(path: Path) -> str:
    """读源码文本。

    ★必须用 utf-8-sig：本仓库存在带 BOM 的 .py（实测 capture_baseline.py、
    export_structure.py）。用 utf-8 读会把 BOM 留在首字符，ast.parse 直接抛
    「invalid non-printable character U+FEFF」，导致 AST 类断言全部炸掉。
    """
    return path.read_text(encoding="utf-8-sig")


def _top_level_func_names(path: Path) -> set[str]:
    """只取顶层函数名（不深入嵌套函数）。"""
    tree = ast.parse(_read_source(path))
    return {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}


def _find_exec_calls(path: Path) -> list[int]:
    """返回源码中所有 exec(...) 调用的行号。"""
    tree = ast.parse(_read_source(path))
    hits = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if isinstance(fn, ast.Name) and fn.id == "exec":
            hits.append(node.lineno)
        elif isinstance(fn, ast.Attribute) and fn.attr == "exec":
            hits.append(node.lineno)
    return hits


# ---------------------------------------------------------------------------
# P0-3：锚点清单本身
# ---------------------------------------------------------------------------

def test_anchors_all_exist_in_source(cb, anchor_sources):
    """★核心防线：每条锚点都能在报告源码里找到字面量。

    源码改了标题而锚点没同步 ⇒ 本测试红。这正是「腐烂数月无人察觉」的解药：
    此前唯一的校验是 _extract_anchors 的静默过滤，它会把腐烂项直接吞掉。
    """
    blob = "\n".join(anchor_sources.values())
    missing = [a for a in cb.REPORT_ANCHORS if a not in blob]
    assert not missing, (
        f"以下锚点在 06_report.py / common/*.py 源码中已找不到，"
        f"说明清单已腐烂：{missing}\n"
        f"→ 若属有意重构请同步更新 capture_baseline.REPORT_ANCHORS"
    )


def test_anchors_no_duplicate_or_empty(cb):
    assert len(cb.REPORT_ANCHORS) == len(set(cb.REPORT_ANCHORS)), "锚点清单有重复项"
    for a in cb.REPORT_ANCHORS:
        assert isinstance(a, str) and a.strip(), f"锚点不得为空串或非字符串：{a!r}"


def test_deleted_anchor_must_not_revive(cb):
    """「天气解读」v0.5.0 已删除（纯复述层），不得复活。"""
    assert "**天气解读**" not in cb.REPORT_ANCHORS


def test_conditional_anchors_excluded(cb):
    """条件性渲染的串不得进锚点集，否则某天数据为空就永久误报。

    - "**代理传导（未验证）**"：06_report.py 在 `if pd.notna(proxy_n) and proxy_n > 0` 内
    - "## 结构标签汇总"：`if df.empty: return` 那一支不 append
    """
    assert "**代理传导（未验证）**" not in cb.REPORT_ANCHORS
    assert "## 结构标签汇总" not in cb.REPORT_ANCHORS


def test_anchor_count_is_the_audited_set(cb):
    """锁 2026-12-25 逐条核实过的清单规模：11 条。

    规模变化必须是有意识的决定（新增骨架章节 / 有意删除），
    不能是静默缩水。此前 10 条清单被静默过滤成 8 条而无人察觉。
    """
    assert len(cb.REPORT_ANCHORS) == 11, (
        f"锚点清单规模从 11 变成 {len(cb.REPORT_ANCHORS)}，"
        f"请确认是有意的结构调整并同步本测试"
    )


def test_extract_anchors_warns_on_missing(cb, capsys):
    """缺失锚点必须打印告警（P0-3 的直接修复点）。"""
    fake = "## A区：有自身期权的标的\n一些正文\n## 附录：术语速查\n"
    got = cb._extract_anchors(fake)
    out = capsys.readouterr().out
    assert "[警告]" in out, "锚点缺失时必须告警，不得静默丢弃"
    assert "## 附录：背离模式说明" in out, "告警里要点名具体缺了哪条"
    # 返回值只含在场项：基线若收录不存在的锚点，postflight 必然永久红灯
    assert got == ["## A区：有自身期权的标的", "## 附录：术语速查"]


def test_extract_anchors_silent_when_all_present(cb, capsys):
    fake = "\n".join(cb.REPORT_ANCHORS)
    got = cb._extract_anchors(fake)
    out = capsys.readouterr().out
    assert got == list(cb.REPORT_ANCHORS)
    assert "[警告]" not in out, "全部在场时不应告警"


# ---------------------------------------------------------------------------
# P0-1：版本选择的单一真相源
# ---------------------------------------------------------------------------

def test_parse_release_name_handles_v_prefix():
    """★_ver_tuple 直接吃 "v0.3.47" 会因 int("v0") 失败退化成 (0,)。"""
    assert parse_release_name("v0.3.47") == (0, 3, 47)
    assert parse_release_name("v0.3.9") < parse_release_name("v0.3.10"), \
        "版本号比较必须按数值而非字典序（否则 v0.3.10 < v0.3.9）"


def _make_releases(tmp_path: Path, names: list[str]) -> Path:
    d = tmp_path / "releases"
    d.mkdir()
    for n in names:
        (d / n / "code").mkdir(parents=True)
    return d


def test_pending_release_picks_smallest_higher(tmp_path):
    d = _make_releases(tmp_path, ["v0.3.8", "v0.3.9", "v0.3.10"])
    assert find_pending_release(d, "v0.3.9") == "v0.3.10"


def test_pending_release_never_falls_back_to_older(tmp_path):
    """★P0-1 的核心锁：current 已是最高版时必须返回 ""，绝不选旧版本。

    修复前 postflight 的 max(≠current) 在这里会返回 "v0.3.9"（更旧），
    然后对旧代码跑一遍 06_report 并报「验证通过」。
    """
    d = _make_releases(tmp_path, ["v0.3.8", "v0.3.9", "v0.3.10"])
    assert find_pending_release(d, "v0.3.10") == ""


def test_pending_release_edge_cases(tmp_path):
    d = _make_releases(tmp_path, ["v0.3.8"])
    assert find_pending_release(d, "") == ""
    assert find_pending_release(tmp_path / "not_exist", "v0.3.8") == ""
    assert find_pending_release(d, "v0.3.8") == "", "只剩自己时无待验证版本"


@pytest.mark.parametrize("script_name", ["preflight_check.py", "postflight_check.py"])
def test_both_checkers_use_shared_finder(script_name):
    """preflight 与 postflight 必须共用同一个版本选择实现。

    两处各写一份正是口径漂移的根因；本测试锁住「不得再各自定义」。
    """
    src = (CODE_DIR / script_name).read_text(encoding="utf-8")
    assert "find_pending_release" in src, f"{script_name} 未使用共享的版本选择函数"
    names = _top_level_func_names(CODE_DIR / script_name)
    assert "_parse_version" not in names, (
        f"{script_name} 又定义了自己的 _parse_version —— 版本解析口径会再次分叉"
    )


@pytest.mark.parametrize("script_name", ["preflight_check.py", "postflight_check.py"])
def test_checker_finder_delegates(script_name, tmp_path, monkeypatch):
    """两个校验器的 _find_target_version 必须走共享实现（端到端行为一致）。"""
    import importlib.util

    path = CODE_DIR / script_name
    spec = importlib.util.spec_from_file_location(f"_t_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)

    d = _make_releases(tmp_path, ["v9.0.1", "v9.0.2"])
    monkeypatch.setattr(mod, "RELEASES_DIR", d)
    monkeypatch.setattr(mod, "_read_current", lambda: "v9.0.2")
    assert mod._find_target_version() == "", \
        f"{script_name}: current 已是最高版时不得回落到旧版本"

    monkeypatch.setattr(mod, "_read_current", lambda: "v9.0.1")
    assert mod._find_target_version() == "v9.0.2"


# ---------------------------------------------------------------------------
# P0-2：预检不得 exec
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("script_name", [
    "preflight_check.py", "postflight_check.py", "capture_baseline.py",
])
def test_checker_never_execs_target_module(script_name):
    """★P0-2 的锁：校验器源码中不得出现 exec(...) 调用。

    「只读预检」执行目标模块会触发导入期副作用（06_report 顶层建目录）。
    同文件的 _load_script_version 早已因同一理由放弃 exec，此前属自相矛盾。
    """
    hits = _find_exec_calls(CODE_DIR / script_name)
    assert not hits, f"{script_name} 第 {hits} 行仍在用 exec 加载目标模块，改为静态 AST"


def test_static_module_info_reads_reference_form(tmp_path):
    """`"version": SCRIPT_VERSION` 引用形式必须能回溯到顶层常量字面量。"""
    p = tmp_path / "99_probe.py"
    p.write_text(
        'SCRIPT_VERSION = "1.2.3"\n'
        'MODULE_INFO = {\n'
        '    "name": "探针",\n'
        '    "version": SCRIPT_VERSION,\n'
        '    "outputs": ["a", "b"],\n'
        "}\n",
        encoding="utf-8",
    )
    info, keys = load_module_info_static(p)
    assert info["version"] == "1.2.3", "引用形式的 version 未回溯到常量"
    assert info["name"] == "探针"
    assert keys == ["name", "version", "outputs"], "键名有序清单应保留声明顺序"
    assert info["outputs"] == ["a", "b"], "字面量列表应进 info（key_functions/outputs 依赖此）"


def test_static_module_info_never_raises(tmp_path):
    """读不到时返回 ({}, [])，绝不抛异常（预检不得因单个坏文件中断）。"""
    assert load_module_info_static(tmp_path / "nope.py") == ({}, [])

    bad = tmp_path / "bad.py"
    bad.write_text("def (:\n", encoding="utf-8")
    assert load_module_info_static(bad) == ({}, [])

    noinfo = tmp_path / "noinfo.py"
    noinfo.write_text("X = 1\n", encoding="utf-8")
    assert load_module_info_static(noinfo) == ({}, [])


def test_static_module_info_has_no_import_side_effect(tmp_path):
    """静态解析不得执行目标模块：顶层写盘代码必须完全不被触发。"""
    marker = tmp_path / "副作用标记.txt"
    p = tmp_path / "98_sideeffect.py"
    p.write_text(
        f'from pathlib import Path\n'
        f'SCRIPT_VERSION = "0.1.0"\n'
        f'Path({str(marker)!r}).write_text("exec 跑了", encoding="utf-8")\n'
        f'MODULE_INFO = {{"name": "副作用探针", "version": SCRIPT_VERSION}}\n',
        encoding="utf-8",
    )
    info, _ = load_module_info_static(p)
    assert info["version"] == "0.1.0"
    assert not marker.exists(), "静态解析竟然执行了目标模块的顶层代码"


def test_baseline_delegates_shared_parser(cb):
    """capture_baseline 不得再自带一份 MODULE_INFO 解析实现。"""
    names = _top_level_func_names(CODE_DIR / "capture_baseline.py")
    assert "_load_module_info" not in names
    assert "_top_level_constants" not in names
    src = (CODE_DIR / "capture_baseline.py").read_text(encoding="utf-8")
    assert "load_module_info_static" in src
