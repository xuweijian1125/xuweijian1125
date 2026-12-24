"""情绪链两列恒空修复回归锁（2026-12-24，v0.3.39/v0.3.40）。

F-A：02 `_compute_iv_term_structure` 原按 (标的, 类型) 分组，缺 expire_date，
     每标的每类型只吐 1 个期限点 → 03 要求 len(t) >= 2 才算 term_near_far，
     该列恒空。修复后按 (标的, 类型, 到期日) 分组，每到期日一个期限点。
F-B：03 `aggregate_option_features` 的 skew join 用 02 落盘的 _expire_date
     （短横线 isoformat '2026-12-23'）直接 == 比 iv_skew 的 expire_date
     （紧凑串 '20261223'），永不命中 → skew_near 恒空。修复后两侧去短横线归一。

★ 与 test_p3_data_chain.py 的 E4 区别：E4 用手工构造的 _ts_df()（每类型 2 个
  dte 点、无 expire_date 列）直接喂 aggregate，**绕过了 02 的真实分组逻辑**，
  正是 F-A 被掩盖的根因。本文件强制走 02 `_compute_iv_term_structure` 真实输出，
  端到端锁死「分组缺键 → 期限点不足 → term_near_far 恒空」这条链。
"""
from __future__ import annotations

import numpy as np
import pandas as pd


# ---------- 真实产物形态夹具 ----------

def _validated_df():
    """02 输入形态：每标的每类型 2 个到期日，各 1 个 ATM 行。

    列对齐 02 validated 产物：underlying_code / option_type_norm / expire_date
    （紧凑串）/ iv / dte / moneyness。moneyness=1.0 落在 ATM 带 [0.95, 1.05]，
    iv 取 0.20~0.50 避开 _filter_iv_sentinels 的 (0.0002, 2.999) 边界。
    """
    return pd.DataFrame({
        "underlying_code": ["T", "T", "T", "T"],
        "option_type_norm": ["CALL", "CALL", "PUT", "PUT"],
        "expire_date": ["20261223", "20270128", "20261223", "20270128"],
        "iv": [0.30, 0.20, 0.50, 0.45],
        "dte": [10 / 365.0, 45 / 365.0, 10 / 365.0, 45 / 365.0],
        "moneyness": [1.0, 1.0, 1.0, 1.0],
    })


def _ind_df():
    """03 输入形态：与 _validated_df 同标的，含 02 落盘的双 expire 列。

    _expire_date 是短横线 isoformat（02 line 592-595 落盘转换），expire_date
    是紧凑串——F-B 失配正源于此。contract_multiplier=10000 过 E16 阻断；
    moneyness=1.0 落 atm 桶；dte≈0.027>0.005 不触发 near_expiry_skip。
    """
    return pd.DataFrame({
        "underlying_code": ["T", "T"],
        "expire_date": ["20261223", "20270128"],
        "_expire_date": ["2026-12-23", "2027-01-28"],
        "option_type_norm": ["CALL", "CALL"],
        "strike_price": [1.354, 1.354],
        "spot_price": [1.354, 1.354],
        "moneyness": [1.0, 1.0],
        "iv": [0.30, 0.20],
        "dte": [10 / 365.0, 45 / 365.0],
        "oi": [1000.0, 1000.0],
        "contract_multiplier": [10000.0, 10000.0],
        "gex_raw": [1e6, 1e6],
        "gex": [1e6, 1e6],
    })


def _skew_df():
    """iv_skew 产物形态：expire_date 是紧凑串（与 _ind_df 的 _expire_date 失配）。"""
    return pd.DataFrame({
        "underlying_code": ["T"],
        "expire_date": ["20261223"],
        "iv_skew": [0.05],
    })


# ---------- F-A：期限结构分组锁 ----------

def test_term_structure_groups_by_expire_date(script_loader):
    """02 真实输出：每标的每类型必须 >= 2 个期限点（按到期日分组）。

    回归点：若 groupby 退回 (标的, 类型) 缺 expire_date，每类型只吐 1 点，
    本断言失败。同时锁 expire_date 列存在（供下游核对）。
    """
    mod = script_loader("02_compute_indicators.py")
    ts = mod._compute_iv_term_structure(_validated_df())
    assert "expire_date" in ts.columns, "期限结构产物须含 expire_date 键"
    # 每 (标的, 类型) 至少 2 个到期日 → 2 个期限点
    grp = ts.groupby(["underlying_code", "option_type"])["expire_date"].nunique()
    assert (grp >= 2).all(), f"每类型须 >=2 期限点，实得 {grp.to_dict()}"
    # CALL 两点：近月 iv 0.30 / 远月 iv 0.20
    call = ts[(ts["underlying_code"] == "T") & (ts["option_type"] == "CALL")].sort_values("dte")
    assert len(call) == 2
    assert abs(call.iloc[0]["iv"] - 0.30) < 1e-12
    assert abs(call.iloc[-1]["iv"] - 0.20) < 1e-12


def test_term_structure_single_expire_yields_one_point(script_loader):
    """边界：单到期日时每类型只 1 点（不得伪造第二点）。"""
    mod = script_loader("02_compute_indicators.py")
    df = _validated_df()
    df = df[df["expire_date"] == "20261223"]
    ts = mod._compute_iv_term_structure(df)
    grp = ts.groupby(["underlying_code", "option_type"])["expire_date"].nunique()
    assert (grp == 1).all()


# ---------- F-A→F-B 端到端：02 真实输出喂 03 ----------

def test_term_near_far_end_to_end_from_real_02_output(script_loader):
    """把 02 `_compute_iv_term_structure` 真实输出当 ts 喂 03，term_near_far 非空。

    这是旧 _ts_df() 夹具绕过的链路：CALL 近远差 = 0.30 - 0.20 = 0.10。
    若 F-A 回归（期限点不足 2），03 的 len(t) >= 2 不满足 → term_near_far 恒空。
    """
    mod02 = script_loader("02_compute_indicators.py")
    mod03 = script_loader("03_spot_features.py")
    ts = mod02._compute_iv_term_structure(_validated_df())
    f = mod03.aggregate_option_features(_ind_df(), pd.DataFrame(), ts)
    got = float(f.iloc[0]["term_near_far"])
    assert abs(got - 0.10) < 1e-12, f"term_near_far 须为 CALL 近远差 0.10，实得 {got}"


# ---------- F-B：skew_near 格式失配锁 ----------

def test_skew_near_joins_across_expire_format(script_loader):
    """_expire_date 短横线 vs skew expire_date 紧凑串，归一后须命中 → skew_near 非空。

    回归点：若退回直接 == 比对（无 _norm 去短横线），'2026-12-23' != '20261223'
    永不命中 → skew_near 恒 NaN，本断言失败。
    """
    mod = script_loader("03_spot_features.py")
    f = mod.aggregate_option_features(_ind_df(), _skew_df(), pd.DataFrame())
    got = f.iloc[0]["skew_near"]
    assert pd.notna(got), "skew_near 不得为空（F-B 格式失配回归）"
    assert abs(float(got) - 0.05) < 1e-12


def test_skew_near_nan_when_skew_empty(script_loader):
    """边界：skew 为空时 skew_near 诚实置 NaN（不得伪造 0）。"""
    mod = script_loader("03_spot_features.py")
    f = mod.aggregate_option_features(_ind_df(), pd.DataFrame(), pd.DataFrame())
    assert pd.isna(f.iloc[0]["skew_near"])
