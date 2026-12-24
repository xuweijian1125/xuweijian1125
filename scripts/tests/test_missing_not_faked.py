"""缺失不冒充（真实性原则 2026-11-29）测试。

锁死三处历史静默顶替的修复：
1. 02 GEX：OI/IV 缺失 → gamma/gex 为 NaN，不得伪造 0；
2. 03 方向：缺失项弃权不记中性票，全缺失返回"数据不足"；
3. 05b 流动性：量/OI 缺失 → 未知(NaN)，不得判"流动性差"；时效缺失不冒充新鲜。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scipy")


# ---------- 02 GEX ----------

def test_gex_nan_when_iv_missing(script_loader):
    m = script_loader("02_compute_indicators.py")
    df = pd.DataFrame({
        "spot_price": [2.5, 2.5, 2.5],
        "iv": [np.nan, np.nan, np.nan],
        "dte": [30, 30, 30],
        "strike_price": [2.5, 2.6, 2.4],
        "oi": [1000, 2000, 3000],
        "contract_multiplier": [10000] * 3,
        "option_type_norm": ["CALL", "CALL", "PUT"],
        "days_to_expiry": [30, 30, 30],
    })
    out = m._compute_gex(df)
    assert out["gamma_proxy"].isna().all(), "IV 缺失应得 NaN gamma，不能是 0"
    assert out["gex_raw"].isna().all(), "IV 缺失应得 NaN GEX，不能是 0"


def test_gex_nan_when_oi_missing(script_loader):
    m = script_loader("02_compute_indicators.py")
    df = pd.DataFrame({
        "spot_price": [2.5], "iv": [0.2], "dte": [30], "strike_price": [2.5],
        "oi": [np.nan], "contract_multiplier": [10000],
        "option_type_norm": ["CALL"], "days_to_expiry": [30],
    })
    out = m._compute_gex(df)
    assert pd.isna(out["gex_raw"].iloc[0]), "OI 缺失应得 NaN，不能当无持仓=0"


def test_gex_valid_still_computed(script_loader):
    """有数据时必须照常算出真实值（修复不伤正常路径）。"""
    m = script_loader("02_compute_indicators.py")
    df = pd.DataFrame({
        "spot_price": [2.5], "iv": [0.2], "dte": [30], "strike_price": [2.5],
        "oi": [1000], "contract_multiplier": [10000],
        "option_type_norm": ["CALL"], "days_to_expiry": [30],
    })
    out = m._compute_gex(df)
    assert pd.notna(out["gex_raw"].iloc[0]) and out["gex_raw"].iloc[0] != 0


# ---------- 03 方向投票 ----------

def test_vote_missing_is_abstain_not_neutral(script_loader):
    m = script_loader("03_spot_features.py")
    assert m._vote(None) is None
    assert m._vote(np.nan) is None
    assert m._vote(0) == 0          # 恰好持平才算中性
    assert m._vote(0.01) == 1
    assert m._vote(-0.01) == -1


def test_direction_all_missing_is_insufficient(script_loader):
    m = script_loader("03_spot_features.py")
    tag, score = m.direction_score({})
    assert tag == "数据不足"
    assert score is None


def test_direction_partial_missing_counts_only_valid(script_loader):
    """4 项偏多 + 1 项缺失 → 4 票，不应因缺失被稀释成 3 票。"""
    m = script_loader("03_spot_features.py")
    row = {"ret20": 0.01, "ret5": 0.01, "mainnet": 0.01, "ma5dist": 0.01,
           "updays": None}
    tag, score = m.direction_score(row)
    assert score == 4
    assert tag == "偏强"
    assert m.direction_n_valid(row) == 4


def test_direction_zero_still_neutral(script_loader):
    m = script_loader("03_spot_features.py")
    row = {"ret20": 0, "ret5": 0, "mainnet": 0, "ma5dist": 0, "updays": 0}
    tag, score = m.direction_score(row)
    assert score == 0 and tag == "中性"


# ---------- 05b 流动性 ----------

def test_liquidity_unknown_when_volume_missing(script_loader):
    m = script_loader("05b_structure_validation.py")
    df = pd.DataFrame([
        {"underlying_code": "510050", "volume": np.nan, "oi": 500},
        {"underlying_code": "510050", "volume": np.nan, "oi": np.nan},
    ])
    out = m._mark_contract_liquidity(df)
    assert all(pd.isna(v) for v in out["is_liquid"])


def test_liquidity_not_unknown_when_data_present(script_loader):
    m = script_loader("05b_structure_validation.py")
    df = pd.DataFrame([
        {"underlying_code": "510050", "volume": 100, "oi": 500},
        {"underlying_code": "510050", "volume": 1, "oi": 5},
    ])
    out = m._mark_contract_liquidity(df)
    vals = list(out["is_liquid"])
    assert vals[0] is True and vals[1] is False


def test_aggregate_ratio_nan_when_all_unknown(script_loader):
    """全部合约未知时 liquid_ratio 应 NaN，而非 0。"""
    m = script_loader("05b_structure_validation.py")
    ind = pd.DataFrame([
        {"underlying_code": "510050", "volume": np.nan, "oi": np.nan,
         "strike_price": 2.5, "spot_price": 2.5, "expire_date": "20261223",
         "option_type_norm": "CALL"},
    ])
    out = m._aggregate_contract_flags(ind)
    assert pd.isna(out["liquid_ratio"].iloc[0])


def test_aggregate_ratio_ignores_unknown_in_denominator(script_loader):
    """1 流动 + 1 不流动 + 1 未知 → 1/2 = 0.5，未知不进分母。"""
    m = script_loader("05b_structure_validation.py")
    ind = pd.DataFrame([
        {"underlying_code": "510050", "volume": 100, "oi": 500,
         "strike_price": 2.5, "spot_price": 2.5, "expire_date": "20261223",
         "option_type_norm": "CALL"},
        {"underlying_code": "510050", "volume": 1, "oi": 5,
         "strike_price": 2.6, "spot_price": 2.5, "expire_date": "20261223",
         "option_type_norm": "CALL"},
        {"underlying_code": "510050", "volume": np.nan, "oi": np.nan,
         "strike_price": 2.4, "spot_price": 2.5, "expire_date": "20261223",
         "option_type_norm": "CALL"},
    ])
    out = m._aggregate_contract_flags(ind)
    assert abs(float(out["liquid_ratio"].iloc[0]) - 0.5) < 1e-9