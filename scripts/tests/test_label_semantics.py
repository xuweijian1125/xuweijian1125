"""2026-11-14 第三轮：标签语义拆分 + GEX占比口径警示 的回归测试。

对应用户复核提出的两点后果：
- C_noise 同时承载"没数据"与"信号不验证"，读者分不清
- GEX 占比可超100%（510500 实测 181.5%），不能当占比读
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


def _th():
    return {
        "share_chg_high": 0.05, "liquid_ratio_min": 0.5,
        "iv_chg_high_pct": 0.9, "iv_chg_low_pct": 0.6,
        "abs_far_iv_high": 0.01, "abs_near_iv_low": 0.005,
        "abs_event_both": 0.015, "term_slope_flat_pct": 0.7,
    }


# ---------- 三种语义必须可区分 ----------

def test_three_labels_are_distinct(script_loader):
    """同一份数据下，三种成因必须落到三个不同标签。"""
    mod = script_loader("05b_structure_validation.py")
    th = _th()
    # 有显著份额信号但不在F白名单 → 主动排除
    a = mod._label_structure(
        {"share_signal": "顺势加仓", "share_chg_5d": 0.1057, "near_atm_iv": np.nan}, th)
    # 无期权且无显著份额信号 → 数据缺失
    b = mod._label_structure(
        {"share_signal": "无显著信号", "share_chg_5d": 0.001, "near_atm_iv": np.nan}, th)
    # 有期权但流动性差 → 真噪音
    c = mod._label_structure(
        {"share_signal": "无显著信号", "share_chg_5d": 0.001,
         "near_atm_iv": 0.44, "liquid_ratio": 0.1}, th)
    assert a == "H_out_of_scope"
    assert b == "G_no_option"
    assert c == "C_noise"
    assert len({a, b, c}) == 3, "三种成因不得共用同一标签"


def test_new_labels_registered(script_loader):
    mod = script_loader("05b_structure_validation.py")
    assert "G_no_option" in mod.STRUCTURE_LABELS
    assert "H_out_of_scope" in mod.STRUCTURE_LABELS
    assert "C_noise" in mod.STRUCTURE_LABELS, "原标签须保留以便历史追溯"
    for k in ("G_no_option", "H_out_of_scope", "C_noise"):
        assert k in mod.LABEL_MEANING


def test_label_meanings_distinguish(script_loader):
    """文案必须让读者区分'没信号'与'不验证'。"""
    mod = script_loader("05b_structure_validation.py")
    g = mod.LABEL_MEANING["G_no_option"]
    h = mod.LABEL_MEANING["H_out_of_scope"]
    assert "缺失" in g or "无自身期权" in g
    assert "排除" in h or "范围" in h


def test_gloss_covers_new_labels(script_loader):
    mod = script_loader("06_report.py")
    for lab in ("G_no_option", "H_out_of_scope", "F_share_divergence"):
        txt = mod._gloss_label(lab)
        assert "未知标签" not in txt, f"{lab} 缺少文案映射"


def test_summary_order_includes_all(script_loader):
    """摘要排序原漏了 F，导致份额事件不显示计数。"""
    from pathlib import Path
    mod = script_loader("06_report.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    import re
    mm = re.search(r'order = \[([^\]]+)\]', src)
    assert mm, "未找到摘要排序列表"
    order = mm.group(1)
    for lab in ("F_share_divergence", "G_no_option", "H_out_of_scope"):
        assert lab in order, f"{lab} 应出现在摘要排序中"


# ---------- 顺势类必须能被验证 ----------

def test_trend_following_now_scored(script_loader):
    """银行+10.57% 顺势加仓：direction_tag 不含份额，必须纳入评分。"""
    mod = script_loader("07_scorecard.py")
    h = mod.HORIZON
    df = pd.DataFrame([
        {"code": "512800", "date": "20261113", "share_signal": "顺势加仓",
         "share_chg_5d": 0.1057, f"fwd_ret_{h}d": 0.03},
    ])
    got = mod.score_share(df)
    assert len(got) == 1, "顺势类必须参与评分"
    assert got.iloc[0]["expected"] == "up"
    assert bool(got.iloc[0]["hit"])


def test_direction_tag_does_not_use_share(script_loader):
    """证明'与direction_tag重叠'的旧理由不成立：打分项里没有份额。"""
    mod = script_loader("03_spot_features.py")
    base = {"ret20": 3.82, "ret5": 2.28, "mainnet": -0.24,
            "ma5dist": 1.01, "updays": 1}
    _, s1 = mod.direction_score(dict(base, share_chg_5d=0.1057))
    _, s2 = mod.direction_score(dict(base, share_chg_5d=-0.20))
    _, s3 = mod.direction_score(base)
    assert s1 == s2 == s3, "份额变化不应影响 direction_score，故两者不重叠"


# ---------- GEX 占比口径警示 ----------

def test_gex_share_over_100_warned(script_loader):
    """510500 实测 181.5%：必须警示此值不是占比。"""
    mod = script_loader("06_report.py")
    lines = []
    r = pd.Series({
        "code": "510500", "name": "中证500ETF南方", "has_option": 1,
        "far_data_quality": "high",
        "near_gex": -2709925413.0, "far_gex": -5331509020.0,
        "far_gex_share": 1.815060, "far_oi_share": 0.3830,
        "far_oi": 500000.0, "n_expiries": 4,
        "near_far_oi_coverage": 0.867, "last_oi_share": 0.02,
        "last_pcr": 1.0, "last_gex": 1.0, "all_oi": 1e6,
        "all_pcr": 1.0, "all_gex": -2937373370.0,
        "last_expiry_date": "2027-06-23",
    })
    df = pd.DataFrame([r])
    mod.build_a_section(df, lines, None)
    txt = "\n".join(lines)
    assert "已超100%" in txt, "占比超100%必须警示"
    assert "不是持仓占比" in txt


def test_gex_opposite_sign_warned(script_loader):
    """近远月GEX符号相反时，占比失去含义，须提示只看绝对值。"""
    mod = script_loader("06_report.py")
    lines = []
    r = pd.Series({
        "code": "T", "name": "测试", "has_option": 1,
        "far_data_quality": "medium",
        "near_gex": 1e9, "far_gex": -5e8,
        "far_gex_share": -0.5, "far_oi_share": 0.40,
        "far_oi": 500000.0, "n_expiries": 4,
        "near_far_oi_coverage": 0.88, "last_oi_share": 0.02,
        "last_pcr": 1.0, "last_gex": 1.0, "all_oi": 1e6,
        "all_pcr": 1.0, "all_gex": 5e8,
        "last_expiry_date": "2027-06-23",
    })
    mod.build_a_section(pd.DataFrame([r]), lines, None)
    txt = "\n".join(lines)
    assert "符号相反" in txt


def test_normal_gex_no_false_warning(script_loader):
    """588000 正常情形（1.7%、同号）不应误报警示。"""
    mod = script_loader("06_report.py")
    lines = []
    r = pd.Series({
        "code": "588000", "name": "科创50ETF华夏", "has_option": 1,
        "far_data_quality": "low",
        "near_gex": 8185335738.0, "far_gex": 156366444.0,
        "far_gex_share": 0.017015, "far_oi_share": 0.4050,
        "far_oi": 1304785.0, "n_expiries": 4,
        "near_far_oi_coverage": 0.8805, "last_oi_share": 0.0122,
        "last_pcr": 1.62, "last_gex": -13042163.0, "all_oi": 3221501.0,
        "all_pcr": 0.66, "all_gex": 9189998894.0,
        "last_expiry_date": "2027-06-23",
    })
    mod.build_a_section(pd.DataFrame([r]), lines, None)
    txt = "\n".join(lines)
    assert "已超100%" not in txt
    assert "符号相反" not in txt
    # v0.4.0 起 GEX占比不参与质量判定，改为单独说明为何被排除
    assert "GEX占比1.7%偏低" in txt
    assert "已不参与质量判定" in txt