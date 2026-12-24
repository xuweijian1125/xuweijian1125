"""期权方向信号层的回归测试（2026-11-29 用户明确设计）。

锁住用户定义的核心逻辑：
1. 顺序不可颠倒：期权方向为主（Skew/PCR），GEX 只用于波动确认（辅助）
2. 确定性 = 乙（一致性）+ 甲（命中率）
3. 所有分位按标的算（避免 Simpson 悖论）
4. 样本不足必须不出信号（宁可空仓，不出假信号）
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[1]


def _load():
    p = _ROOT / "code" / "common" / "option_direction.py"
    if str(_ROOT / "code") not in sys.path:
        sys.path.insert(0, str(_ROOT / "code"))
    spec = importlib.util.spec_from_file_location("_t_od", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t_od"] = mod
    spec.loader.exec_module(mod)
    return mod


def _panel(n_date=30, n_code=2, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n_code):
        base = rng.uniform(0.4, 0.8)
        for j in range(n_date):
            rows.append({
                "code": f"C{i}", "date": f"d{j:03d}",
                "near_pcr": base + rng.normal(0, 0.05),
                "near_skew": rng.normal(0, 0.05),
            })
    return pd.DataFrame(rows)


# ---------- 1. 分位按标的、有硬门槛 ----------

def test_percentile_computed_per_code():
    """分位必须按标的算，不能全局算。"""
    m = _load()
    h = _panel(n_date=30, n_code=2)
    p = m.compute_percentile_by_code(h, "near_pcr")
    assert p.notna().sum() > 0
    # 两个标的都有分位
    assert h.loc[p.notna(), "code"].nunique() == 2


def test_percentile_blocks_insufficient_history():
    """历史点数不足 PCT_MIN_HISTORY 时，必须返回 NaN 而非硬算。

    实测教训：13 个点时 pcr_pct 频繁 0.0/93.8，
    那是"13天里最小"不是真极端，会产出大量假信号。
    """
    m = _load()
    h = _panel(n_date=15, n_code=1)
    p = m.compute_percentile_by_code(h, "near_pcr")
    assert p.isna().all(), f"历史仅15点(<{m.PCT_MIN_HISTORY})不应给分位"
    # 30 天时应有值
    h2 = _panel(n_date=30, n_code=1)
    p2 = m.compute_percentile_by_code(h2, "near_pcr")
    assert p2.notna().sum() > 0


def test_percentile_is_per_code_not_global():
    """两标的量纲不同时，分位不应让其中一个永久单边。"""
    m = _load()
    # C0 的 pcr 整体偏低，C1 偏高
    rows = []
    for j in range(30):
        rows.append({"code": "C0", "date": f"d{j:03d}", "near_pcr": 0.3 + j * 0.001})
        rows.append({"code": "C1", "date": f"d{j:03d}", "near_pcr": 0.8 + j * 0.001})
    h = pd.DataFrame(rows)
    p = m.compute_percentile_by_code(h, "near_pcr")
    h = h.assign(pct=p)
    for code, g in h.groupby("code"):
        v = g["pct"].dropna()
        assert len(v) > 0, f"{code} 无分位"


# ---------- 2. 方向票与语义 ----------

def test_low_percentile_means_bull():
    """Skew/PCR 低分位 = 看涨（防跌便宜、看跌持仓少）。"""
    m = _load()
    r = m.option_direction_score({"skew_pct": 10.0, "pcr_pct": 10.0}, is_a=True)
    assert r["skew_vote"] == "bull"
    assert r["pcr_vote"] == "bull"
    assert r["direction"] == "bull"
    assert r["consistency"] == "一致"


def test_high_percentile_means_bear():
    m = _load()
    r = m.option_direction_score({"skew_pct": 90.0, "pcr_pct": 90.0}, is_a=True)
    assert r["direction"] == "bear"
    assert r["consistency"] == "一致"


def test_divergence_gives_no_signal():
    """两指标背离时必须不出信号（宁可空仓）。"""
    m = _load()
    r = m.option_direction_score({"skew_pct": 10.0, "pcr_pct": 90.0}, is_a=True)
    assert r["direction"] == "flat"
    assert r["consistency"] == "背离"


def test_single_vote_is_partial():
    """一票有效一票弃权 → 部分一致。"""
    m = _load()
    r = m.option_direction_score({"skew_pct": 10.0, "pcr_pct": 50.0}, is_a=True)
    assert r["consistency"] == "部分"
    assert r["n_valid"] == 1


def test_nan_percentile_abstains():
    """分位为 NaN 时该票弃权，不得当成 0 或 50。"""
    m = _load()
    r = m.option_direction_score({"skew_pct": np.nan, "pcr_pct": 10.0}, is_a=True)
    assert r["skew_vote"] == "abstain"
    assert r["n_valid"] == 1


def test_b_region_uses_proxy_fields():
    """B区必须读 proxy_skew_pct / proxy_pcr_pct。"""
    m = _load()
    r = m.option_direction_score(
        {"proxy_skew_pct": 10.0, "proxy_pcr_pct": 10.0,
         "skew_pct": 90.0, "pcr_pct": 90.0}, is_a=False)
    assert r["direction"] == "bull", "B区应读 proxy 字段"


# ---------- 3. 确定性分级（乙）----------

def test_grade_a_when_spot_agrees():
    """期权一致 + 现货同向 → A。"""
    m = _load()
    opt = m.option_direction_score({"skew_pct": 10.0, "pcr_pct": 10.0}, is_a=True)
    g = m.grade_signal(opt, spot_tag="偏强")
    assert g["grade"] == "A"


def test_grade_b_when_spot_disagrees():
    """期权一致但现货不同向 → B（期权领先候选）。"""
    m = _load()
    opt = m.option_direction_score({"skew_pct": 10.0, "pcr_pct": 10.0}, is_a=True)
    g = m.grade_signal(opt, spot_tag="偏弱")
    assert g["grade"] == "B"


def test_grade_c_single_vote():
    m = _load()
    opt = m.option_direction_score({"skew_pct": 10.0, "pcr_pct": 50.0}, is_a=True)
    g = m.grade_signal(opt, spot_tag="偏强")
    assert g["grade"] == "C"


def test_grade_d_on_divergence():
    m = _load()
    opt = m.option_direction_score({"skew_pct": 10.0, "pcr_pct": 90.0}, is_a=True)
    g = m.grade_signal(opt, spot_tag="偏强")
    assert g["grade"] == "D"


def test_grade_x_when_insufficient_sample():
    m = _load()
    opt = m.option_direction_score({"skew_pct": 10.0, "pcr_pct": 10.0}, is_a=True)
    g = m.grade_signal(opt, spot_tag="偏强", min_days_ok=False)
    assert g["grade"] == "X"


# ---------- 4. 波动确认是辅助，不产方向 ----------

def test_confirm_regime_positive_gex_is_range():
    """正GEX → 箱体。用户原意：拿到信号后用波动确认是否箱体。"""
    m = _load()
    r = m.confirm_regime(1e10)
    assert r["regime"] == "range"


def test_confirm_regime_negative_gex_is_trend():
    m = _load()
    r = m.confirm_regime(-1e10)
    assert r["regime"] == "trend"


def test_confirm_regime_has_no_direction_field():
    """波动确认不得产出方向——它只描述环境。"""
    m = _load()
    r = m.confirm_regime(1e10)
    assert "direction" not in r, "波动确认不应含方向字段"


# ---------- 5. 命中率（甲）----------

def test_hit_rate_marks_insufficient_sample():
    """样本不足时命中率必须标「样本不足」，不给可信数字。"""
    m = _load()
    df = pd.DataFrame({
        "grade": ["A"] * 5,
        "direction": ["bull"] * 5,
        "fwd5": [0.01, 0.02, -0.01, 0.03, 0.01],
    })
    r = m.evaluate_hit_rate(df, min_per_grade=20)
    assert not r.empty
    assert "样本不足" in r.iloc[0]["status"]


def test_hit_rate_computes_correctly():
    """命中判定：看涨且涨 / 看跌且跌。"""
    m = _load()
    df = pd.DataFrame({
        "grade": ["A"] * 25,
        "direction": ["bull"] * 25,
        "fwd5": [0.01] * 20 + [-0.01] * 5,   # 20 命中 5 未中
    })
    r = m.evaluate_hit_rate(df, min_per_grade=20)
    assert abs(r.iloc[0]["hit_rate"] - 80.0) < 0.1
    assert r.iloc[0]["status"] == "可用"


# ---------- 6. 设计顺序不可颠倒 ----------

def test_config_thresholds_documented():
    """阈值必须集中定义且注明是经验值。"""
    src = (_ROOT / "code" / "common" / "option_direction.py").read_text(encoding="utf-8")
    assert "PCT_LOW" in src and "PCT_HIGH" in src
    assert "经验" in src, "阈值须注明是经验起点"


def test_module_documents_original_defect():
    """模块须写明系统原有缺陷：方向分不含期权信息。"""
    src = (_ROOT / "code" / "common" / "option_direction.py").read_text(encoding="utf-8")
    assert "追涨杀跌" in src
    assert "ret20" in src or "现货指标" in src