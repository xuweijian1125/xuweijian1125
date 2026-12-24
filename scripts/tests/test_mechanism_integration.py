"""机制状态层融入现有体系的回归测试。

锁住用户要求：融入而非新建独立体系。
并锁住实施中实测踩到的两个坑：
- _load_structure_map 是白名单映射，新列不透传日报就读不到
- 日报实际调 _gloss 版渲染函数，改非 gloss 版无效
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[1]
_CACHE: dict = {}


def _mech():
    if "m" not in _CACHE:
        import importlib.util as ilu
        import sys
        p = _ROOT / "code" / "common" / "mechanism_state.py"
        spec = ilu.spec_from_file_location("_ms_test", p)
        m = ilu.module_from_spec(spec)
        sys.modules["_ms_test"] = m
        spec.loader.exec_module(m)
        _CACHE["m"] = m
    return _CACHE["m"]


# ---------- 融入而非独立 ----------

def test_no_standalone_mechanism_script():
    """不得为机制层新建独立脚本——用户要求融入现有体系。

    只查工作目录与**当前运行版本**：历史版本里有旧的
    08_structure_validation.py（05b 前身），与本次无关，不应误报。
    """
    bad = list((_ROOT / "code").glob("*mechanism*.py"))
    bad += list((_ROOT / "code").glob("08_*.py"))
    cur = _ROOT / "releases" / "current.txt"
    if cur.exists():
        v = cur.read_text(encoding="utf-8").strip()
        d = _ROOT / "releases" / v / "code"
        if d.is_dir():
            bad += list(d.glob("*mechanism_model*.py"))
            bad += list(d.glob("08_*.py"))
    assert not bad, f"不应存在独立机制脚本: {bad}"


def test_no_standalone_model_dir():
    """不得新建 data/model 独立目录。"""
    assert not (_ROOT / "data" / "model").exists(), "不应新建独立产物目录"


def test_mech_columns_in_structure_table():
    """mech_* 必须并入既有 structure 表，而非另立门户。"""
    p = _ROOT / "data" / "validation"
    files = sorted(p.glob("structure_2*.parquet"))
    if not files:
        pytest.skip("无结构表产物")
    df = pd.read_parquet(files[-1])
    mech = [c for c in df.columns if c.startswith("mech_")]
    assert len(mech) >= 10, f"mech_ 列数不足: {mech}"
    # 既有列必须仍在
    for c in ("structure_label", "liquid_ratio", "mechanical_flag", "share_signal"):
        assert c in df.columns


def test_backfill_order_unchanged():
    """一键补跑清单为10脚本（含06b/06r产出），不得混入08/mech机制脚本。

    v0.2.76：原为9脚本，漏了06r，补跑会缺解读报告。
    2026-12-24：因果检验能力线整体移除，清单由11减为10。
    """
    src = (_ROOT / "code" / "run_backfill.py").read_text(encoding="utf-8")
    m = re.search(r"SCRIPT_ORDER = \[(.*?)\]", src, re.S)
    order = re.findall(r'"([^"]+)"', m.group(1))
    assert len(order) == 10
    for must in ("06b_b2b_report.py", "06r_interpret_report.py"):
        assert must in order, f"补跑清单缺 {must}"
    assert not any("08" in x or "mech" in x for x in order)


# ---------- 缺失不伪造 ----------

def test_missing_vars_are_nan_not_zero():
    """无数据源的变量必须 NaN 并登记，禁止填 0。"""
    m = _mech()
    out = m.compute_mechanism_state({
        "proxy_gamma_score": 1.0, "proxy_wall_score": -0.3,
        "share_chg_5d": -0.03, "ret5": 2.0, "liquid_ratio": 0.9,
    })
    assert pd.isna(out["mech_leverage_pressure"])
    assert pd.isna(out["mech_homogeneity"])
    assert "mech_leverage_pressure" in out["mech_state_missing"]
    assert "mech_homogeneity" in out["mech_state_missing"]


def test_all_missing_returns_nan_not_zero():
    """全部分量缺失时评分必须 NaN，不得返回 0 伪造无压力。"""
    m = _mech()
    out = m.compute_mechanism_state({})
    assert pd.isna(out["mech_amplifier_score"])
    assert out["mech_regime_label"] == "unknown"
    assert out["mech_state_status"] == "insufficient_inputs"


def test_disabled_returns_status():
    m = _mech()
    out = m.compute_mechanism_state({"proxy_gamma_score": 1.0}, {"enabled": False})
    assert out["mech_state_status"] == "disabled"


def test_resonance_marked_provisional():
    """homogeneity 缺失时 resonance 只能标暂定，不得声称满足完整定义。"""
    m = _mech()
    out = m.compute_mechanism_state({
        "proxy_gamma_score": -1.0, "proxy_wall_score": -1.0,
        "share_chg_5d": -0.12, "ret5": -8.0, "liquid_ratio": 0.2,
    })
    if out["mech_regime_label"] == "resonance":
        assert out["mech_state_status"] == "homogeneity_unavailable_provisional"


# ---------- 状态计数：缺席状态不得漏判 ----------

def test_regime_counts_includes_absent():
    """从未出现的状态必须计 0，否则准入门槛会放行。"""
    m = _mech()
    df = pd.DataFrame({
        "code": ["A"] * 220,
        "mech_regime_label": ["buffer"] * 150 + ["amplify"] * 70,
    })
    c = m.regime_counts(df)
    assert list(c.columns) == m.MECH_REGIMES
    assert c.loc["A", "resonance"] == 0, "缺席状态必须为0"
    adm = m.check_regime_admission(c, min_obs=60)
    assert adm["admitted"] is False
    assert adm["rarest_min"] == 0
    assert adm["reason"] == "rarest_regime_insufficient"


def test_regime_counts_not_total_days():
    """门槛按状态计数，不是总天数——偏态下两者不等价。"""
    m = _mech()
    df = pd.DataFrame({
        "code": ["A"] * 180,
        "mech_regime_label": ["buffer"] * 150 + ["amplify"] * 25 + ["resonance"] * 5,
    })
    c = m.regime_counts(df)
    assert c.sum(axis=1).iloc[0] == 180, "总天数180"
    adm = m.check_regime_admission(c, min_obs=60)
    assert adm["admitted"] is False, "总天数够但最稀有仅5，必须拦住"


def test_regime_counts_admitted_when_all_sufficient():
    """全部状态达标才放行。

    v0.1.2 起 MECH_REGIMES 含 contested（资金面否决 buffer），
    共 4 个状态。门槛按**完整清单**判定，故必须四个都造够，
    只造 3 个会因 contested=0 被正确拦住——那是预期行为，不是 bug。
    """
    m = _mech()
    regs = list(m.MECH_REGIMES)
    df = pd.DataFrame({
        "code": ["A"] * (60 * len(regs)),
        "mech_regime_label": [r for r in regs for _ in range(60)],
    })
    adm = m.check_regime_admission(m.regime_counts(df), min_obs=60)
    assert adm["admitted"] is True


def test_new_regime_registered_in_full_list():
    """contested 必须登记进 MECH_REGIMES，否则 reindex 漏判。"""
    m = _mech()
    assert "contested" in m.MECH_REGIMES
    df = pd.DataFrame({
        "code": ["A"] * 3,
        "mech_regime_label": ["buffer", "amplify", "contested"],
    })
    c = m.regime_counts(df)
    assert "contested" in c.columns
    assert int(c["contested"].iloc[0]) == 1


# ---------- 两个实测断点 ----------

def test_structure_map_passes_mech_columns(script_loader):
    """_load_structure_map 是白名单映射，必须显式透传 mech_*。"""
    mod = script_loader("06_report.py")
    files = sorted((_ROOT / "data" / "validation").glob("structure_2*.parquet"))
    if not files:
        pytest.skip("无结构表")
    date = files[-1].stem.replace("structure_", "")
    sm = mod._load_structure_map(date)
    if not sm:
        pytest.skip("映射为空")
    any_st = next(iter(sm.values()))
    assert "mech_regime_label" in any_st, "新列未透传，日报将读不到"


def test_gloss_version_renders_mech(script_loader):
    """日报实际调 _gloss 版；只改非 gloss 版无效（实测踩过）。"""
    mod = script_loader("06_report.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    # 确认 build_a_section 调的是 gloss 版
    assert "_append_structure_line_gloss(r, structure_map, lines)" in src
    # gloss 版必须含机制后缀。截取到下一个顶层 def 为函数边界，
    # 不用固定字符窗口（函数体随版本变长会截断，实测踩过）。
    def _func_body(name):
        a = src.find("def " + name)
        b = src.find("\ndef ", a + 1)
        return src[a:b if b > 0 else len(src)]
    assert "_mech_suffix" in _func_body("_append_structure_line_gloss"), "gloss 版未接入机制状态"
    assert "_mech_proxy_suffix" in _func_body("_append_b_structure_line_gloss"), "B区 gloss 版未接入"


def test_mech_suffix_hidden_when_unavailable(script_loader):
    """未启用/模块缺失时不显示，避免误导。"""
    mod = script_loader("06_report.py")
    for status in ("disabled", "module_unavailable", "error:RuntimeError"):
        assert mod._mech_suffix({
            "mech_regime_label": "buffer", "mech_state_status": status,
            "mech_amplifier_score": 0.2, "mech_buffer_score": 0.8,
        }) == ""


def test_mech_suffix_marks_provisional(script_loader):
    mod = script_loader("06_report.py")
    s = mod._mech_suffix({
        "mech_regime_label": "resonance",
        "mech_state_status": "homogeneity_unavailable_provisional",
        "mech_amplifier_score": 0.75, "mech_buffer_score": 0.0,
    })
    assert "暂定" in s


def test_proxy_suffix_labeled_as_proxy(script_loader):
    """行业ETF机制状态必须标代理，不能让读者以为是自身的。"""
    mod = script_loader("06_report.py")
    items = [(1.0, "510300", {
        "mech_regime_label": "buffer", "mech_state_status": "ok",
        "mech_amplifier_score": 0.1, "mech_buffer_score": 1.0,
    })]

    def w(key):
        return items[0][2].get(key)

    s = mod._mech_proxy_suffix(items, w)
    assert "代理" in s


# ---------- 不破坏既有 ----------

def test_existing_labels_unchanged():
    """既有结构标签分布不得因新增列而改变。"""
    files = sorted((_ROOT / "data" / "validation").glob("structure_2*.parquet"))
    if not files:
        pytest.skip("无结构表")
    df = pd.read_parquet(files[-1])
    labs = set(df["structure_label"].unique())
    assert labs <= set(["A_forward", "B_event", "C_noise", "D_hedge",
                        "E_normal", "F_share_divergence",
                        "G_no_option", "H_out_of_scope"])


def test_module_info_registered():
    """新模块须有 MODULE_INFO，供技术档案与 update_map 提取。"""
    m = _mech()
    assert hasattr(m, "MODULE_INFO")
    assert m.MODULE_INFO["name"].endswith("mechanism_state.py")
    assert m.MODULE_INFO["known_pitfalls"]


# ---------- 墙失守否决（v0.1.3） ----------

def test_wall_break_vetoes_buffer():
    """正Gamma+近月破Put墙：buf 仍偏高，但必须降级 contested。

    实测 588000：正Gamma 使 buf=0.60，旧版判 buffer，
    与"已破Put墙、墙已失守"矛盾。现应 contested。
    """
    m = _mech()
    row = {"proxy_gamma_score": 1.0, "near_wall_state": "破PutWall"}
    out = m.compute_mechanism_state(row)
    assert out["mech_regime_label"] == "contested"
    assert out["mech_state_status"] == "buffer_vetoed_by_wall_break"
    # 评分公式不变，只改标签
    assert pd.notna(out["mech_buffer_score"])


def test_no_wall_veto_when_pinned():
    """正Gamma+钉区间：正常 buffer，不应误否决。"""
    m = _mech()
    row = {"proxy_gamma_score": 1.0, "near_wall_state": "钉区间"}
    out = m.compute_mechanism_state(row)
    assert out["mech_regime_label"] == "buffer"
    assert out["mech_state_status"] == "ok"


def test_wall_veto_only_own_wall_not_proxy():
    """墙否决只看自身近月墙态；B区无 near_wall_state 时不触发。

    代理墙分是别的标的，不能据此否决本标的牵制。
    """
    m = _mech()
    # B区行：只有 proxy_wall_score（偏下方破位），无自身近月墙态
    row = {"proxy_gamma_score": 1.0, "proxy_wall_score": -0.9}
    out = m.compute_mechanism_state(row)
    assert out["mech_state_status"] != "buffer_vetoed_by_wall_break"


def test_deleverage_veto_priority_over_wall():
    """同时去杠杆+破墙时，资金面否决优先（两者都降级 contested）。"""
    m = _mech()
    row = {"proxy_gamma_score": 1.0, "near_wall_state": "破PutWall",
           "margin_deleverage_5d": -0.30}
    out = m.compute_mechanism_state(row)
    assert out["mech_regime_label"] == "contested"
    assert out["mech_state_status"] == "buffer_vetoed_by_deleverage"