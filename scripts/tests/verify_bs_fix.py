"""验证 02_compute_indicators 的 Black-Scholes 修复。

三项校验：
1. 默认 r=q=0 时，gamma/GEX 与修复前实现逐值相同（向后兼容）；
2. r≠0 时，d1 含 (r-q)T 漂移项，与解析式一致；
3. q≠0 时，gamma 含 e^{-qT} 因子，与解析式一致。

不写任何项目数据，只做内存计算。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

CODE = Path(__file__).resolve().parents[1] / "code" / "02_compute_indicators.py"


def load_mod():
    spec = importlib.util.spec_from_file_location("ci02", CODE)
    m = importlib.util.module_from_spec(spec)
    sys.modules["ci02"] = m
    spec.loader.exec_module(m)
    return m


def make_df():
    """覆盖近月/远月、浅虚值/深实值，暴露漂移项影响。"""
    rows = []
    for dte_days, spot, strikes in [
        (7, 4.0, [3.6, 3.8, 4.0, 4.2, 4.4]),
        (30, 4.0, [3.6, 3.8, 4.0, 4.2, 4.4]),
        (180, 4.0, [3.0, 3.5, 4.0, 4.5, 5.0]),
        (365, 4.0, [2.5, 3.0, 4.0, 5.0, 6.0]),
    ]:
        for k in strikes:
            for ot in ["CALL", "PUT"]:
                rows.append({
                    "spot_price": spot, "strike_price": k,
                    "iv": 0.25, "dte": dte_days / 365.0,
                    "days_to_expiry": dte_days,
                    "oi": 1000.0, "contract_multiplier": 10000.0,
                    "option_type_norm": ot,
                    "underlying_code": "TEST", "expire_date": "20261231",
                })
    return pd.DataFrame(rows)


def old_gex(df):
    """修复前实现：d1 缺 (r-q)T，gamma 无 e^{-qT}。"""
    spot, iv, dte = df["spot_price"], df["iv"], df["dte"]
    strike, oi, mult = df["strike_price"], df["oi"], df["contract_multiplier"]
    valid = (spot > 0) & (iv > 0) & (dte > 0) & (strike > 0)
    d1 = pd.Series(np.nan, index=df.index)
    d1.loc[valid] = (np.log(spot[valid] / strike[valid])
                     + 0.5 * iv[valid] ** 2 * dte[valid]) / (iv[valid] * np.sqrt(dte[valid]))
    gamma = pd.Series(0.0, index=df.index)
    gamma.loc[valid] = norm.pdf(d1[valid]) / (spot[valid] * iv[valid] * np.sqrt(dte[valid]))
    raw = gamma * oi * mult * spot ** 2
    raw.loc[df["option_type_norm"] == "PUT"] = -raw.loc[df["option_type_norm"] == "PUT"]
    return gamma, raw


def analytic_gamma(spot, k, iv, T, r, q):
    d1 = (np.log(spot / k) + (r - q + 0.5 * iv ** 2) * T) / (iv * np.sqrt(T))
    return np.exp(-q * T) * norm.pdf(d1) / (spot * iv * np.sqrt(T))


def main():
    df = make_df()
    print("=" * 70)
    print("02_compute_indicators Black-Scholes 修复验证")
    print("=" * 70)
    print(f"样本: {len(df)} 个合约 (DTE 7/30/180/365 天, 含深实值)")

    # --- 1. 默认 r=q=0 向后兼容 ---
    m = load_mod()
    print(f"\n[1] 默认参数: r={m.RISK_FREE_RATE}, q={m.DIVIDEND_YIELD}")
    new = m._compute_gex(df.copy())
    g_old, raw_old = old_gex(df)
    d_gamma = float((new["gamma_proxy"] - g_old).abs().max())
    d_raw = float((new["gex_raw"] - raw_old).abs().max())
    print(f"    gamma 最大绝对差 = {d_gamma:.3e}")
    print(f"    gex_raw 最大绝对差 = {d_raw:.3e}")
    ok_compat = d_gamma < 1e-12 and d_raw < 1e-6

    # --- 2. r≠0：漂移项生效且与解析式一致 ---
    m.RISK_FREE_RATE = 0.025
    m.DIVIDEND_YIELD = 0.0
    new_r = m._compute_gex(df.copy())
    expect = np.array([analytic_gamma(r.spot_price, r.strike_price, r.iv, r.dte, 0.025, 0.0)
                       for r in df.itertuples()])
    d_r = float(np.abs(new_r["gamma_proxy"].values - expect).max())
    changed_r = float((new_r["gamma_proxy"] - g_old).abs().max())
    print(f"\n[2] r=2.5%, q=0: 与解析式最大差 = {d_r:.3e}")
    print(f"    相对 r=0 的最大变化 = {changed_r:.3e} (应 > 0，证明漂移项生效)")
    ok_r = d_r < 1e-12 and changed_r > 1e-9

    # --- 3. q≠0：折现因子生效 ---
    m.RISK_FREE_RATE = 0.025
    m.DIVIDEND_YIELD = 0.015
    new_q = m._compute_gex(df.copy())
    expect_q = np.array([analytic_gamma(r.spot_price, r.strike_price, r.iv, r.dte, 0.025, 0.015)
                         for r in df.itertuples()])
    d_q = float(np.abs(new_q["gamma_proxy"].values - expect_q).max())
    print(f"\n[3] r=2.5%, q=1.5%: 与解析式最大差 = {d_q:.3e}")
    ok_q = d_q < 1e-12

    # --- 远月偏差量级（说明修复的实际意义）---
    far = df["dte"] > 0.4
    m.RISK_FREE_RATE = 0.025
    m.DIVIDEND_YIELD = 0.0
    far_new = m._compute_gex(df.copy())
    rel = ((far_new["gamma_proxy"] - g_old).abs() / g_old.replace(0, np.nan))[far]
    print(f"\n[影响量级] r=2.5% 时远月(DTE>146天) gamma 相对偏差:")
    print(f"    中位 {rel.median():.2%}, 最大 {rel.max():.2%}")

    checks = [
        ("默认 r=q=0 与修复前逐值一致（向后兼容）", ok_compat),
        ("r≠0 时 d1 漂移项与解析式一致", ok_r),
        ("q≠0 时 gamma 折现因子与解析式一致", ok_q),
    ]
    print("\n" + "-" * 70)
    for name, ok in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}")
    print("-" * 70)
    all_ok = all(ok for _, ok in checks)
    print(f"总体: {'PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
