"""批次2 守护测试：结构导出清单动态化 ＋ 项目根认 env ＋ 静态提取不丢列表值。

锁的是三条不变量，不锁实现细节：
  A. 纳入结构摘要/基线的脚本清单必须**动态发现**，不得再出现写死白名单
     （原 10 项漏掉 04b/04c/06b/06c/06r ⇒ 改动模板与关键函数全文对这些
      在役脚本完全空白，AI 只能盲改；capture_baseline 同类缺陷曾致预检假绿灯）。
  B. MODULE_INFO 的**字面量列表值**（key_functions / outputs / anchors_* /
     preserved_features / known_pitfalls）必须能被静态提取出来。
     旧版只取标量会把它们整体丢弃 ⇒ 03_关键函数.md 渲染成空文件，
     正是本批在修的那类「静默降级」。
  C. 工具脚本的项目根必须走统一口径（env 优先＋向上探测），从 releases/<版本>/code/
     副本运行时要回到真实根，否则会在版本副本里另写一份 SYSTEM_MAP.md 与 工作区/，
     而分叉那份永远不会被体检发现（双目录一致性只比 .py，不比 .md）。

另锁一条已收口的成果：code/ 内不得再出现「exec 整个脚本只为取 MODULE_INFO」，
那是全仓曾有的 4 处同源缺陷（preflight/postflight/export_structure/update_map）。
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
CODE_DIR = SCRIPTS_DIR / "code"

if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from auto_version import is_business_script, load_module_info_static  # noqa: E402


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _read_source(path: Path) -> str:
    """读源码文本。

    ★必须 utf-8-sig：本仓库存在带 BOM 的 .py（capture_baseline.py、
    export_structure.py），用 utf-8 读会让 ast.parse 抛
    「invalid non-printable character U+FEFF」，AST 类断言全部炸掉。
    """
    return path.read_text(encoding="utf-8-sig")


def _bound_names(path: Path) -> set[str]:
    """模块顶层绑定的所有名字：函数/类/常量/import 别名。

    ★必须含 import 别名：06_report 用 `from common.option_direction import
    get_direction_tag as _get_direction_tag` 把 common 层函数重命名后写进
    key_functions 声明。只收 def/assign 会把这些合法别名误判成「源码不存在」
    ＝断言自身口径缺陷（批次2 实测踩到：_get_direction_tag 等 4 个都是别名）。
    只取顶层，不深入嵌套函数（与批次1-P0 的 _walk_excluding_nested 同口径）。
    """
    tree = ast.parse(_read_source(path))
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                names.add(a.asname or a.name.split(".")[0])
    return names


def _strip_annotation(name: str) -> str:
    """剥离声明里的人类可读注释：`weather_commentary(已废弃,不再调用)` → `weather_commentary`。"""
    return re.split(r"[(（]", name, maxsplit=1)[0].strip()


def _business_scripts_on_disk() -> list[Path]:
    return [p for p in sorted(CODE_DIR.glob("*.py")) if is_business_script(p)]


def _make_fake_project(root: Path, release: str = "v9.9.9") -> Path:
    """造一棵假项目树，返回其中的「发布副本 code 目录」。

    结构：root/code/、root/releases/current.txt、root/releases/<release>/code/
    判据双条件（code/ + releases/current.txt）只有 root 满足，
    副本目录及其父目录都不满足 ⇒ 向上探测应回到 root。
    """
    (root / "code").mkdir(parents=True)
    releases = root / "releases"
    releases.mkdir()
    (releases / "current.txt").write_text(release, encoding="utf-8")
    copy_code = releases / release / "code"
    copy_code.mkdir(parents=True)
    return copy_code


@pytest.fixture
def paths_mod(monkeypatch):
    """common.paths 模块，并保证 OPTION_PROJECT_ROOT 不泄漏进被测调用。"""
    monkeypatch.delenv("OPTION_PROJECT_ROOT", raising=False)
    import common.paths as p
    return p


# ---------------------------------------------------------------------------
# A 组：清单必须动态发现
# ---------------------------------------------------------------------------

def test_export_structure_has_no_hardcoded_whitelist():
    """export_structure 不得再声明写死的 BUSINESS_SCRIPTS 白名单。"""
    src = _read_source(CODE_DIR / "export_structure.py")
    assert not re.search(r"^BUSINESS_SCRIPTS\s*=", src, re.M), (
        "export_structure.py 又出现了写死的 BUSINESS_SCRIPTS 白名单，"
        "新增业务脚本会静默漏出结构摘要与改动模板"
    )
    assert "_discover_scripts" in src, "应改为动态发现函数"


def test_capture_baseline_has_no_hardcoded_whitelist():
    """capture_baseline 同样不得回退到写死白名单（批次1-P0 的教训）。"""
    src = _read_source(CODE_DIR / "capture_baseline.py")
    assert not re.search(r"^BUSINESS_SCRIPTS\s*=", src, re.M)
    assert "_discover_scripts" in src


def test_both_consumers_share_single_source_of_judgment():
    """两个消费方必须委托同一判据 auto_version.is_business_script，不得各自复制正则。"""
    for name in ("export_structure.py", "capture_baseline.py"):
        src = _read_source(CODE_DIR / name)
        assert "is_business_script" in src, f"{name} 未委托 auto_version 的业务脚本判据"
        assert not re.search(r"\\d\\d\[a-z\]\?", src), (
            f"{name} 内出现自己复制的一份业务脚本正则，判据不再是单一真相源"
        )


def test_discover_scripts_covers_every_business_script(script_loader):
    """动态发现的结果必须覆盖 code/ 下全部业务脚本（核心不变量）。"""
    mod = script_loader("export_structure.py")
    found = set(mod._discover_scripts(CODE_DIR))
    expected = {p.name for p in _business_scripts_on_disk()}
    missing = expected - found
    assert not missing, f"以下在役业务脚本未纳入结构摘要: {sorted(missing)}"


def test_discover_scripts_is_not_stale_on_new_script(script_loader, tmp_path):
    """新造一个业务脚本，动态发现必须自动收进来（证明不再漂移）。"""
    mod = script_loader("export_structure.py")
    fake_code = tmp_path / "code"
    fake_code.mkdir()
    (fake_code / "99z_brand_new_signal.py").write_text(
        'SCRIPT_VERSION = "0.1.0"\n', encoding="utf-8"
    )
    (fake_code / "not_a_business_script.py").write_text("X = 1\n", encoding="utf-8")
    found = mod._discover_scripts(fake_code)
    assert "99z_brand_new_signal.py" in found, "新增业务脚本未被自动发现"
    assert "not_a_business_script.py" not in found, "非业务脚本不该被收进来"


def test_discover_scripts_includes_versioned_extras(script_loader):
    """两个无数字前缀但参与版本管理的脚本必须在清单里。"""
    mod = script_loader("export_structure.py")
    found = mod._discover_scripts(CODE_DIR)
    for extra in ("run_all.py", "update_map.py"):
        assert extra in found, f"{extra} 未纳入（_VERSIONED_EXTRA_SCRIPTS 失效）"


def test_previously_missed_scripts_are_covered(script_loader):
    """回归锁：批次2 之前漏掉的 5 个在役脚本必须进结构摘要。

    逐个加 exists() 前置，脚本改名后本用例自动跳过而不是假失败。
    """
    mod = script_loader("export_structure.py")
    found = set(mod._discover_scripts(CODE_DIR))
    for name in (
        "04b_long_history_percentile.py",
        "04c_long_history_pcr.py",
        "06b_b2b_report.py",
        "06c_betting_card.py",
        "06r_interpret_report.py",
    ):
        if not (CODE_DIR / name).exists():
            continue
        assert name in found, f"{name} 又漏出结构摘要（批次2 修的就是这个）"


def test_discovered_names_all_exist_on_disk(script_loader):
    """清单里不得有磁盘上不存在的名字（避免摘要静默跳过）。"""
    mod = script_loader("export_structure.py")
    for name in mod._discover_scripts(CODE_DIR):
        assert (CODE_DIR / name).exists(), f"清单含不存在的脚本: {name}"


# ---------------------------------------------------------------------------
# B 组：静态提取不得丢列表值
# ---------------------------------------------------------------------------

def test_static_module_info_resolves_literal_list(tmp_path):
    p = tmp_path / "97_probe.py"
    p.write_text(
        'SCRIPT_VERSION = "1.2.3"\n'
        'MODULE_INFO = {\n'
        '    "name": "探针",\n'
        '    "version": SCRIPT_VERSION,\n'
        '    "key_functions": ["run", "_helper"],\n'
        '    "outputs": ["a.md", "b.html"],\n'
        "}\n",
        encoding="utf-8",
    )
    info, keys = load_module_info_static(p)
    assert info["key_functions"] == ["run", "_helper"], "字面量列表被丢弃＝03_关键函数.md 会渲染成空文件"
    assert info["outputs"] == ["a.md", "b.html"]
    assert info["version"] == "1.2.3"
    assert keys == ["name", "version", "key_functions", "outputs"], "键名有序清单应保留声明顺序"


def test_static_module_info_rejects_unresolvable_list(tmp_path):
    """含函数调用/推导式的列表不可静态求值 ⇒ 不进 info，且绝不 exec。"""
    marker = tmp_path / "副作用标记.txt"
    p = tmp_path / "96_probe.py"
    p.write_text(
        'from pathlib import Path\n'
        'SCRIPT_VERSION = "0.1.0"\n'
        f'Path({str(marker)!r}).write_text("exec 跑了", encoding="utf-8")\n'
        'MODULE_INFO = {\n'
        '    "version": SCRIPT_VERSION,\n'
        '    "key_functions": [str(x) for x in range(3)],\n'
        '    "outputs": ["ok.md"],\n'
        "}\n",
        encoding="utf-8",
    )
    info, _ = load_module_info_static(p)
    assert not marker.exists(), "静态解析竟然执行了目标模块的顶层代码"
    assert "key_functions" not in info, "不可静态求值的列表不该混进 info"
    assert info["outputs"] == ["ok.md"], "同一字典内可解析的列表仍应保留"


def test_every_business_script_key_functions_extractable():
    """★批次2 核心闸：每个声明了 key_functions 的业务脚本，其列表值必须能被
    静态提取为**非空**（防「提取器只取标量、把列表整体丢弃 ⇒
    03_关键函数.md 渲染成空文件」）。口径全动态，不写死脚本名。"""
    checked = 0
    empty: list[str] = []
    for p in _business_scripts_on_disk():
        info, keys = load_module_info_static(p)
        if "key_functions" not in keys:
            continue
        checked += 1
        if not info.get("key_functions"):
            empty.append(p.name)
    assert checked > 0, "没有任何业务脚本声明 key_functions，本用例已失去意义"
    assert not empty, f"以下脚本 key_functions 提取为空（列表值被丢弃）: {empty}"


# 已登记的既有声明漂移（批次2 之前就存在，属批次4「MODULE_INFO 声明说谎」同类债务）。
# ★strict 对账：本集合必须与实测缺失**完全相等**。批次4 修好 06b 后实测缺失会变
# 为空集 ≠ 本集合 ⇒ 本用例失败，提醒把对应条目删掉；出现新漂移时也应修声明/源码
# 而不是往这里加，从而让「声明与源码漂移」这件事始终被显式记账、不被静默吞掉。
KNOWN_MISSING_DECLARATIONS: dict[str, set[str]] = {
    "06b_b2b_report.py": {"_build_a_table", "_build_b_table"},
}


def test_key_function_declarations_match_source():
    """声明的 key_functions 必须能在源码里找到（顶层 def/类/常量/import 别名，
    剥离括号注释后比对）。既有漂移用 KNOWN_MISSING_DECLARATIONS 显式登记。"""
    actual_missing: dict[str, set[str]] = {}
    for p in _business_scripts_on_disk():
        info, keys = load_module_info_static(p)
        if "key_functions" not in keys:
            continue
        bound = _bound_names(p)
        miss = {n for n in info.get("key_functions", [])
                if _strip_annotation(n) not in bound}
        if miss:
            actual_missing[p.name] = miss
    assert actual_missing == KNOWN_MISSING_DECLARATIONS, (
        "key_functions 声明与源码漂移，与已登记债务不一致：\n"
        f"  实测缺失: {actual_missing}\n"
        f"  已登记:   {KNOWN_MISSING_DECLARATIONS}\n"
        "若批次4 已修好对应脚本，请把条目从 KNOWN_MISSING_DECLARATIONS 删除；"
        "若出现新漂移，请修声明或源码，不要直接往登记集合里加。"
    )


def test_update_map_consumes_list_fields_via_static_extraction(script_loader):
    """update_map 自动区依赖 anchors_*/preserved_features/key_functions 等列表字段，
    委托静态提取后这些字段必须仍拿得到（否则会渲染出空表格＝静默降级）。"""
    um = script_loader("update_map.py")
    mods = um.load_all_module_info()
    assert mods, "未扫到任何 MODULE_INFO"
    by_file = {m.get("_file"): m for m in mods}

    list_field_hits = {"inputs": 0, "outputs": 0, "key_functions": 0,
                       "preserved_features": 0, "known_pitfalls": 0}
    for m in mods:
        for field in list_field_hits:
            if m.get(field):
                list_field_hits[field] += 1
    empty = [f for f, n in list_field_hits.items() if n == 0]
    assert not empty, f"以下列表字段在全部 {len(mods)} 个模块中一个都没取到: {empty}"

    # 锚点字段是自动区「锚点清单」小节的数据源，至少要有一个脚本声明
    assert any(
        by_file[f].get("anchors_a") or by_file[f].get("anchors_global")
        for f in by_file
    ), "锚点字段全空，自动区「锚点清单」会整节消失"


# ---------------------------------------------------------------------------
# C 组：项目根认 env ＋ 向上探测
# ---------------------------------------------------------------------------

def test_get_project_root_prefers_valid_env(paths_mod, tmp_path, monkeypatch):
    root = tmp_path / "proj"
    _make_fake_project(root)
    monkeypatch.setenv("OPTION_PROJECT_ROOT", str(root))
    assert paths_mod.get_project_root() == root


def test_get_project_root_rejects_env_pointing_at_release_copy(paths_mod, tmp_path, monkeypatch):
    """env 被误设成副本根时必须纠正回真实根（不直接采信）。"""
    root = tmp_path / "proj"
    copy_code = _make_fake_project(root)
    monkeypatch.setenv("OPTION_PROJECT_ROOT", str(copy_code.parent))
    assert paths_mod.get_project_root() == root, "env 指向 releases/<版本>/ 时被误当成项目根"


def test_get_project_root_probes_upward_from_copy(paths_mod, tmp_path, monkeypatch):
    """不带 env、模块根被算成副本 code 目录时，向上探测应命中真实根。"""
    root = tmp_path / "proj"
    copy_code = _make_fake_project(root)
    monkeypatch.setattr(paths_mod, "PROJECT_ROOT", copy_code)
    assert paths_mod.get_project_root() == root


def test_get_project_root_falls_back_when_no_markers(paths_mod, tmp_path, monkeypatch):
    """到处都没有判据标记时回落模块根，且不抛异常（会被模块顶层调用）。"""
    bare = tmp_path / "bare"
    bare.mkdir()
    monkeypatch.setattr(paths_mod, "PROJECT_ROOT", bare)
    assert paths_mod.get_project_root() == bare


def test_get_project_root_never_creates_dirs(paths_mod, tmp_path, monkeypatch):
    root = tmp_path / "proj"
    _make_fake_project(root)
    monkeypatch.setattr(paths_mod, "PROJECT_ROOT", root / "releases" / "v9.9.9" / "code")
    before = sorted(p.relative_to(root) for p in root.rglob("*"))
    paths_mod.get_project_root()
    after = sorted(p.relative_to(root) for p in root.rglob("*"))
    assert before == after, "路径解析函数不得建目录（与 get_margin_dir/get_long_history_dir 同口径）"


def test_tool_scripts_delegate_project_root():
    """产出文档／证据／基线／体检的工具脚本必须委托统一口径，不得各自用
    SCRIPT_DIR.parent 当项目根（批次3 把 preflight/capture_baseline/run_checks/
    postflight 一并收口——同源缺陷「只修一半」在本项目已发生两次）。"""
    pat_bad = re.compile(r"^PROJECT_ROOT\s*=\s*SCRIPT_DIR\.parent\s*$", re.M)
    for name in ("update_map.py", "export_structure.py", "preflight_check.py",
                 "capture_baseline.py", "run_checks.py", "postflight_check.py"):
        src = _read_source(CODE_DIR / name)
        assert not pat_bad.search(src), f"{name} 又用 SCRIPT_DIR.parent 当项目根，从副本运行会写出第二份文档"
        assert "get_project_root" in src, f"{name} 未委托 common.paths.get_project_root"


def test_update_map_writes_to_real_project_root(script_loader, monkeypatch):
    """★端到端：不带 env 时 MAP_FILE 必须落在真实项目根，绝不落进 releases 副本。"""
    monkeypatch.delenv("OPTION_PROJECT_ROOT", raising=False)
    um = script_loader("update_map.py")
    assert um.MAP_FILE == SCRIPTS_DIR / "SYSTEM_MAP.md"
    assert "releases" not in um.MAP_FILE.parts, "架构文档被指向发布副本目录，会造成两份分叉"


def test_update_map_load_module_info_contract(script_loader):
    """委托后的返回契约：有效脚本→非空 dict；读不到→None（保持调用方 if info: 语义）。"""
    um = script_loader("update_map.py")
    target = next(p for p in _business_scripts_on_disk()
                  if load_module_info_static(p)[0].get("version"))
    info = um.load_module_info(target)
    assert isinstance(info, dict) and info.get("version"), f"{target.name} 未取到 version"
    assert um.load_module_info(CODE_DIR / "并不存在的脚本.py") is None


# ---------------------------------------------------------------------------
# D 组：exec 探测 MODULE_INFO 已清零
# ---------------------------------------------------------------------------

def test_no_exec_probe_for_module_info_in_code_dir():
    """code/ 顶层不得再有「exec 整个脚本只为取 MODULE_INFO」。

    这是全仓曾有的 4 处同源缺陷（preflight/postflight/export_structure/update_map），
    会触发被探测脚本的导入期副作用（实测 06_report 顶层 mkdir 真实日报目录），
    且 except 吞异常后返回空 ＝ 静默降级成「该脚本无 MODULE_INFO」。
    """
    bad = re.compile(r"exec\s*\(\s*(compile|code|source)\b")
    offenders = [p.name for p in sorted(CODE_DIR.glob("*.py")) if bad.search(_read_source(p))]
    assert not offenders, f"以下脚本仍在用 exec 探测模块信息: {offenders}"


def test_module_info_consumers_delegate_shared_parser():
    """所有消费 MODULE_INFO 的校验/导出脚本必须委托同一个静态解析器。

    批次3 补 postflight_check.py（扩围后它也要从 outputs 抽产物名）。
    run_checks.py 刻意不在列：它只调子进程跑 verify_*.py，自己不解析
    MODULE_INFO（grep load_module_info_static = 0）。
    """
    for name in ("preflight_check.py", "capture_baseline.py",
                 "export_structure.py", "update_map.py", "postflight_check.py"):
        src = _read_source(CODE_DIR / name)
        assert "load_module_info_static" in src, f"{name} 未委托 auto_version.load_module_info_static"
