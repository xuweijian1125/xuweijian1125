"""本次修复的回归测试：把修复结论锁进测试体系，防止被改回旧行为。

覆盖：
- 07 score_gex 口径与 prepare() 一致（量纲修复）
- 02 BS 默认零利率向后兼容 + 非零利率解析式一致
- rollback 版本数字排序
- preflight SCRIPT_VERSION 与 MODULE_INFO 一致性检查存在
- atomic_write parquet 往返与覆盖
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm


# ---------- 07: 评分口径 ----------

def test_score_gex_matches_prepare(script_loader):
    """score_gex 的 fwd_vol 必须与 prepare() 的 fwd_vol_5d 完全一致。

    旧实现用累计收益路径 std，与日收益 std 口径错配。
    """
    mod = script_loader("07_scorecard.py")
    rng = np.random.default_rng(11)
    n = 120
    close = 100.0 * np.cumprod(1 + rng.normal(0, 0.015, n))
    df = pd.DataFrame({
        "code": "T", "date": pd.bdate_range("2024-01-01", periods=n).strftime("%Y%m%d"),
        "close": close, "gex_std": np.ones(n),
    })
    got = mod.score_gex(df)
    assert not got.empty, "样本应足够产出评分行"
    prep = mod.prepare(df)
    merged = got.merge(prep[["date", f"fwd_vol_{mod.HORIZON}d"]], on="date")
    diff = (merged["fwd_vol"] - merged[f"fwd_vol_{mod.HORIZON}d"]).abs().max()
    assert diff < 1e-12, f"口径不一致，最大差 {diff}"


def test_score_gex_expected_labels(script_loader):
    """标签应为 baseline 而非 median（比较对象是滚动 std，不是中位数）。"""
    mod = script_loader("07_scorecard.py")
    rng = np.random.default_rng(3)
    n = 80
    close = 100.0 * np.cumprod(1 + rng.normal(0, 0.02, n))
    df = pd.DataFrame({
        "code": "T", "date": pd.bdate_range("2024-01-01", periods=n).strftime("%Y%m%d"),
        "close": close, "gex_std": np.ones(n),
    })
    got = mod.score_gex(df)
    assert set(got["expected"].unique()) <= {"vol_below_baseline", "vol_above_baseline"}


# ---------- 02: Black-Scholes ----------

def _bs_df():
    return pd.DataFrame({
        "spot_price": [4.0, 4.0, 4.0],
        "strike_price": [3.5, 4.0, 4.5],
        "iv": [0.25, 0.25, 0.25],
        "dte": [30 / 365, 180 / 365, 365 / 365],
        "days_to_expiry": [30, 180, 365],
        "oi": [1000.0] * 3,
        "contract_multiplier": [10000.0] * 3,
        "option_type_norm": ["CALL", "CALL", "PUT"],
        "underlying_code": ["T"] * 3,
        "expire_date": ["20261231"] * 3,
    })


def test_bs_zero_rate_backward_compatible(script_loader):
    """r=q=0 时必须与旧公式逐值相同（保证历史结果可复现）。"""
    mod = script_loader("02_compute_indicators.py")
    mod.RISK_FREE_RATE = 0.0
    mod.DIVIDEND_YIELD = 0.0
    df = _bs_df()
    got = mod._compute_gex(df.copy())

    s, k, iv, T = df["spot_price"], df["strike_price"], df["iv"], df["dte"]
    d1_old = (np.log(s / k) + 0.5 * iv ** 2 * T) / (iv * np.sqrt(T))
    gamma_old = norm.pdf(d1_old) / (s * iv * np.sqrt(T))
    assert np.allclose(got["gamma_proxy"].values, gamma_old.values, atol=1e-12)


@pytest.mark.parametrize("r,q", [(0.025, 0.0), (0.025, 0.015), (0.0, 0.02)])
def test_bs_matches_analytic(script_loader, r, q):
    """非零 r/q 时 gamma 必须等于含漂移与折现的解析式。"""
    mod = script_loader("02_compute_indicators.py")
    mod.RISK_FREE_RATE = r
    mod.DIVIDEND_YIELD = q
    df = _bs_df()
    got = mod._compute_gex(df.copy())

    s, k, iv, T = (df["spot_price"].values, df["strike_price"].values,
                   df["iv"].values, df["dte"].values)
    d1 = (np.log(s / k) + (r - q + 0.5 * iv ** 2) * T) / (iv * np.sqrt(T))
    expect = np.exp(-q * T) * norm.pdf(d1) / (s * iv * np.sqrt(T))
    assert np.allclose(got["gamma_proxy"].values, expect, atol=1e-12)


def test_bs_rate_changes_far_month(script_loader):
    """利率必须真的影响远月 gamma（证明漂移项未被忽略）。"""
    mod = script_loader("02_compute_indicators.py")
    df = _bs_df()
    mod.RISK_FREE_RATE = 0.0
    mod.DIVIDEND_YIELD = 0.0
    base = mod._compute_gex(df.copy())["gamma_proxy"].values
    mod.RISK_FREE_RATE = 0.025
    shifted = mod._compute_gex(df.copy())["gamma_proxy"].values
    assert np.abs(shifted - base).max() > 1e-6


# ---------- rollback: 版本排序 ----------

def test_rollback_numeric_order(script_loader):
    """v0.2.10 必须排在 v0.2.9 之后（旧字符串排序会排反）。"""
    mod = script_loader("rollback.py")
    names = ["v0.2.10", "v0.2.3", "v0.2.9", "v0.2.19", "v0.10.0"]
    ordered = sorted(names, key=mod._version_key)
    assert ordered == ["v0.2.3", "v0.2.9", "v0.2.10", "v0.2.19", "v0.10.0"]


def test_rollback_key_handles_suffix(script_loader):
    mod = script_loader("rollback.py")
    assert mod._version_key("v1.2.3") == (1, 2, 3)
    assert mod._version_key("v0.2.10") > mod._version_key("v0.2.9")


# ---------- preflight: 版本一致性 ----------

def test_preflight_has_version_consistency_check(script_loader):
    mod = script_loader("preflight_check.py")
    assert hasattr(mod, "_load_script_version"), "缺少版本常量静态读取函数"


def test_preflight_reads_script_version(script_loader, code_dir):
    mod = script_loader("preflight_check.py")
    v = mod._load_script_version(code_dir / "07_scorecard.py")
    assert v and v.count(".") == 2, f"应读到形如 x.y.z 的版本，实际 {v!r}"


# ---------- atomic_write ----------

def test_atomic_parquet_roundtrip_and_overwrite(tmp_path, script_loader):
    mod = script_loader("atomic_write.py")
    f = tmp_path / "t.parquet"
    df1 = pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})
    mod.atomic_write_parquet(df1, f, index=False)
    assert pd.read_parquet(f).equals(df1)

    df2 = pd.DataFrame({"a": [9]})
    mod.atomic_write_parquet(df2, f, index=False)
    assert pd.read_parquet(f).equals(df2)
    assert not list(tmp_path.glob(".atomic_*")), "不应残留临时文件"


def test_atomic_text_no_partial_on_success(tmp_path, script_loader):
    mod = script_loader("atomic_write.py")
    f = tmp_path / "s.txt"
    mod.atomic_write_text(f, "hello\n")
    assert f.read_text(encoding="utf-8") == "hello\n"
    assert not list(tmp_path.glob(".atomic_*"))
