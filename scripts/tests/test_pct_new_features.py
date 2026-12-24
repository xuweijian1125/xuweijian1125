# -*- coding: utf-8 -*-
"""接线1：成交量PCR进 04 分位的注册与容错测试。"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


def test_pct_features_registered(script_loader):
    mod = script_loader("04_percentile.py")
    for feat in ("near_pcr_vol", "far_pcr_vol", "pcr_vol", "proxy_pcr_vol"):
        assert feat in mod.PCT_FEATURES, feat


def test_missing_column_nan_no_error(script_loader):
    """历史无 pcr_vol 列：分位自动 NaN，不报错，不影响既有特征。"""
    mod = script_loader("04_percentile.py")
    n = 30
    g = pd.DataFrame({
        "date": pd.date_range("2026-10-01", periods=n).strftime("%Y%m%d"),
        "code": ["T"] * n,
        "pcr_oi": np.linspace(0.8, 1.2, n),
    })
    out = mod.compute_for_code(g)
    for feat in ("near_pcr_vol", "far_pcr_vol", "pcr_vol", "proxy_pcr_vol"):
        assert f"{feat}_pct" in out.columns
        assert out[f"{feat}_pct"].isna().all()
    # 既有特征分位照常（样本>=10）
    assert pd.notna(out["pcr_oi_pct"].iloc[-1])


def test_pcr_vol_percentile_computed(script_loader):
    """有 pcr_vol 列且样本足够时正常出分位。"""
    mod = script_loader("04_percentile.py")
    n = 30
    vals = np.linspace(0.5, 3.0, n)
    g = pd.DataFrame({
        "date": pd.date_range("2026-10-01", periods=n).strftime("%Y%m%d"),
        "code": ["T"] * n,
        "pcr_vol": vals,
    })
    out = mod.compute_for_code(g)
    last = out["pcr_vol_pct"].iloc[-1]
    assert pd.notna(last)
    assert last == pytest.approx((vals < vals[-1]).mean() * 100.0)
