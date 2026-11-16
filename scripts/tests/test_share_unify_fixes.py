"""2026-11-14 第二轮修复的回归测试。

覆盖用户核对提出的三件事：
- 07 第三份复制判定改为复用（三处口径必须一致）
- F 事件白名单纳入横盘类（5% 阈值不动）
- 量比趋势分母改前 5 日（不含今日）

每项都对应真实观测数据，不是假想场景。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


# ---------- 三处判定必须同口径 ----------

@pytest.mark.parametrize("ret5,sc", [
    (0.0, 0.0932),    # 159516 实例
    (0.0, -0.0932),
    (2.11, -0.0318),  # 588000 实例
    (3.21, 0.0399),   # 515880 实例
    (-1.0, -0.05),
    (0.0, 0.01),
    (np.nan, 0.09),
    (1.0, np.nan),
])
def test_three_implementations_agree(script_loader, ret5, sc):
    """04 / 05b / 07 三处判定必须逐例一致（曾各存一份、各自漂移）。"""
    m4 = script_loader("04_percentile.py")
    m5 = script_loader("05b_structure_validation.py")
    m7 = script_loader("07_scorecard.py")
    row = {"ret5": ret5, "share_chg_5d": sc}
    a = m4.share_signal_of(row)
    b = m5._share_signal_shared(row)
    c = m7._share_signal_shared(row)
    assert a == b == c, f"三处不一致: 04={a} 05b={b} 07={c}"


def test_07_no_longer_swallows_flat(script_loader):
    """07 原本 r5==0 落空，现应与 04 一样判横盘吸筹。"""
    m7 = script_loader("07_scorecard.py")
    got = m7._share_signal_shared({"ret5": 0.0, "share_chg_5d": 0.0932})
    assert got == "横盘吸筹"


# ---------- F 事件白名单 ----------

def _th():
    return {
        "share_chg_high": 0.05, "liquid_ratio_min": 0.5,
        "iv_chg_high_pct": 0.9, "iv_chg_low_pct": 0.6,
        "abs_far_iv_high": 0.01, "abs_near_iv_low": 0.005,
        "abs_event_both": 0.015, "term_slope_flat_pct": 0.7,
    }


def test_flat_absorb_enters_F_even_without_iv(script_loader):
    """159516：无自身期权(near_iv=NaN) + 横盘吸筹9.32% → 必须进 F，不被 C_noise 拦。"""
    mod = script_loader("05b_structure_validation.py")
    row = {
        "share_signal": "横盘吸筹", "share_chg_5d": 0.0932,
        "near_atm_iv": np.nan, "liquid_ratio": np.nan,
    }
    assert mod._label_structure(row, _th()) == "F_share_divergence"


def test_flat_distribute_enters_F(script_loader):
    mod = script_loader("05b_structure_validation.py")
    row = {
        "share_signal": "横盘派发", "share_chg_5d": -0.0932,
        "near_atm_iv": np.nan,
    }
    assert mod._label_structure(row, _th()) == "F_share_divergence"


def test_trend_following_out_of_scope_not_noise(script_loader):
    """银行+10.57% 属顺势加仓，不进F但应标 H_out_of_scope。

    v0.1.6 起不再混入 C_noise——它有显著信号，只是不在事件验证范围。
    """
    mod = script_loader("05b_structure_validation.py")
    row = {
        "share_signal": "顺势加仓", "share_chg_5d": 0.1057,
        "near_atm_iv": np.nan,
    }
    assert mod._label_structure(row, _th()) == "H_out_of_scope"


def test_five_pct_threshold_unchanged(script_loader):
    """石油+4.27% 进白名单但不足5%，仍不进F（阈值未动）。

    v0.1.6 起标 H_out_of_scope 而非 C_noise：有信号但未达阈值。
    """
    mod = script_loader("05b_structure_validation.py")
    row = {
        "share_signal": "逆势申购", "share_chg_5d": 0.0427,
        "near_atm_iv": np.nan,
    }
    assert mod._label_structure(row, _th()) == "H_out_of_scope"


def test_no_signal_no_option_is_G(script_loader):
    """无自身期权且无显著份额信号 → G_no_option（数据缺失，非无信号）。"""
    mod = script_loader("05b_structure_validation.py")
    row = {
        "share_signal": "无显著信号", "share_chg_5d": 0.001,
        "near_atm_iv": np.nan,
    }
    assert mod._label_structure(row, _th()) == "G_no_option"


def test_F_precedes_near_iv_guard(script_loader):
    """守住 v0.1.2 的既有修复：F 判断必须在 near_iv 空值返回之前。"""
    mod = script_loader("05b_structure_validation.py")
    row = {
        "share_signal": "获利赎回", "share_chg_5d": -0.08,
        "near_atm_iv": np.nan,
    }
    assert mod._label_structure(row, _th()) == "F_share_divergence"


@pytest.mark.parametrize("signal,expect", [
    ("逆势申购", "bullish"),
    ("获利赎回", "bearish"),
    ("横盘吸筹", "bullish"),
    ("横盘派发", "bearish"),
])
def test_F_direction_for_all_four(script_loader, signal, expect):
    mod = script_loader("05b_structure_validation.py")
    row = {"share_signal": signal, "structure_label": "F_share_divergence"}
    assert mod._event_direction(row) == expect


# ---------- 07 评分白名单 ----------

def test_07_score_share_covers_all_six(script_loader):
    """v0.1.4 起六类全评：direction_tag 不含份额，顺势类不评会永不验证。"""
    mod = script_loader("07_scorecard.py")
    for s in ("逆势申购", "获利赎回", "横盘吸筹", "横盘派发", "顺势加仓", "顺势减仓"):
        assert s in mod.SHARE_SCORE_SIGNALS, f"{s} 应被评分"


def test_07_whitelist_is_superset_of_F(script_loader):
    """07 白名单是 05b F白名单的超集（6 vs 4），不再要求相等。"""
    m5 = script_loader("05b_structure_validation.py")
    m7 = script_loader("07_scorecard.py")
    import re
    from pathlib import Path
    src = Path(m5.__file__).read_text(encoding="utf-8")
    mm = re.search(r'_F_WL = \(([^)]+)\)', src)
    wl5 = {x.strip().strip('"\'') for x in mm.group(1).split(',')}
    assert wl5 <= set(m7.SHARE_SCORE_SIGNALS)
    assert len(m7.SHARE_SCORE_SIGNALS) > len(wl5)


def test_07_score_share_hit_direction(script_loader):
    mod = script_loader("07_scorecard.py")
    h = mod.HORIZON
    df = pd.DataFrame([
        {"code": "A", "date": "20261113", "share_signal": "横盘吸筹",
         "share_chg_5d": 0.0932, f"fwd_ret_{h}d": 0.02},
        {"code": "B", "date": "20261113", "share_signal": "横盘派发",
         "share_chg_5d": -0.0932, f"fwd_ret_{h}d": -0.02},
        {"code": "C", "date": "20261113", "share_signal": "顺势加仓",
         "share_chg_5d": 0.1057, f"fwd_ret_{h}d": 0.02},
        {"code": "D", "date": "20261113", "share_signal": "顺势减仓",
         "share_chg_5d": -0.0646, f"fwd_ret_{h}d": -0.02},
    ])
    got = mod.score_share(df)
    assert len(got) == 4, "六类全评，四条都应参与"
    assert set(got["code"]) == {"A", "B", "C", "D"}
    assert bool(got["hit"].all()), "四条方向都应命中"
    dirs = dict(zip(got["code"], got["expected"]))
    assert dirs["C"] == "up" and dirs["D"] == "down"


# ---------- 量比趋势分母 ----------

def test_volratio_trend_excludes_today(script_loader):
    """分母必须是前5日、不含今日。

    用 588000 真实量比序列：0.70/0.38/0.43/0.70/1.26/1.09
    前5日均值 0.694 → 1.09/0.694 = 1.5706（旧含今日口径为 1.4119）
    """
    mod = script_loader("04_percentile.py")
    g = pd.DataFrame({
        "date": ["20261106", "20261109", "20261110", "20261111", "20261112", "20261113"],
        "code": ["T"] * 6,
        "volratio": [0.70, 0.38, 0.43, 0.70, 1.26, 1.09],
    })
    out = mod.compute_derived(g)
    got = out["volratio_trend"].iloc[-1]
    assert abs(got - 1.5706) < 1e-3, f"应为前5日口径 1.5706，实际 {got}"
    assert abs(got - 1.4119) > 0.1, "不应仍是含今日的旧口径"


def test_volratio_trend_first_day_nan(script_loader):
    """首日无前值，必须为 NaN，不能用自身当分母得 1.0。"""
    mod = script_loader("04_percentile.py")
    g = pd.DataFrame({
        "date": ["20261106"], "code": ["T"], "volratio": [1.5],
    })
    out = mod.compute_derived(g)
    assert pd.isna(out["volratio_trend"].iloc[0])


def test_volratio_trend_needs_two_prior(script_loader):
    """min_periods=2：只有1个前值时仍为 NaN。"""
    mod = script_loader("04_percentile.py")
    g = pd.DataFrame({
        "date": ["20261106", "20261109"], "code": ["T"] * 2,
        "volratio": [0.70, 1.09],
    })
    out = mod.compute_derived(g)
    assert pd.isna(out["volratio_trend"].iloc[1])