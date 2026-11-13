"""05_validate_leadlag.py

最短链领先性验证：标的自身期权特征 -> 标的现货未来收益/波动。
样本不足时友好跳过，不报错；历史够了自动输出统计结论。

输出：
- data/validation/leadlag_report_{date}.xlsx（多sheet）
- 控制台摘要

不做：
- 不出交易信号；
- 不承诺预测准确率。
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy import stats

SCRIPT_VERSION = "0.1.1"

MIN_DAYS_FOR_GROUP = 60
MIN_DAYS_FOR_REGRESSION = 120
MIN_DAYS_FOR_WALKFORWARD = 200

HORIZONS = [5, 20]

# 市场基准（用于回归控制变量）
MARKET_CODE = "510500"


def _load_thresholds(strict: bool = False) -> None:
    """v0.1.1: 门槛/窗口/基准从 settings.json 读取（此前硬编码）。

    顶层导入用宽松模式（update_map.py 会 exec 顶层）；
    run() 入口用严格模式，坏配置直接抛错。
    注意 HORIZONS 变化会改变 TARGETS 列名，故一并重算。
    """
    global MIN_DAYS_FOR_GROUP, MIN_DAYS_FOR_REGRESSION, MIN_DAYS_FOR_WALKFORWARD
    global HORIZONS, TARGETS, MARKET_CODE
    _here = str(Path(__file__).resolve().parent)
    if _here not in sys.path:
        sys.path.insert(0, _here)
    from common.config import load_settings, load_settings_strict, get_threshold
    s = load_settings_strict() if strict else load_settings()
    MIN_DAYS_FOR_GROUP = int(get_threshold(s, "min_days_for_group", MIN_DAYS_FOR_GROUP))
    MIN_DAYS_FOR_REGRESSION = int(get_threshold(s, "min_days_for_regression", MIN_DAYS_FOR_REGRESSION))
    MIN_DAYS_FOR_WALKFORWARD = int(get_threshold(s, "min_days_for_walkforward", MIN_DAYS_FOR_WALKFORWARD))
    HORIZONS = list(get_threshold(s, "horizons", HORIZONS))
    TARGETS = ([f"fwd_ret_{h}d" for h in HORIZONS]
               + [f"fwd_vol_{h}d" for h in HORIZONS]
               + [f"fwd_mdd_{h}d" for h in HORIZONS])
    MARKET_CODE = str((s.get("market", {}) or {}).get("code", MARKET_CODE))


_load_thresholds()

# 参与检验的特征（原值，分位可选）
BASE_FEATURES = [
    "atm_iv", "hv", "iv_hv_ratio", "pcr_oi", "gex_std",
    "dist_put_pct", "dist_call_pct", "skew_near", "term_near_far",
    "chg", "ret5", "ret20", "ret60", "volratio", "turnover", "mainnet", "ma5dist",
]
# ============ MODULE_INFO（update_map.py 读取，勿删）============
MODULE_INFO = {
    "name": "05_validate_leadlag.py",
    "version": SCRIPT_VERSION,
    "inputs": ["data/features/features_history.parquet"],
    "outputs": ["data/validation/leadlag_report_{date}.xlsx"],
    "key_functions": [
        "build_targets", "group_test", "regression_test",
        "event_study", "walk_forward", "sample_size_check",
    ],
    "known_pitfalls": [
        "样本<60天友好跳过，退出码0，不阻断",
        "样本不足只输出sample_size+status两个sheet",
        "build_targets用T+1到T+h收盘价，不含T日，避免未来函数",
        "分组60天，回归120天，walkforward200天",
    ],
}
# ================================================================

def _safe_num(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def build_targets(df: pd.DataFrame) -> pd.DataFrame:
    """按 code 分组，计算未来收益/波动/最大回撤。
    不引入未来函数：future_ret_hd 用到 t+h 的 close，但只在验证阶段评估，不进入信号。
    """
    df = df.copy()
    df = df.sort_values(["code", "date"]).reset_index(drop=True)
    close = _safe_num(df["close"])

    for h in HORIZONS:
        df[f"fwd_ret_{h}d"] = np.nan
        df[f"fwd_vol_{h}d"] = np.nan
        df[f"fwd_mdd_{h}d"] = np.nan

    for code, g in df.groupby("code"):
        idx = g.index
        c = _safe_num(g["close"]).values.astype(float)
        n = len(c)
        for h in HORIZONS:
            for i in range(n - h):
                window = c[i + 1:i + h + 1]
                if np.any(np.isnan(window)) or np.isnan(c[i]) or c[i] <= 0:
                    continue
                df.at[idx[i], f"fwd_ret_{h}d"] = window[-1] / c[i] - 1
                rets = window / np.r_[c[i], window[:-1]] - 1
                df.at[idx[i], f"fwd_vol_{h}d"] = float(np.nanstd(rets))
                peak = np.maximum.accumulate(np.r_[c[i], window])
                dd = (np.r_[c[i], window] - peak) / peak
                df.at[idx[i], f"fwd_mdd_{h}d"] = float(np.nanmin(dd))
    return df


def sample_size_check(df: pd.DataFrame) -> pd.DataFrame:
    info = df.groupby("code").agg(
        days=("date", "nunique"),
        has_option=("has_option", "max"),
    ).reset_index()
    info["usable_for_group"] = info["days"] >= MIN_DAYS_FOR_GROUP
    info["usable_for_regression"] = info["days"] >= MIN_DAYS_FOR_REGRESSION
    info["usable_for_walkforward"] = info["days"] >= MIN_DAYS_FOR_WALKFORWARD
    return info


def group_test(df: pd.DataFrame, feature: str, target: str, n_groups: int = 5) -> Optional[Dict]:
    sub = df[[feature, target]].dropna().copy()
    if len(sub) < MIN_DAYS_FOR_GROUP or sub[feature].nunique() < n_groups:
        return None
    try:
        sub["grp"] = pd.qcut(sub[feature], n_groups, labels=False, duplicates="drop")
    except Exception:
        return None
    if sub["grp"].nunique() < 2:
        return None

    rows = []
    for g, gdf in sub.groupby("grp"):
        rows.append({
            "group": int(g),
            "n": int(len(gdf)),
            "mean": float(gdf[target].mean()),
            "median": float(gdf[target].median()),
            "winrate": float((gdf[target] > 0).mean()),
        })
    detail = pd.DataFrame(rows).sort_values("group")
    if len(detail) < 2:
        return None

    top = detail.iloc[-1]
    bot = detail.iloc[0]
    spread = top["mean"] - bot["mean"]

    top_vals = sub[sub["grp"] == detail["group"].max()][target].values
    bot_vals = sub[sub["grp"] == detail["group"].min()][target].values
    if len(top_vals) >= 5 and len(bot_vals) >= 5:
        t, p = stats.ttest_ind(top_vals, bot_vals, equal_var=False)
    else:
        t, p = np.nan, np.nan

    if len(detail) >= 3:
        rho, _ = stats.spearmanr(detail["group"], detail["mean"])
    else:
        rho = np.nan

    return {
        "feature": feature, "target": target, "n": int(len(sub)),
        "top_mean": round(top["mean"], 6),
        "bot_mean": round(bot["mean"], 6),
        "spread": round(spread, 6),
        "ttest_t": round(float(t), 3) if pd.notna(t) else None,
        "ttest_p": round(float(p), 4) if pd.notna(p) else None,
        "spearman": round(float(rho), 3) if pd.notna(rho) else None,
        "monotonic": bool(pd.notna(rho) and abs(rho) >= 0.8),
        "detail": detail,
    }


def _ols(y: np.ndarray, X: np.ndarray) -> Tuple[np.ndarray, np.ndarray, float, int]:
    """普通最小二乘，返回 β, t值, R², n。不引入 statsmodels。"""
    n, k = X.shape
    if n <= k + 1:
        return np.full(k, np.nan), np.full(k, np.nan), np.nan, n
    XtX = X.T @ X
    try:
        XtX_inv = np.linalg.inv(XtX)
    except np.linalg.LinAlgError:
        return np.full(k, np.nan), np.full(k, np.nan), np.nan, n
    beta = XtX_inv @ X.T @ y
    resid = y - X @ beta
    rss = float(resid.T @ resid)
    tss = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - rss / tss if tss > 0 else np.nan
    dof = n - k
    sigma2 = rss / dof if dof > 0 else np.nan
    if pd.isna(sigma2) or sigma2 <= 0:
        return beta, np.full(k, np.nan), r2, n
    cov = sigma2 * XtX_inv
    se = np.sqrt(np.diag(cov))
    tvals = beta / se
    return beta, tvals, r2, n


def regression_test(df: pd.DataFrame, feature: str, target: str, market_target: str) -> Optional[Dict]:
    cols = [feature, target, market_target]
    sub = df[cols].dropna().copy()
    if len(sub) < MIN_DAYS_FOR_REGRESSION:
        return None
    y = sub[target].values.astype(float)
    X = np.column_stack([
        np.ones(len(sub)),
        sub[feature].values.astype(float),
        sub[market_target].values.astype(float),
    ])
    beta, tvals, r2, n = _ols(y, X)
    if pd.isna(beta[0]):
        return None
    return {
        "feature": feature, "target": target, "n": n,
        "beta_feature": round(float(beta[1]), 6),
        "t_feature": round(float(tvals[1]), 3) if pd.notna(tvals[1]) else None,
        "beta_market": round(float(beta[2]), 6),
        "t_market": round(float(tvals[2]), 3) if pd.notna(tvals[2]) else None,
        "r2": round(float(r2), 4) if pd.notna(r2) else None,
    }


def event_study(df: pd.DataFrame, target: str) -> Optional[pd.DataFrame]:
    if "wall_state" not in df.columns:
        return None
    events = ["破PutWall", "破CallWall", "钉区间"]
    rows = []
    for ev in events:
        ev_mask = df["wall_state"] == ev
        ctrl_mask = df["wall_state"] != ev
        if ev_mask.sum() < 10:
            continue
        ev_vals = df.loc[ev_mask, target].dropna().values
        ctrl_vals = df.loc[ctrl_mask, target].dropna().values
        if len(ev_vals) < 5 or len(ctrl_vals) < 5:
            continue
        t, p = stats.ttest_ind(ev_vals, ctrl_vals, equal_var=False)
        rows.append({
            "event": ev, "target": target,
            "n_event": int(len(ev_vals)),
            "mean_event": round(float(np.mean(ev_vals)), 6),
            "mean_control": round(float(np.mean(ctrl_vals)), 6),
            "diff": round(float(np.mean(ev_vals) - np.mean(ctrl_vals)), 6),
            "ttest_t": round(float(t), 3) if pd.notna(t) else None,
            "ttest_p": round(float(p), 4) if pd.notna(p) else None,
        })
    return pd.DataFrame(rows) if rows else None


def walk_forward(df: pd.DataFrame, feature: str, target: str, market_target: str) -> Optional[pd.DataFrame]:
    """滚动窗口：用过去W天训练，未来V天验证，输出IC时间序列。
    简化版：IC = Spearman(feature, target)，看稳定性。
    """
    sub = df[[feature, target, "date"]].dropna().sort_values("date").reset_index(drop=True)
    if len(sub) < MIN_DAYS_FOR_WALKFORWARD:
        return None
    W, V, step = 120, 20, 20
    rows = []
    i = W
    while i + V <= len(sub):
        train = sub.iloc[i - W:i]
        valid = sub.iloc[i:i + V]
        ic_train, _ = stats.spearmanr(train[feature], train[target])
        ic_valid, _ = stats.spearmanr(valid[feature], valid[target])
        rows.append({
            "start_date": str(valid["date"].iloc[0]),
            "ic_train": round(float(ic_train), 4) if pd.notna(ic_train) else None,
            "ic_valid": round(float(ic_valid), 4) if pd.notna(ic_valid) else None,
            "n_train": int(len(train)),
            "n_valid": int(len(valid)),
        })
        i += step
    return pd.DataFrame(rows) if rows else None


def run(features_dir: str, output_dir: str, data_date: str) -> int:
    # v0.1.1: 业务入口严格校验配置
    _load_thresholds(strict=True)
    feat_path = Path(features_dir)
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    history_file = feat_path / "features_history.parquet"
    if not history_file.exists():
        print(f"[错误] 未找到历史特征库: {history_file}，先跑 03")
        return 1

    df = pd.read_parquet(history_file)
    if df.empty:
        print("[提示] 历史特征为空，05 无法验证")
        return 0

    n_days_total = df["date"].nunique()
    print(f"[输入] 历史特征 {len(df)} 行 / {n_days_total} 个交易日")

    info = sample_size_check(df)
    print("\n[样本量]")
    print(info.to_string(index=False))

    enough = info[info["usable_for_group"]]
    if enough.empty:
        print(f"\n[提示] 所有标的样本 < {MIN_DAYS_FOR_GROUP} 天，05 暂不输出统计结论。")
        print(f"       当前最多 {int(info['days'].max())} 天，请继续每天跑 03 累积历史。")
        _write_placeholder(out_path, data_date, info, n_days_total)
        return 0

    print(f"\n[继续] {len(enough)} 个标的样本足够做分组检验")

    df = build_targets(df)

    a_df = df[df["has_option"] == 1].copy()
    if a_df.empty:
        print("[提示] 没有 has_option=1 的标的，05 无对象可验证")
        _write_placeholder(out_path, data_date, info, n_days_total)
        return 0

    a_codes = a_df["code"].unique().tolist()
    print(f"[标的] A区 {len(a_codes)} 个: {a_codes}")

    features = [f for f in BASE_FEATURES if f in a_df.columns]
    print(f"[特征] {len(features)} 个: {features}")

    # 1. 分组检验
    print("\n[1/4] 分组检验 ...")
    group_rows = []
    group_details = []
    for code in a_codes:
        sub = a_df[a_df["code"] == code]
        if sub["date"].nunique() < MIN_DAYS_FOR_GROUP:
            continue
        for feat in features:
            for tgt in TARGETS:
                if tgt not in sub.columns or sub[tgt].notna().sum() < MIN_DAYS_FOR_GROUP:
                    continue
                r = group_test(sub, feat, tgt)
                if r:
                    r["code"] = code
                    detail = r.pop("detail")
                    group_rows.append(r)
                    detail["code"] = code
                    detail["feature"] = feat
                    detail["target"] = tgt
                    group_details.append(detail)
    group_df = pd.DataFrame(group_rows)
    if not group_df.empty:
        group_df = group_df[["code", "feature", "target", "n", "top_mean", "bot_mean",
                             "spread", "ttest_t", "ttest_p", "spearman", "monotonic"]]
    print(f"  完成，{len(group_df)} 条")

    # 2. 回归检验
    print("\n[2/4] 回归检验 ...")
    mkt = a_df[a_df["code"] == MARKET_CODE]
    reg_rows = []
    if not mkt.empty:
        for code in a_codes:
            if code == MARKET_CODE:
                continue
            sub = a_df[a_df["code"] == code]
            if sub["date"].nunique() < MIN_DAYS_FOR_REGRESSION:
                continue
            merged = sub.merge(
                mkt[["date"] + [f"fwd_ret_{h}d" for h in HORIZONS]],
                on="date", suffixes=("", "_mkt"), how="inner"
            )
            if merged.empty:
                continue
            for feat in features:
                for h in HORIZONS:
                    tgt = f"fwd_ret_{h}d"
                    mkt_tgt = f"fwd_ret_{h}d_mkt"
                    if tgt not in merged.columns or mkt_tgt not in merged.columns:
                        continue
                    r = regression_test(merged, feat, tgt, mkt_tgt)
                    if r:
                        r["code"] = code
                        reg_rows.append(r)
    reg_df = pd.DataFrame(reg_rows)
    if not reg_df.empty:
        reg_df = reg_df[["code", "feature", "target", "n", "beta_feature", "t_feature",
                         "beta_market", "t_market", "r2"]]
    print(f"  完成，{len(reg_df)} 条")

    # 3. 事件研究
    print("\n[3/4] 事件研究 ...")
    ev_rows = []
    for code in a_codes:
        sub = a_df[a_df["code"] == code]
        if sub["date"].nunique() < MIN_DAYS_FOR_GROUP:
            continue
        for h in HORIZONS:
            for tgt in [f"fwd_ret_{h}d", f"fwd_vol_{h}d"]:
                r = event_study(sub, tgt)
                if r is not None and not r.empty:
                    r["code"] = code
                    ev_rows.append(r)
    ev_df = pd.concat(ev_rows, ignore_index=True) if ev_rows else pd.DataFrame()
    if not ev_df.empty:
        ev_df = ev_df[["code", "event", "target", "n_event", "mean_event",
                       "mean_control", "diff", "ttest_t", "ttest_p"]]
    print(f"  完成，{len(ev_df)} 条")

    # 4. Walk-forward
    print("\n[4/4] Walk-forward ...")
    wf_rows = []
    for code in a_codes:
        sub = a_df[a_df["code"] == code]
        if sub["date"].nunique() < MIN_DAYS_FOR_WALKFORWARD:
            continue
        for feat in features:
            for h in HORIZONS:
                tgt = f"fwd_ret_{h}d"
                if tgt not in sub.columns:
                    continue
                wf = walk_forward(sub, feat, tgt, None)
                if wf is not None and not wf.empty:
                    wf["code"] = code
                    wf["feature"] = feat
                    wf["target"] = tgt
                    wf_rows.append(wf)
    wf_df = pd.concat(wf_rows, ignore_index=True) if wf_rows else pd.DataFrame()
    print(f"  完成，{len(wf_df)} 条")

    # 输出
    out_file = out_path / f"leadlag_report_{data_date}.xlsx"
    with pd.ExcelWriter(out_file, engine="openpyxl") as writer:
        info.to_excel(writer, sheet_name="sample_size", index=False)
        if not group_df.empty:
            group_df.to_excel(writer, sheet_name="group_summary", index=False)
        if group_details:
            pd.concat(group_details, ignore_index=True).to_excel(
                writer, sheet_name="group_detail", index=False
            )
        if not reg_df.empty:
            reg_df.to_excel(writer, sheet_name="regression", index=False)
        if not ev_df.empty:
            ev_df.to_excel(writer, sheet_name="event_study", index=False)
        if not wf_df.empty:
            wf_df.to_excel(writer, sheet_name="walk_forward", index=False)

    print(f"\n[OK] 验证报告 -> {out_file}")

    # 摘要
    print("\n" + "=" * 60)
    print("摘要")
    print("=" * 60)
    if not group_df.empty:
        sig = group_df[
            (group_df["ttest_p"].notna()) &
            (group_df["ttest_p"] < 0.05) &
            (group_df["spread"].abs() > 0)
        ].sort_values("ttest_t", key=lambda x: x.abs(), ascending=False)
        print(f"分组检验显著（p<0.05）：{len(sig)} 条")
        if not sig.empty:
            print(sig.head(10).to_string(index=False))
    else:
        print("分组检验：无结果")

    if not reg_df.empty:
        sig_reg = reg_df[
            (reg_df["t_feature"].notna()) &
            (reg_df["t_feature"].abs() > 2)
        ].sort_values("t_feature", key=lambda x: x.abs(), ascending=False)
        print(f"\n回归显著（|t|>2）：{len(sig_reg)} 条")
        if not sig_reg.empty:
            print(sig_reg.head(10).to_string(index=False))
    else:
        print("回归检验：无结果")

    if not ev_df.empty:
        sig_ev = ev_df[(ev_df["ttest_p"].notna()) & (ev_df["ttest_p"] < 0.05)]
        print(f"\n事件研究显著（p<0.05）：{len(sig_ev)} 条")
        if not sig_ev.empty:
            print(sig_ev.head(10).to_string(index=False))
    else:
        print("事件研究：无结果或事件太少")

    if not wf_df.empty:
        stable = wf_df.groupby(["code", "feature", "target"]).agg(
            n_windows=("ic_valid", "count"),
            ic_valid_mean=("ic_valid", "mean"),
            ic_valid_std=("ic_valid", "std"),
        ).reset_index()
        stable["stable"] = (stable["ic_valid_mean"].abs() > 0.05) & (stable["ic_valid_std"] < 0.15)
        print(f"\nWalk-forward 稳定组合：{int(stable['stable'].sum())} / {len(stable)}")
        if stable["stable"].any():
            print(stable[stable["stable"]].head(10).to_string(index=False))

    print("\n[提示] 这是简化版验证。正式使用前需要：样本外walk-forward、成本后检验、参数敏感性。")
    return 0


def _write_placeholder(out_path: Path, data_date: str, info: pd.DataFrame, n_days: int):
    out_file = out_path / f"leadlag_report_{data_date}.xlsx"
    with pd.ExcelWriter(out_file, engine="openpyxl") as writer:
        info.to_excel(writer, sheet_name="sample_size", index=False)
        pd.DataFrame([{
            "status": "样本不足",
            "n_days": n_days,
            "min_required": MIN_DAYS_FOR_GROUP,
            "message": f"当前 {n_days} 天，至少需要 {MIN_DAYS_FOR_GROUP} 天",
        }]).to_excel(writer, sheet_name="status", index=False)
    print(f"[OK] 占位报告 -> {out_file}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--features-dir", default="data/features")
    parser.add_argument("--output-dir", default="data/validation")
    args = parser.parse_args()
    sys.exit(run(args.features_dir, args.output_dir, args.date))


if __name__ == "__main__":
    main()