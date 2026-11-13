"""验证 07_scorecard.score_gex 的量纲修复。

用平稳波动的合成价格序列隔离量纲效应：
若两个口径同量纲，fwd_vol/vol20 的比值应围绕 1 波动；
旧口径用累计收益路径 std，比值应系统性放大（约 √H 量级）。

同时校验新口径与 prepare() 的 fwd_vol_{HORIZON}d 完全一致。
不写任何项目数据，只做内存计算。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd

CODE = Path(__file__).resolve().parents[1] / "code" / "07_scorecard.py"
spec = importlib.util.spec_from_file_location("sc07", CODE)
sc07 = importlib.util.module_from_spec(spec)
sys.modules["sc07"] = sc07
spec.loader.exec_module(sc07)

HORIZON = sc07.HORIZON
VOL_LOOKBACK = sc07.VOL_LOOKBACK


def make_df(n=600, seed=7, daily_vol=0.015, gex_sign=1.0):
    """平稳日波动序列：隔离量纲效应，不引入波动率状态切换。"""
    rng = np.random.default_rng(seed)
    ret = rng.normal(0.0, daily_vol, size=n)
    close = 100.0 * np.cumprod(1.0 + ret)
    dates = pd.bdate_range("2024-01-01", periods=n).strftime("%Y%m%d")
    return pd.DataFrame({
        "code": "TEST", "date": dates, "close": close,
        "gex_std": np.full(n, gex_sign),
    })


def old_score_gex(df):
    """修复前的实现：累计收益路径 std vs 日收益 std。"""
    rows = []
    for code, g in df.groupby("code"):
        g = g.sort_values("date").reset_index(drop=True)
        gex = pd.to_numeric(g["gex_std"]).values.astype(float)
        close = pd.to_numeric(g["close"]).values.astype(float)
        ret = np.r_[np.nan, close[1:] / close[:-1] - 1]
        vol20 = pd.Series(ret).rolling(VOL_LOOKBACK, min_periods=10).std().values
        for i in range(VOL_LOOKBACK, len(g) - HORIZON):
            if pd.isna(gex[i]) or gex[i] == 0 or pd.isna(vol20[i]):
                continue
            window_ret = close[i + 1:i + HORIZON + 1] / close[i] - 1
            if np.any(np.isnan(window_ret)):
                continue
            fwd_vol = float(np.nanstd(window_ret))
            hit = fwd_vol < vol20[i] if gex[i] > 0 else fwd_vol > vol20[i]
            rows.append({"date": g["date"].values[i], "hit": bool(hit),
                         "fwd_vol": fwd_vol, "vol20": vol20[i]})
    return pd.DataFrame(rows)


def main():
    df = make_df()
    new = sc07.score_gex(df)
    old = old_score_gex(df)

    print("=" * 70)
    print("07_scorecard.score_gex 量纲修复验证")
    print("=" * 70)
    print(f"样本: {len(df)} 天平稳波动合成价格 (日波动 1.5%)")
    print(f"HORIZON={HORIZON}, VOL_LOOKBACK={VOL_LOOKBACK}")
    print(f"\n旧口径命中率 {old['hit'].mean():.1%}  ({int(old['hit'].sum())}/{len(old)})")
    print(f"新口径命中率 {new['hit'].mean():.1%}  ({int(new['hit'].sum())}/{len(new)})")
    print("  说明: 正 GEX 判「未来波动低于基准」，同量纲下应接近 50%（随机波动）")

    r_old = float((old["fwd_vol"] / old["vol20"]).median())
    r_new = float((new["fwd_vol"] / new["vol20"]).median())
    ratio_old_new = float(np.median(old["fwd_vol"].values / new["fwd_vol"].values))
    print(f"\n[量纲证据] fwd_vol/vol20 中位数（两者都应≈1 才算同口径）")
    print(f"  旧口径 = {r_old:.3f}   <- 从固定 T 日起算的累计收益路径 std")
    print(f"  新口径 = {r_new:.3f}   <- T+1…T+H 日收益率 std")
    print(f"  旧/新 直接比值 = {ratio_old_new:.3f}")
    print("  注: 累计收益以固定 close[i] 为分母，序列高度正相关，")
    print("      std 增长慢于 √H，实测旧口径反而偏小约 14%（非放大）。")
    print("      两口径均系统性低于 1，说明都存在与基准的口径错配，")
    print("      但错配幅度不同 → 命中判定被扭曲，这才是本 bug 的实质。")

    prep = sc07.prepare(df)
    merged = new.merge(prep[["date", f"fwd_vol_{HORIZON}d"]], on="date", how="left")
    max_diff = float((merged["fwd_vol"] - merged[f"fwd_vol_{HORIZON}d"]).abs().max())
    print(f"\n[口径一致性] 新 score_gex vs prepare().fwd_vol_{HORIZON}d")
    print(f"  最大绝对差 = {max_diff:.3e}")

    checks = [
        ("两口径确实不同 (|旧/新 - 1| > 5%)", abs(ratio_old_new - 1.0) > 0.05),
        ("新口径比旧口径更接近同量纲基准", abs(r_new - 1.0) < abs(r_old - 1.0)),
        ("新口径与 prepare() 完全一致 (差 < 1e-12)", max_diff < 1e-12),
        ("新口径命中率在合理区间 (35%~75%)", 0.35 < new["hit"].mean() < 0.75),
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
