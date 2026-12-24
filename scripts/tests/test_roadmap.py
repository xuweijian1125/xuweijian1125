"""方案进度表的回归测试。

核心要求（用户提出）：方案与计划不能过几个月被遗忘，
要能在每次体检延续迭代。

锁住的关键设计：
- 门槛与当前值必须自动算，不手写数字（否则自己变成失真文档）
- 完成判定靠代码事实（函数存在/列产出/数据达门槛），不靠声明
- 意图与进度分离，意图不被代码变更推翻
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_CACHE: dict = {}


def _rm():
    if "m" not in _CACHE:
        import importlib.util as ilu
        import sys
        p = _ROOT / "code" / "roadmap.py"
        spec = ilu.spec_from_file_location("_rm_test", p)
        m = ilu.module_from_spec(spec)
        sys.modules["_rm_test"] = m
        spec.loader.exec_module(m)
        _CACHE["m"] = m
    return _CACHE["m"]


# ---------- 自动核算，不手写 ----------

def test_thresholds_read_from_config():
    """门槛必须来自 settings.json，改配置后进度表自动跟随。"""
    m = _rm()
    src = Path(m.__file__).read_text(encoding="utf-8")
    for key in ("min_sample", "min_days_for_group",
                "min_days_for_regression", "min_days_for_walkforward"):
        assert key in src, f"应从配置读 {key}"
    # 不得把这些门槛写成字面量常量
    assert not re.search(r"=\s*60\s*#.*min_sample", src)


def test_days_computed_from_data():
    """交易日数必须从实际产物算，不写死。"""
    m = _rm()
    got = m._trading_days(_ROOT)
    import pandas as pd
    p = _ROOT / "data/features/features_history.parquet"
    if not p.exists():
        pytest.skip("无数据")
    expect = int(pd.read_parquet(p, columns=["date"])["date"].nunique())
    assert got == expect


def test_done_uses_code_facts_not_strings():
    """完成判定用 AST 查函数，不用字符串包含。

    本项目曾因字符串包含误报 far_gex_share_v2 已实现。
    """
    m = _rm()
    src = Path(m.__file__).read_text(encoding="utf-8")
    assert "ast.parse" in src, "须用 AST 判定"
    # _func_exists 不得用 in 判断源码文本
    i = src.find("def _func_exists")
    seg = src[i:i + 700]
    assert "FunctionDef" in seg
    assert "in p.read_text" not in seg


def test_func_exists_detects_real_function(tmp_path):
    m = _rm()
    code = tmp_path / "releases" / "vX" / "code"
    code.mkdir(parents=True)
    (tmp_path / "releases" / "current.txt").write_text("vX", encoding="utf-8")
    (code / "m.py").write_text(
        '"""doc 提到 fake_fn"""\ndef real_fn():\n    pass\n', encoding="utf-8")
    assert m._func_exists(tmp_path, "m.py", "real_fn") is True
    assert m._func_exists(tmp_path, "m.py", "fake_fn") is False, \
        "docstring 提到不算实现"


# ---------- 内容完整性 ----------

def test_roadmap_has_required_sections():
    m = _rm()
    txt = m.build_roadmap(_ROOT)
    for sec in ("已达成", "未达成", "设计意图存档", "读本表的注意事项"):
        assert sec in txt, f"缺章节 {sec}"


def test_roadmap_covers_all_phases():
    """必须覆盖已完成、等数据、未实现、阻塞四类，不能只列待办。"""
    m = _rm()
    items = m._items(_ROOT)
    phases = {x["phase"] for x in items}
    assert "阶段一" in phases
    assert "阻塞" in phases, "无数据源的阻塞项须单列，不能混进等天数"
    assert any(x["done"] for x in items), "应有已达成项"
    assert any(not x["done"] for x in items), "应有未达成项"


def test_every_item_has_intent_and_gate():
    m = _rm()
    for x in m._items(_ROOT):
        assert x["intent"].strip(), f"{x['id']} 缺意图说明"
        assert x["gate"].strip(), f"{x['id']} 缺门槛"
        assert "now" in x


def test_true_liquidation_metric_marked_blocked():
    """真强平判据（M7）必须标阻塞，不能写成等天数能解决。

    v0.1.2 起 M6/M7 拆开：M6 是已接入的去杠杆替代观测量，
    M7 才是维持担保比例——该指标自2023-02-20停止披露，永久不可得。
    """
    m = _rm()
    x = next(i for i in m._items(_ROOT) if i["id"] == "M7")
    assert x["phase"] == "阻塞"
    assert "披露" in x["gate"]
    assert x["done"] is False, "无数据源不得报已完成"


def test_deleverage_not_impersonating_liquidation():
    """替代量与真判据必须是两条，不得合并成一条报已完成。"""
    m = _rm()
    items = m._items(_ROOT)
    m6 = next(i for i in items if i["id"] == "M6")
    m7 = next(i for i in items if i["id"] == "M7")
    assert "去杠杆" in m6["name"]
    assert "强平" in m7["name"]
    assert m6["phase"] != m7["phase"], "两者状态不同，不能混为一谈"


def test_svar_gate_is_regime_count_not_days():
    """M5 门槛必须是最稀有状态观测数，不是总天数。

    v0.2.79（用户指出的第2条）：原 now 写「最稀有状态累计观测=0
    （buffer=229 amplify=5 ...）」，但四个状态都出现了、最少是5，
    与「=0」自相矛盾（0 是"含未出现状态"口径）。现区分两个口径：
    已出现状态的最小值 vs 从未出现的状态名单。
    """
    m = _rm()
    x = next(i for i in m._items(_ROOT) if i["id"] == "M5")
    assert "状态" in x["gate"]
    assert "观测" in x["gate"]
    assert "最稀有已出现状态" in x["now"], "须明确是「已出现」状态的最小值"
    # 不得再出现「最稀有状态累计观测=0」这种与括号数据打架的写法
    assert "累计观测=0" not in x["now"]
    # 若括号里有状态计数，最小值必须与「最稀有已出现状态」一致
    import re
    nums = [int(v) for v in re.findall(r"=\s*(\d+)", x["now"].split("（")[-1]
                                       if "（" in x["now"] else "")]
    if nums:
        assert int(re.search(r"最稀有已出现状态=(\d+)", x["now"]).group(1)) == min(nums), \
            "最稀有已出现状态必须等于括号中各状态计数的最小值"


def test_svar_gate_lists_absent_states_explicitly():
    """从未出现的状态必须列出名字，不能含糊写 0。"""
    m = _rm()
    x = next(i for i in m._items(_ROOT) if i["id"] == "M5")
    assert ("从未出现" in x["now"]) or ("全部状态均出现过" in x["now"]), \
        "须明示是否有从未出现的状态"


def test_regime_count_accumulates_history_not_single_day():
    """状态观测数必须累计全部历史天数，不能只看最新一天。

    实测 bug：11-13 单日无 amplify，旧口径报 0；但六天累计有 3 次。
    SVAR 准入要的是历史累计，单日口径会把"今天没有"误判成"从来没有"。
    """
    m = _rm()
    c = m._regime_counts_all(_ROOT)
    assert c is not None, "应能读到历史状态计数"
    # c 是 标的×状态，按状态汇总须 axis=0（跨标的求和）
    total = c.sum(axis=0)
    # 六天数据里 amplify/resonance 确有出现，累计必须 >0
    assert int(total.get("amplify", 0)) > 0, "amplify 历史累计不应为 0"
    assert int(total.get("resonance", 0)) > 0, "resonance 历史累计不应为 0"
    # 展示文本须含分状态明细，让稀有具体可见
    x = next(i for i in m._items(_ROOT) if i["id"] == "M5")
    assert "amplify=" in x["now"] and "resonance=" in x["now"]


def test_homogeneity_gate_is_309():
    """M4 依赖链 60滚动+250分位=309，不是310。"""
    m = _rm()
    x = next(i for i in m._items(_ROOT) if i["id"] == "M4")
    assert "309" in x["gate"]


def test_distinguishes_doable_vs_reliable():
    """必须提醒 usable≠reliable、命中率需≥20条。"""
    m = _rm()
    txt = m.build_roadmap(_ROOT)
    assert "usable_for_group" in txt
    assert "20" in txt


# ---------- 快照与刷新 ----------

def test_snapshot_is_machine_readable():
    m = _rm()
    sn = m.snapshot(_ROOT)
    assert "items" in sn and "trading_days" in sn
    json.dumps(sn, ensure_ascii=False)  # 可序列化
    for x in sn["items"]:
        assert set(x) >= {"id", "name", "phase", "done", "now"}
        assert isinstance(x["done"], bool)


def test_health_report_includes_roadmap(script_loader, tmp_path):
    """体检报告必须含进度表章节。"""
    mod = script_loader("run_checks.py")
    mod.PROJECT_ROOT = _ROOT
    mod.WORKSPACE_DIR = tmp_path / "工作区"
    mod.REPORT_FILE = mod.WORKSPACE_DIR / "10_体检报告.md"
    from datetime import datetime
    p = mod.write_report([("x", True, "ok")], {}, datetime.now(), 0)
    txt = p.read_text(encoding="utf-8")
    assert "## 方案进度表" in txt


def test_health_writes_standalone_roadmap(script_loader, tmp_path):
    """必须另写独立进度表文件与快照，便于日常只看进度。"""
    mod = script_loader("run_checks.py")
    mod.PROJECT_ROOT = _ROOT
    mod.WORKSPACE_DIR = tmp_path / "工作区"
    mod.REPORT_FILE = mod.WORKSPACE_DIR / "10_体检报告.md"
    from datetime import datetime
    mod.write_report([("x", True, "ok")], {}, datetime.now(), 0)
    assert (tmp_path / "工作区" / "11_方案进度表.md").exists()
    assert (_ROOT / "data" / "roadmap_snapshot.json").exists()


def test_roadmap_failure_degrades(script_loader, tmp_path, monkeypatch):
    """进度表生成失败只降级，不得让体检写不出报告。"""
    mod = script_loader("run_checks.py")
    mod.PROJECT_ROOT = tmp_path / "no_such_root"
    mod.WORKSPACE_DIR = tmp_path / "工作区"
    mod.REPORT_FILE = mod.WORKSPACE_DIR / "10_体检报告.md"
    import sys as _sys
    _sys.path.insert(0, str(Path(mod.__file__).parent))
    import roadmap
    def boom(_r):
        raise RuntimeError("模拟失败")
    monkeypatch.setattr(roadmap, "build_roadmap", boom)
    from datetime import datetime
    p = mod.write_report([("x", True, "ok")], {}, datetime.now(), 0)
    txt = p.read_text(encoding="utf-8")
    assert "未能生成进度表" in txt
    assert "全部通过" in txt


# ---------- update_map glob 修复 ----------

def test_update_map_includes_letter_suffix():
    """glob 须能收录 05b 这类带字母后缀的脚本。"""
    p = _ROOT / "code" / "update_map.py"
    src = p.read_text(encoding="utf-8")
    assert "[0-9][0-9]*_*.py" in src, "glob 未与 run_all 对齐"
    assert "import re" in src, "新增正则须导入"


def test_update_map_actually_finds_05b():
    import importlib.util as ilu
    import sys
    spec = ilu.spec_from_file_location("_um_test", _ROOT / "code" / "update_map.py")
    m = ilu.module_from_spec(spec)
    sys.modules["_um_test"] = m
    spec.loader.exec_module(m)
    mods = m.load_all_module_info()
    names = [x.get("_file", "") for x in mods]
    assert any("05b" in n for n in names), f"仍未收录05b: {names}"