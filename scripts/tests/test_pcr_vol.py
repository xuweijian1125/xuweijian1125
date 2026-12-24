# -*- coding: utf-8 -*-
"""接线1：成交量PCR（pcr_vol 系列）口径与容错测试。

锁定：
- {near/mid/far}_pcr_vol / last_pcr_vol / all_pcr_vol / pcr_vol = put成交量÷call成交量；
- call成交量≤0 → NaN；volume 列整体缺失（旧产物/fixture）→ 全部 NaN 不阻断；
- proxy_pcr_vol 加权与 E12 口径（有观测就输出含真0，全缺失才 None）；
- NO_PROXY_CODES 行 proxy_pcr_vol=None；
- 新列不影响既有 oi 口径 PCR 数值。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


def _mk_df(with_volume=True):
    """两个到期月（near/far），各 CALL/PUT 一行，成交量可定制。"""
    rows = []
    spec = [
        # (expire, type, oi, volume)
        ("20261125", "CALL", 1000, 300),
        ("20261125", "PUT", 2000, 900),   # near_pcr_vol = 900/300 = 3.0
        ("20261223", "CALL", 500, 100),
        ("20261223", "PUT", 500, 50),     # far_pcr_vol = 50/100 = 0.5
    ]
    for exp, typ, oi, vol in spec:
        r = {
            "underlying_code": "T", "expire_date": exp, "_expire_date": exp,
            "option_type_norm": typ,
            "strike_price": 1.30 if typ == "PUT" else 1.40,
            "spot_price": 1.354, "iv": 0.44, "oi": oi,
            "gex_raw": 1e6, "contract_multiplier": 10000.0,
            "moneyness": (1.30 if typ == "PUT" else 1.40) / 1.354,
        }
        if with_volume:
            r["volume"] = vol
        rows.append(r)
    return pd.DataFrame(rows)


def test_pcr_vol_basic(script_loader):
    mod = script_loader("03_spot_features.py")
    f = mod.aggregate_option_features(_mk_df(), pd.DataFrame(), pd.DataFrame())
    r = f.iloc[0]
    assert r["near_pcr_vol"] == pytest.approx(3.0)
    assert r["far_pcr_vol"] == pytest.approx(0.5)
    assert r["pcr_vol"] == pytest.approx(3.0)          # 近月口径
    assert r["all_pcr_vol"] == pytest.approx(950 / 400)  # (900+50)/(300+100)
    # oi 口径不受影响
    assert r["near_pcr"] == pytest.approx(2.0)
    assert r["pcr_oi"] == pytest.approx(2.0)


def test_pcr_vol_no_volume_column_all_nan(script_loader):
    """旧产物/fixture 无 volume 列：全部 pcr_vol 置 NaN，不报错。"""
    mod = script_loader("03_spot_features.py")
    f = mod.aggregate_option_features(_mk_df(with_volume=False), pd.DataFrame(), pd.DataFrame())
    r = f.iloc[0]
    for col in ("near_pcr_vol", "far_pcr_vol", "pcr_vol", "all_pcr_vol"):
        assert pd.isna(r[col]), col
    assert r["near_pcr"] == pytest.approx(2.0)  # oi 口径照常


def test_pcr_vol_zero_call_volume_nan(script_loader):
    mod = script_loader("03_spot_features.py")
    df = _mk_df()
    df.loc[(df["expire_date"] == "20261125") & (df["option_type_norm"] == "CALL"), "volume"] = 0
    f = mod.aggregate_option_features(df, pd.DataFrame(), pd.DataFrame())
    r = f.iloc[0]
    assert pd.isna(r["near_pcr_vol"])
    assert pd.isna(r["pcr_vol"])
    assert r["far_pcr_vol"] == pytest.approx(0.5)


def test_pcr_vol_last_bucket(script_loader):
    mod = script_loader("03_spot_features.py")
    df = _mk_df()
    extra = df[df["expire_date"] == "20261223"].copy()
    extra["expire_date"] = "20270324"
    extra["_expire_date"] = "20270324"
    extra["volume"] = [20, 80]  # CALL 20 / PUT 80 → last_pcr_vol=4.0
    df = pd.concat([df, extra], ignore_index=True)
    f = mod.aggregate_option_features(df, pd.DataFrame(), pd.DataFrame())
    r = f.iloc[0]
    assert r["last_pcr_vol"] == pytest.approx(4.0)
    assert r["mid_pcr_vol"] == pytest.approx(4.0)


def test_proxy_pcr_vol_weighted(script_loader):
    mod = script_loader("03_spot_features.py")
    a_dict = {
        "510300": {"near_gex": 1e8, "near_wall_state": "钉区间",
                   "near_skew": 0.01, "near_pcr": 1.0, "near_pcr_vol": 2.0},
        "510500": {"near_gex": 1e8, "near_wall_state": "钉区间",
                   "near_skew": 0.02, "near_pcr": 1.0, "near_pcr_vol": 4.0},
    }
    out = mod.compute_proxy_conduction({"510300": 0.5, "510500": 0.5}, a_dict)
    assert out["proxy_pcr_vol"] == pytest.approx(3.0)
    assert out["proxy_pcr"] == pytest.approx(1.0)


def test_proxy_pcr_vol_true_zero_kept(script_loader):
    """E12 口径：加权恰好为 0 是真实观测，不得记 None。"""
    mod = script_loader("03_spot_features.py")
    a_dict = {"510300": {"near_gex": 1e8, "near_wall_state": "钉区间",
                         "near_skew": 0.0, "near_pcr": 1.0, "near_pcr_vol": 0.0}}
    out = mod.compute_proxy_conduction({"510300": 1.0}, a_dict)
    assert out["proxy_pcr_vol"] == 0.0


def test_proxy_pcr_vol_all_missing_none(script_loader):
    mod = script_loader("03_spot_features.py")
    a_dict = {"510300": {"near_gex": 1e8, "near_wall_state": "钉区间",
                         "near_skew": 0.01, "near_pcr": 1.0, "near_pcr_vol": np.nan}}
    out = mod.compute_proxy_conduction({"510300": 1.0}, a_dict)
    assert out["proxy_pcr_vol"] is None
    assert out["proxy_pcr"] == pytest.approx(1.0)


def test_proxy_no_items_pcr_vol_none(script_loader):
    mod = script_loader("03_spot_features.py")
    out = mod.compute_proxy_conduction({"510300": 1.0}, {})
    assert out["proxy_pcr_vol"] is None
    assert out["proxy_n"] == 0


def test_b_proxy_passes_pcr_vol_and_no_proxy_none(script_loader):
    mod = script_loader("03_spot_features.py")
    a_feat = pd.DataFrame([{
        "code": "510300", "near_gex": 1e8, "near_wall_state": "钉区间",
        "near_skew": 0.01, "near_pcr": 1.0, "near_pcr_vol": 2.5,
    }])
    spot = pd.DataFrame([{"code": "512000"}, {"code": "518880"}])
    out = mod.compute_b_proxy_features(spot, a_feat).set_index("code")
    assert out.loc["512000", "proxy_pcr_vol"] == pytest.approx(2.5)
    # DataFrame 混合列会把 None 转 NaN（与既有 proxy_pcr 行为一致）
    assert pd.isna(out.loc["518880", "proxy_pcr_vol"])
