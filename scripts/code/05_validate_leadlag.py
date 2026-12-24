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

SCRIPT_VERSION = "0.2.3"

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
    # v0.1.2: 两融作为解释变量进检验。此前 0.60 否决阈值是主观设定、
    # 从未验证——「拥有一票否决权却不受检验」在逻辑上不对称。纳入后
    # 样本够 60 天即自动做分组检验/回归/事件研究，用证据决定其权重。
    # 列由 03 v0.4.3 注入；run() 里 `f in a_df.columns` 过滤，缺列自动跳过。
    "margin_deleverage_5d",
]

# ============================================================
# B区（无自身期权的标的）代理假设验证 —— P1.5 / H1-H4（v0.2.0）
#
# 背景（用户 2026-11-29 澄清）：用户直觉认为宽基期权可代理无期权标的，
# 并希望系统验证该因果与传导路径。CHANGELOG:3627 起早已设计 P1.5，
# 定义了 H1-H4 四个假设与「不可跳步」的验证顺序：
#   存在性 → 前瞻性 → 准确性
# 但 v0.1.2 之前 run() 硬编码 `has_option == 1`，B区从未进过任何检验。
# 本节补上该路径。
#
# 关键约束（照抄原设计，不得违反）：
#   「A区链显著不代表 B区链显著，两条链必须独立验证，禁止外推」
# ============================================================

# B区代理特征：03 已算好落盘，此前从未参与检验
BADGE_FEATURES = [
    "proxy_gamma_score",   # 代理Gamma符号分（H1 自变量）
    "proxy_wall_score",    # 代理墙分数（H2 用连续值比分类更有功效）
    "proxy_wall_state",    # 代理墙状态（H2 分类自变量）
    "proxy_skew",          # 加权Skew（H3）
    "proxy_pcr",           # 加权PCR（H3）
    "proxy_gamma_env",     # Gamma环境文字标签（备用）
]

# H1-H4 门槛（照抄原设计 CHANGELOG:3643-3670）
HYPOTHESIS_THRESHOLDS = {
    "H1_min_n_per_group": 20,      # 每组 n≥20（约40+交易日）
    "H1_p": 0.05,
    "H2_min_n_per_group": 20,
    "H2_p": 0.05,
    "H3_min_days": 60,
    "H3_abs_spearman": 0.8,
    "H3_p": 0.05,
    "H4_min_days": 200,
    "H4_ic_std_max": 0.15,
    "H4_walk_window": 120,
    "H4_walk_valid": 20,
    "H4_walk_step": 20,
}
# ============ MODULE_INFO（update_map.py 读取，勿删）============
MODULE_INFO = {
    "name": "05_validate_leadlag.py",
    "version": SCRIPT_VERSION,
    "inputs": ["data/features/features_history.parquet"],
    "outputs": ["data/validation/leadlag_report_{date}.xlsx"],
    "key_functions": [
        "build_targets", "group_test", "regression_test",
        "event_study", "walk_forward", "sample_size_check",
        "lag_scan", "strict_lag_verdict", "_bh_fdr",
    ],
    "known_pitfalls": [
        "样本<60天友好跳过，退出码0，不阻断",
        "样本不足只输出sample_size+status两个sheet",
        "build_targets用T+1到T+h收盘价，不含T日，避免未来函数",
        "分组60天，回归120天，walkforward200天",
        "v0.2.3(E5): 提前量扫描配对数原跨标的求和当n（5标的×60日虚增成300日），"
        "既骗过样本门槛又压低Bonferroni临界值；现lag_scan聚合与strict_lag_verdict"
        "统一取跨标的最大值（单标的有效配对日数口径）",
        "v0.2.3(E5): 严格判定新增「峰值滞后」条件——峰值必须落在lag>0，"
        "lag=0同期相关不构成领先证据；此前峰值在lag0也可能判「支持领先」",
        "v0.2.3(N4): 全部feature×target×lag档是一个检验家族，显著性判定改用"
        "BH-FDR校正后p（_bh_fdr，Benjamini-Hochberg 标准实现），Bonferroni临界值保留为对照列"
        "rho_critical，新增p_adj_peak列；无p_median列时退回Bonferroni口径。"
        "判定由四条变五条，个别原「支持领先」结论可能收紧",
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


def _welch(a: pd.Series, b: pd.Series):
    """Welch t 检验，返回 (t, p_approx)。不引 scipy，用正态近似。

    n 小时 p 值仅供参考，真正结论以 n 门槛为准（原设计已定 n≥20）。

    ⚠ **重要局限（务必在报告中体现）**：
    本检验假设观测独立，但实际数据违反该假设——
      (1) 同一标的相邻交易日的 fwd_ret_5d 窗口重叠4天，天然强自相关；
      (2) 同一交易日内 16 个 B区标的共享大盘 beta，横截面也非独立。
    因此**真实有效样本远小于名义 n，p 值系统性偏乐观**。
    结论解读应以「n 门槛 + 效应量方向」为主，p 值只作辅助参考。
    这一点与本系统对相关类检验的既有口径一致（相关类检验的 n 被高估）。
    """
    from math import erf, sqrt
    a = pd.to_numeric(a, errors="coerce").dropna()
    b = pd.to_numeric(b, errors="coerce").dropna()
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return float("nan"), float("nan")
    v1, v2 = a.var(ddof=1), b.var(ddof=1)
    se = sqrt(v1 / n1 + v2 / n2) if (v1 + v2) > 0 else 0.0
    if se <= 0:
        return float("nan"), float("nan")
    t = (a.mean() - b.mean()) / se
    # 正态近似双侧 p
    p = 2 * (1 - 0.5 * (1 + erf(abs(t) / sqrt(2))))
    return float(t), float(p)


def _spearman(x: pd.Series, y: pd.Series):
    """Spearman 秩相关，返回 (rho, p_approx)。"""
    from math import erf, sqrt
    d = pd.concat([pd.to_numeric(x, errors="coerce"),
                   pd.to_numeric(y, errors="coerce")], axis=1).dropna()
    n = len(d)
    if n < 5:
        return float("nan"), float("nan"), n
    rx = d.iloc[:, 0].rank()
    ry = d.iloc[:, 1].rank()
    rho = float(rx.corr(ry))
    if not np.isfinite(rho):
        return float("nan"), float("nan"), n
    # t 近似
    if abs(rho) >= 1:
        return rho, 0.0, n
    t = rho * sqrt((n - 2) / (1 - rho ** 2))
    p = 2 * (1 - 0.5 * (1 + erf(abs(t) / sqrt(2))))
    return rho, float(p), n


def test_h1(b_df: pd.DataFrame) -> Dict:
    """H1（存在性·方向）：proxy_gamma_score 符号 → B区 fwd_ret_5d。

    原设计门槛：每组 n≥20；p<0.05；正Gamma组收益不低于负Gamma组。

    v0.2.0 双口径（用户 2026-11-29 选定「丙」）：
    **发现的结构性问题**——proxy_gamma_score 在横截面上近乎常数：
    实测 15 天中 13 天全部标的同号（正148/负1），因为 A 区 near_gex 符号
    高度同步（GEX 受大盘波动率状态驱动）。这使「正组 vs 负组」的分组检验
    在名义 n 上看似有样本，实际信息量极低。

    故拆两种口径分别报告，测的是两个不同问题：
      **时序口径**（原设计）：全市场 Gamma 转负的那些天，B区后续收益是否更差。
        测「什么时候进」。信息来自跨日状态切换。
      **截面口径**（新增）：同一天内，Gamma 更正的那些标的，后续收益是否更好。
        测「选哪个标的」。信息只来自标的分歧日——同号日不贡献信息。

    两者都可能因样本不足判不出，但**不能用「未检出」掩盖「样本没信息」**，
    故分别给出「有信息量的天数/组数」，让读者自己判断可信度。
    """
    th = HYPOTHESIS_THRESHOLDS
    out = {"hypothesis": "H1", "desc": "proxy_gamma_score符号 → B区 fwd_ret_5d",
           "status": "样本不足", "n_pos": 0, "n_neg": 0, "n_days": 0,
           "mean_pos": None, "mean_neg": None, "diff": None,
           "t": None, "p": None, "pass": False, "note": "",
           # 双口径明细
           "ts_status": "", "ts_note": "",
           "cs_status": "", "cs_note": "", "cs_info_days": 0}
    if "proxy_gamma_score" not in b_df.columns or "fwd_ret_5d" not in b_df.columns:
        out["note"] = "缺 proxy_gamma_score 或 fwd_ret_5d 列"
        return out

    d = b_df.dropna(subset=["proxy_gamma_score", "fwd_ret_5d"]).copy()
    out["n_days"] = int(d["date"].nunique()) if "date" in d.columns else 0

    # ---------- 口径一：时间序列（原设计）----------
    pos = d[d["proxy_gamma_score"] > 0]["fwd_ret_5d"]
    neg = d[d["proxy_gamma_score"] < 0]["fwd_ret_5d"]
    out["n_pos"], out["n_neg"] = int(len(pos)), int(len(neg))
    if len(pos) and len(neg):
        out["mean_pos"], out["mean_neg"] = float(pos.mean()), float(neg.mean())
        out["diff"] = float(pos.mean() - neg.mean())
        t, p = _welch(pos, neg)
        out["t"], out["p"] = t, p

    # 横截面离散度：每日 gamma_score 的标准差为 0 说明该日无信息
    per_day = d.groupby("date")["proxy_gamma_score"].agg(["std", "nunique", "mean"])
    info_days = int(((per_day["std"].fillna(0) > 0) &
                     (per_day["nunique"] >= 2)).sum())
    out["cs_info_days"] = info_days
    same_sign_days = int(((per_day["mean"] > 0) &
                          (per_day["std"].fillna(0) == 0)).sum()
                         + ((per_day["mean"] < 0) &
                            (per_day["std"].fillna(0) == 0)).sum())

    n_ok = min(len(pos), len(neg)) >= th["H1_min_n_per_group"]
    ts_pass = False
    if not (len(pos) and len(neg)):
        out["ts_status"] = "不可检验"
        out["ts_note"] = f"某一组为空（正{len(pos)}/负{len(neg)}）"
    elif not n_ok:
        out["ts_status"] = "样本不足"
        out["ts_note"] = (f"每组需 n≥{th['H1_min_n_per_group']}，"
                          f"现有 正{len(pos)}/负{len(neg)}；"
                          f"且 {same_sign_days}/{out['n_days']} 天全标的同号，"
                          f"负组仅靠少数分歧日撑起，代表性不足")
    elif out["p"] is not None and np.isfinite(out["p"]) and out["p"] < th["H1_p"] and out["diff"] >= 0:
        out["ts_status"] = "通过"
        ts_pass = True
        out["ts_note"] = "方向符合预期且显著"
    else:
        out["ts_status"] = "未通过"
        out["ts_note"] = (f"p={out['p']:.3f}（需<{th['H1_p']}），"
                          f"差值 {out['diff']:+.4f}"
                          + ("；方向相反" if out["diff"] < 0 else ""))

    # ---------- 口径二：横截面（新增）----------
    # 只用「同日有分歧」的样本，做去均值后的跨标的比较，
    # 剔除当日市场共同涨跌（否则测的还是 beta 不是 Gamma 效应）。
    cs_ok = False
    if info_days < 3:
        out["cs_status"] = "样本不足"
        out["cs_note"] = (f"仅 {info_days} 天存在标的分歧（需≥3），"
                          f"其余 {same_sign_days} 天全标的同号、不贡献截面信息")
    else:
        # 逐日去均值：收益与 gamma 都减去当日均值 → 剔除共同因子
        dd = d[d["date"].isin(per_day[per_day["std"].fillna(0) > 0].index)].copy()
        dd["ret_dm"] = dd["fwd_ret_5d"] - dd.groupby("date")["fwd_ret_5d"].transform("mean")
        dd["gam_dm"] = dd["proxy_gamma_score"] - dd.groupby("date")["proxy_gamma_score"].transform("mean")
        rho, p, n = _spearman(dd["gam_dm"], dd["ret_dm"])
        out["cs_note"] = (f"分歧日 {info_days} 天、n={n}，"
                          f"去均值后 Spearman rho={rho:+.3f} p={p:.3f}")
        if np.isfinite(rho) and np.isfinite(p) and p < th["H1_p"] and rho > 0:
            out["cs_status"] = "通过"
            cs_ok = True
        elif np.isfinite(rho) and np.isfinite(p) and p < th["H1_p"] and rho <= 0:
            out["cs_status"] = "方向相反"
        else:
            out["cs_status"] = "未通过"

    # ---------- 汇总 ----------
    out["pass"] = ts_pass or cs_ok
    if out["pass"]:
        out["status"] = "通过（" + ("时序" if ts_pass else "") + \
                        ("+截面" if ts_pass and cs_ok else ("截面" if cs_ok else "")) + "）"
    elif out["ts_status"] in ("样本不足", "不可检验") or out["cs_status"] == "样本不足":
        out["status"] = "样本不足"
    else:
        out["status"] = "未通过"

    out["note"] = (f"时序[{out['ts_status']}] {out['ts_note']}；"
                   f"截面[{out['cs_status']}] {out['cs_note']}")
    return out


def test_h2(b_df: pd.DataFrame) -> Dict:
    """H2（存在性·波动）：proxy_wall_state 与 B区 fwd_vol_5d 相关。

    原设计门槛：每组 n≥20；p<0.05；破位组波动高于钉区间组。
    """
    th = HYPOTHESIS_THRESHOLDS
    out = {"hypothesis": "H2", "desc": "proxy_wall_state → B区 fwd_vol_5d",
           "status": "样本不足", "n_break": 0, "n_pin": 0, "n_days": 0,
           "mean_break": None, "mean_pin": None, "diff": None,
           "t": None, "p": None, "pass": False, "note": "",
           "ts_status": "", "ts_note": "", "cs_status": "", "cs_note": "",
           "cs_info_days": 0}
    if "proxy_wall_state" not in b_df.columns or "fwd_vol_5d" not in b_df.columns:
        out["note"] = "缺 proxy_wall_state 或 fwd_vol_5d 列"
        return out

    d = b_df.dropna(subset=["proxy_wall_state", "fwd_vol_5d"])
    out["n_days"] = int(d["date"].nunique()) if "date" in d.columns else 0
    st = d["proxy_wall_state"].astype(str)
    brk = d[st.str.contains("破位")]["fwd_vol_5d"]
    pin = d[st.str.contains("钉")]["fwd_vol_5d"]
    out["n_break"], out["n_pin"] = int(len(brk)), int(len(pin))
    if len(brk) == 0 or len(pin) == 0:
        out["note"] = f"分组为空（破位{len(brk)}/钉区间{len(pin)}）"
        return out
    out["mean_break"], out["mean_pin"] = float(brk.mean()), float(pin.mean())
    out["diff"] = float(brk.mean() - pin.mean())
    t, p = _welch(brk, pin)
    out["t"], out["p"] = t, p

    n_ok = min(len(brk), len(pin)) >= th["H2_min_n_per_group"]
    ts_pass = False
    if not n_ok:
        out["ts_status"] = "样本不足"
        out["ts_note"] = (f"每组需 n≥{th['H2_min_n_per_group']}，"
                          f"现有 破位{len(brk)}/钉区间{len(pin)}")
    elif p is not None and np.isfinite(p) and p < th["H2_p"] and out["diff"] > 0:
        out["ts_status"] = "通过"
        ts_pass = True
        out["ts_note"] = "破位组波动高于钉区间组且显著"
    else:
        out["ts_status"] = "未通过"
        out["ts_note"] = (f"p={p:.3f}（需<{th['H2_p']}），差值 {out['diff']:+.6f}"
                          + ("；方向相反" if out["diff"] <= 0 else ""))

    # 横截面口径：proxy_wall_score 是连续值，同日去均值后比波动
    cs_ok = False
    if "proxy_wall_score" in b_df.columns:
        dc = b_df.dropna(subset=["proxy_wall_score", "fwd_vol_5d"]).copy()
        per_day = dc.groupby("date")["proxy_wall_score"].agg(["std", "nunique"])
        info_days = int(((per_day["std"].fillna(0) > 0) &
                         (per_day["nunique"] >= 2)).sum())
        out["cs_info_days"] = info_days
        if info_days < 3:
            out["cs_status"] = "样本不足"
            out["cs_note"] = f"仅 {info_days} 天存在标的间分歧（需≥3）"
        else:
            dc = dc[dc["date"].isin(per_day[per_day["std"].fillna(0) > 0].index)]
            dc["v_dm"] = dc["fwd_vol_5d"] - dc.groupby("date")["fwd_vol_5d"].transform("mean")
            dc["w_dm"] = dc["proxy_wall_score"] - dc.groupby("date")["proxy_wall_score"].transform("mean")
            rho, pp, n2 = _spearman(dc["w_dm"], dc["v_dm"])
            out["cs_note"] = (f"分歧日 {info_days} 天、n={n2}，"
                              f"去均值后 rho={rho:+.3f} p={pp:.3f}"
                              f"（预期正：墙分越高波动越大）")
            if np.isfinite(rho) and np.isfinite(pp) and pp < th["H2_p"] and rho > 0:
                out["cs_status"] = "通过"
                cs_ok = True
            elif np.isfinite(rho) and np.isfinite(pp) and pp < th["H2_p"] and rho <= 0:
                out["cs_status"] = "方向相反"
            else:
                out["cs_status"] = "未通过"
    else:
        out["cs_status"] = "不可检验"
        out["cs_note"] = "缺 proxy_wall_score 连续列"

    out["pass"] = ts_pass or cs_ok
    if out["pass"]:
        out["status"] = "通过"
    elif out["ts_status"] in ("样本不足",) or out["cs_status"] == "样本不足":
        out["status"] = "样本不足"
    else:
        out["status"] = "未通过"
    out["note"] = (f"时序[{out['ts_status']}] {out['ts_note']}；"
                   f"截面[{out['cs_status']}] {out['cs_note']}")
    return out


def test_h3(b_df: pd.DataFrame) -> Dict:
    """H3（前瞻性·单调）：proxy_skew / proxy_pcr 与 B区 fwd_ret_5d 单调相关。

    原设计门槛：n≥60 交易日；|Spearman|≥0.8 且 p<0.05。
    """
    th = HYPOTHESIS_THRESHOLDS
    out = {"hypothesis": "H3", "desc": "proxy_skew/proxy_pcr → B区 fwd_ret_5d",
           "status": "样本不足", "n_days": 0, "results": [],
           "pass": False, "note": ""}
    if "fwd_ret_5d" not in b_df.columns:
        out["note"] = "缺 fwd_ret_5d"
        return out
    n_days = int(b_df["date"].nunique()) if "date" in b_df.columns else 0
    out["n_days"] = n_days

    for feat in ("proxy_skew", "proxy_pcr"):
        if feat not in b_df.columns:
            continue
        rho, p, n = _spearman(b_df[feat], b_df["fwd_ret_5d"])
        out["results"].append({"feature": feat, "spearman": rho, "p": p, "n": n})

    if n_days < th["H3_min_days"]:
        out["note"] = f"需 n≥{th['H3_min_days']} 交易日，现有 {n_days}"
        return out
    hit = [r for r in out["results"]
           if np.isfinite(r["spearman"]) and abs(r["spearman"]) >= th["H3_abs_spearman"]
           and np.isfinite(r["p"]) and r["p"] < th["H3_p"]]
    if hit:
        out["status"] = "通过"
        out["pass"] = True
        out["note"] = f"{[r['feature'] for r in hit]} 达到 |rho|≥{th['H3_abs_spearman']}"
    else:
        out["status"] = "未通过"
        best = max(out["results"], key=lambda r: abs(r["spearman"] or 0)) if out["results"] else None
        out["note"] = (f"最高 |rho|={abs(best['spearman']):.3f}" if best else "无有效结果") + \
                      f"（需≥{th['H3_abs_spearman']}）"
    return out


def test_h4(b_df: pd.DataFrame, h1: Dict, h2: Dict, h3: Dict) -> Dict:
    """H4（准确性·稳定性）：H1-H3 显著项在 walk-forward 下 IC 稳定。

    原设计门槛：n≥200 交易日；ic_valid_mean 与 ic_train_mean 同号，ic_valid_std<0.15。
    依赖：H1-H3 至少一项通过。
    """
    th = HYPOTHESIS_THRESHOLDS
    out = {"hypothesis": "H4", "desc": "H1-H3显著项的walk-forward稳定性",
           "status": "前置未通过", "n_days": 0, "pass": False, "note": ""}
    n_days = int(b_df["date"].nunique()) if "date" in b_df.columns else 0
    out["n_days"] = n_days

    passed = [h for h in (h1, h2, h3) if h.get("pass")]
    if not passed:
        out["note"] = "H1-H3 均未通过，H4 按设计不再进行"
        return out
    if n_days < th["H4_min_days"]:
        out["status"] = "样本不足"
        out["note"] = (f"需 n≥{th['H4_min_days']} 交易日，现有 {n_days}；"
                       f"H4 依赖长周期，最早第200个交易日可做")
        return out
    # 样本足够才做真正的 walk-forward（当前必然走不到，先留结构）
    out["status"] = "待实现"
    out["note"] = ("样本已够，但需要把 H1-H3 通过项接入 walk_forward() 的 B区路径，"
                   "此分支将在样本达标后补齐")
    return out


_B_DF_CACHE: pd.DataFrame = pd.DataFrame()


def run_b_proxy_tests(df: pd.DataFrame) -> pd.DataFrame:
    """跑完 H1-H4，返回结果表。B区 = has_option==0 且非指数基准。"""
    global _B_DF_CACHE
    if "has_option" not in df.columns:
        return pd.DataFrame()
    b_df = df[df["has_option"] == 0].copy()
    if "code" in b_df.columns:
        b_df = b_df[~b_df["code"].astype(str).str.startswith("999")]
    if b_df.empty:
        return pd.DataFrame()
    _B_DF_CACHE = b_df
    avail = [f for f in BADGE_FEATURES if f in b_df.columns]
    print(f"[B区] {b_df['code'].nunique()} 个标的，"
          f"{b_df['date'].nunique()} 个交易日，可用代理特征 {len(avail)} 个: {avail}")

    # 结构性前提检查：proxy_gamma_score 是否在横截面上近乎常数
    if "proxy_gamma_score" in b_df.columns:
        g = b_df.dropna(subset=["proxy_gamma_score"])
        per_day = g.groupby("date")["proxy_gamma_score"].agg(["std", "mean"])
        flat_days = int((per_day["std"].fillna(0) == 0).sum())
        tot_days = int(len(per_day))
        if tot_days and flat_days / tot_days > 0.5:
            print(f"[B区·警告] proxy_gamma_score 在 {flat_days}/{tot_days} 天全标的同号，"
                  f"横截面近乎常数。分组检验的名义 n 会高估信息量，"
                  f"将以「截面分歧日数」作为真实可检验样本的依据。")

    h1 = test_h1(b_df)
    h2 = test_h2(b_df)
    h3 = test_h3(b_df)
    h4 = test_h4(b_df, h1, h2, h3)

    rows = []
    for h in (h1, h2, h3, h4):
        r = {k: v for k, v in h.items() if k != "results"}
        if h.get("results"):
            r["detail"] = "; ".join(
                f"{x['feature']}: rho={x['spearman']:+.3f} p={x['p']:.3f} n={x['n']}"
                if np.isfinite(x["spearman"]) else f"{x['feature']}: 无有效值"
                for x in h["results"])
        rows.append(r)
    res = pd.DataFrame(rows)

    print("\n[B区代理假设 H1-H4]")
    for h in (h1, h2, h3, h4):
        print(f"  {h['hypothesis']}: {h['status']} — {h['note']}")
    return res


def _write_lag_markdown(out_path: Path, data_date: str, a_df: pd.DataFrame,
                        lag_detail: pd.DataFrame, lag_verdict: pd.DataFrame):
    """把提前量检验写成可读 Markdown（v0.2.0）。"""
    n_days = int(a_df["date"].nunique()) if "date" in a_df.columns else 0
    n_codes = int(a_df["code"].nunique()) if "code" in a_df.columns else 0
    L = [f"# 期权→现货 提前量检验 {data_date}\n"]
    L.append(f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}")
    L.append(f"- 样本：{n_days} 个交易日 × {n_codes} 个 A区标的（有自身期权）")
    L.append(f"- 扫描范围：lag 0~{MAX_LAG} 个交易日\n")

    L.append("## 零、这个检验在回答什么\n")
    L.append(
        "你的假设：**期权对现货存在提前量**。要证实它，必须排除一种更平凡的解释——\n"
        "两个市场同时被同一信息驱动，看起来「相关」但没有任何一方领先。\n\n"
        "判别方式：计算 `期权特征(t-k)` 与 `现货收益(t)` 的相关，扫描 k=0..5。\n\n"
        "| 峰值位置 | 含义 |\n|---|---|\n"
        "| **k=0** | 同期相关。可能同源驱动，**不构成领先证据** |\n"
        "| **k>0 且通过五条严格判据** | 过去的期权状态能预示未来现货 → 才可称「支持领先」 |\n"
        "| 全档皆弱 | 两者关系弱或无 |\n\n"
        "**实际采用的严格判据**见下一节。初版曾用「峰值 lag>0 且 >1.2×lag0」，"
        "但随机化检验显示该判据在纯噪声下有 91.5% 假阳性率，已废弃。\n"
    )

    L.append("## 一、结论速览\n")
    if lag_verdict.empty:
        L.append("> 无有效结果（样本不足或特征缺失）。\n")
    else:
        n_pass = int(lag_verdict["pass"].sum())
        n_todo = int((lag_verdict["status"] == "待验证（样本未达60日）").sum())
        L.append(f"- 检验组合：{len(lag_verdict)} 个（期权特征 × 现货目标）")
        L.append(f"- **通过严格判据：{n_pass} 个**")
        if n_todo:
            L.append(f"- 因样本未达门槛而挂起：{n_todo} 个")
        L.append("")
        L.append(
            "**严格判据（五条全满足才算通过）**：\n"
            "1. 样本门槛：配对日数≥30（单标的口径，跨标的取最大值）且 总交易日≥60\n"
            "2. 峰值滞后：峰值必须落在 lag>0；lag=0 是同期相关，不构成领先证据\n"
            "3. 家族显著性：峰值档 p 中位数经全家族 BH-FDR 校正后 <0.05"
            "（无 p 值时退回 |rho| ≥ Bonferroni 临界值；Bonferroni 临界值保留为对照列）\n"
            "4. 符号一致性：该档上 ≥80% 标的同号\n"
            "5. 峰值唯一：该档 |rho| ≥ 相邻两档均值的 1.3 倍\n\n"
            "> 为什么必须校正：一次扫描做 特征×目标×档位 次相关，"
            "「挑绝对值最大」本身就是假阳性工厂。"
            "实测把 y 完全打乱后，仍有 91.5% 的扫描「峰值落在 lag>0」、"
            "28.5% 会「|rho|>0.3」——纯噪声就足以撑起宽松判据。\n"
        )
        if n_pass == 0 and n_todo == len(lag_verdict):
            L.append(
                f"> **当前判不了。** 样本 {n_days} 日未达 60 日门槛，"
                f"按系统既定设计不下结论。下表是「届时会用来判定」的口径预览，"
                f"不是结论。\n"
            )
        L.append("| 期权特征 | 现货目标 | 峰值lag | 峰值rho | lag0的rho | 符号一致 | 峰值唯一 | Bonferroni临界(对照) | BH校正p | 判定 |")
        L.append("|---|---|---|---|---|---|---|---|---|---|")
        for _, r in lag_verdict.sort_values(
                ["pass", "peak_lag"], ascending=[False, False]).iterrows():
            uni = r["uniqueness"]
            uni_s = "inf" if uni >= 99 else f"{uni:.1f}x"
            pa = r.get("p_adj_peak")
            pa_s = f"{pa:.4f}" if pa is not None and pd.notna(pa) else "—"
            L.append(f"| {r['feature']} | {r['target']} | {r['peak_lag']} | "
                     f"{r['peak_rho']:+.3f} | {r['rho_at_lag0']:+.3f} | "
                     f"{r['agreement']:.0%} | {uni_s} | {r['rho_critical']} | "
                     f"{pa_s} | {r['status']} |")
        L.append("")

    if not lag_detail.empty:
        L.append("## 二、逐档相关明细\n")
        L.append("> 跨标的 rho 中位数。看峰值落在哪一档。\n")
        L.append("| 期权特征 | 现货目标 | lag | 标的数 | rho中位数 | p中位数 |")
        L.append("|---|---|---|---|---|---|")
        for _, r in lag_detail.sort_values(["feature", "target", "lag"]).iterrows():
            L.append(f"| {r['feature']} | {r['target']} | {r['lag']} | "
                     f"{r['n_codes']} | {r['rho_median']:+.3f} | {r['p_median']:.3f} |")
        L.append("")

    L.append("## 三、必须一起读的局限\n")
    L.append(
        f"1. **样本只有 {n_days} 个交易日**：lag=5 时每标的仅剩 {max(n_days-5, 0)} 个配对，"
        f"相关性极不稳定。当前结论只能当「初步未见领先」，不能当「已证明无领先」。\n"
        f"2. **滞后相关不能单独证明因果**。即使 lag>0 相关显著，也可能是\n"
        f"   「某个未观测因素先影响期权、随后又影响现货」——期权只是先行指标，不是原因。\n"
        f"   要排除这一点需要工具变量或准自然实验，当前系统不具备。\n"
        f"3. **窗口重叠**：`fwd_ret_5d` 相邻日重叠4天，自相关强，"
        f"p 值偏乐观，应以 |rho| 的稳定性为主。\n"
        f"4. 本检验用的是**收益目标**。若期权领先体现的是「波动率」而非「方向」，"
        f"这里会看不到——需另做 fwd_vol 的滞后扫描（当前未实现）。\n"
    )

    L.append("## 四、下一步\n")
    L.append(
        "| 触发条件 | 动作 |\n|---|---|\n"
        "| 累计 60 交易日 | 重跑本扫描，观察峰值 lag 是否稳定在同一档 |\n"
        "| 累计 120 交易日 | 加入滚动窗口，看领先关系是否持续或时变 |\n"
        "| 任一阶段 | 若峰值始终落在 lag=0，应坦承「不支持提前量」并停止该假设 |\n"
    )

    f = out_path / f"leadlag_scan_{data_date}.md"
    f.write_text("\n".join(L), encoding="utf-8")
    print(f"[OK] 提前量报告 -> {f}")
    return f


def _write_b_markdown(out_path: Path, data_date: str, b_df: pd.DataFrame,
                      b_res: pd.DataFrame):
    """把 B区 H1-H4 结果写成可读 Markdown（v0.2.0）。"""
    n_days = int(b_df["date"].nunique()) if "date" in b_df.columns else 0
    n_codes = int(b_df["code"].nunique()) if "code" in b_df.columns else 0
    L = [f"# B区代理假设验证（H1-H4） {data_date}\n"]
    L.append(f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}")
    L.append(f"- 样本：{n_days} 个交易日 × {n_codes} 个 B区标的")
    L.append("- 来源设计：CHANGELOG P1.5（H1-H4），验证顺序 存在性→前瞻性→准确性，**不可跳步**\n")

    L.append("## 零、这次到底在验什么\n")
    L.append(
        "你的假设是：**宽基期权可以代理没有期权的标的**，其因果链为\n"
        "`A区期权结构 → 加权为代理特征 → 传导至B区标的的未来收益/波动`。\n\n"
        "要证明它成立，必须依次回答三个问题（原设计规定的顺序）：\n\n"
        "| 步骤 | 问题 | 对应假设 |\n|---|---|---|\n"
        "| 存在性 | 代理特征与 B区未来收益/波动**是否相关** | H1、H2 |\n"
        "| 前瞻性 | 相关是否**领先**于收益，而非同期巧合 | H3 |\n"
        "| 准确性 | 方向/阈值是否**稳定**、可跨窗口复现 | H4 |\n\n"
        "**关键约束**：A区链显著不代表 B区链显著，两条链独立验证、禁止外推。\n"
    )

    L.append("## 一、结论速览\n")
    L.append("| 假设 | 内容 | 判定 |")
    L.append("|---|---|---|")
    for _, r in b_res.iterrows():
        L.append(f"| {r['hypothesis']} | {r['desc']} | **{r['status']}** |")
    L.append("")

    L.append("## 二、逐条详情\n")
    for _, r in b_res.iterrows():
        L.append(f"### {r['hypothesis']}：{r['desc']}\n")
        L.append(f"- 判定：**{r['status']}**")
        for k, label in [("ts_status", "时序口径"), ("cs_status", "截面口径")]:
            if r.get(k):
                L.append(f"- {label}：{r[k]}")
        L.append(f"- 说明：{r.get('note', '')}")
        if r.get("detail"):
            L.append(f"- 明细：{r['detail']}")
        L.append("")

    L.append("## 三、必须一起读的三条局限\n")
    L.append(
        "1. **proxy_gamma_score 在横截面上近乎常数**：实测 15 天中多数天全标的同号，"
        "因为 A 区 `near_gex` 符号高度同步（受大盘波动率状态驱动）。"
        "这意味着「正Gamma组 vs 负Gamma组」的分组检验，"
        "名义 n 看似充足，**真实信息量接近零**。故 H1 额外报告「截面分歧日数」，"
        "以它作为真实可检验样本的依据。\n"
        "2. **p 值偏乐观**：`fwd_ret_5d` 的相邻日窗口重叠4天，天然强自相关；"
        "同一天 16 个标的又共享大盘 beta。观测不独立，"
        "真实有效样本远小于名义 n。**结论以 n 门槛与效应量方向为主，p 值仅辅助。**\n"
        "3. **代理权重是硬编码主观值**（03 自注「未验证」）。"
        "H1-H3 检验的是「按这套权重的代理是否有效」，"
        "**即使通过也只证明这套权重可用，不证明权重是最优或真实的 beta**。"
        "H4 及后续才涉及权重合理性。\n"
    )

    L.append("## 四、当前能对用户假设说什么\n")
    passed = b_res[b_res["pass"] == True]  # noqa: E712
    if passed.empty:
        L.append(
            "**目前无法确认你的假设。** H1-H4 无一通过，且多数卡在样本不足，"
            "而非「已验证为假」。按原设计「任一阶段不通过，暂停后续」，"
            "PROXY_WEIGHTS 应继续保持「未验证·仅旁证」标注，不得进入方向分。\n"
        )
    else:
        L.append(f"**已有 {len(passed)} 项假设通过**："
                 + "、".join(passed["hypothesis"]) + "。\n")
        L.append("但请对照第三节局限，确认通过项不是由自相关或横截面同号推高的。\n")

    L.append("## 五、下一步触发条件\n")
    L.append("按原设计，样本量到点后自动升级检验强度：\n")
    L.append("| 时点 | 动作 |")
    L.append("|---|---|")
    L.append("| 40 天 | H1/H2 粗看（记录均值差方向，不要求显著） |")
    L.append("| 60 天 | H1/H2 做 t 检验，H3 进 group_test |")
    L.append("| 120 天 | H4 walk-forward |")
    L.append("")

    f = out_path / f"B_proxy_hypothesis_{data_date}.md"
    f.write_text("\n".join(L), encoding="utf-8")
    print(f"[OK] B区假设报告 -> {f}")
    return f


def _write_b_only(out_path: Path, data_date: str, info: pd.DataFrame,
                  b_res: pd.DataFrame, b_df: pd.DataFrame = None):
    """A区样本不足时，仍把 B区 H1-H4 结果写出去（v0.2.0）。

    避免「A区没到门槛 → 整个报告是空占位 → B区结果被一并丢掉」。
    """
    out_file = out_path / f"leadlag_report_{data_date}.xlsx"
    with pd.ExcelWriter(out_file, engine="openpyxl") as writer:
        info.to_excel(writer, sheet_name="sample_size", index=False)
        b_res.to_excel(writer, sheet_name="B_proxy_H1H4", index=False)
    print(f"\n[OK] 报告（A区未达门槛，仅B区代理假设）-> {out_file}")
    if b_df is not None and not b_df.empty:
        _write_b_markdown(out_path, data_date, b_df, b_res)
    print("\n" + "=" * 60)
    print("B区代理假设摘要（A区样本不足，无法做A区检验）")
    print("=" * 60)
    for _, r in b_res.iterrows():
        print(f"  {r['hypothesis']}: {r['status']} — {r['note']}")


# ============================================================
# 提前量检验（lag scan）—— v0.2.0 新增
#
# 用户假设（2026-11-29）：「A股的期权与现货ETF之间存在因果关系，
# 并且期权市场对应现货市场应该是存在提前量的」。
#
# 原 05 名为 leadlag 但只测「当日特征 → 未来收益」，属预测力框架，
# 不含任何滞后结构。故本模块补上真正的领先-滞后检验。
#
# 方法：计算 `期权特征(t-k) → 现货收益(t)` 的交叉相关，扫描 k=0..MAX_LAG。
#   - k=0 为同期：同时反映「期权领先」与「共同驱动」，无法区分
#   - k>0 才是「领先」的证据：过去 k 日的期权状态预示今日及之后的现货
#   - 若峰值出现在 k>0 且显著高于 k=0，支持「期权领先现货」
#   - 若峰值在 k=0，说明只是同期同步变动，**不支持提前量**
# ============================================================

MAX_LAG = 5           # 扫描 0..5 个交易日
LAG_MIN_PAIRS = 8     # 每档滞后最低配对数

# 提前量检验的因变量：用**单日收益**而非 fwd_ret_5d。
# 原因：fwd_ret_5d 本身消耗未来5天，15天样本只剩10个配对，
# 再叠加 lag 就全部低于门槛，导致扫描静默无结果（实测踩过）。
# 领先检验要的是「过去k日的期权状态 → 今日现货」，用 1 日收益最合适，
# 且不引入前视，样本利用率最高。
def _ensure_daily_ret(df: pd.DataFrame) -> pd.DataFrame:
    """确保有 1 日收益列 ret_1d（由 close 计算）。"""
    if "ret_1d" in df.columns and df["ret_1d"].notna().sum() > 0:
        return df
    df = df.sort_values(["code", "date"]).copy()
    df["ret_1d"] = df.groupby("code")["close"].pct_change()
    return df


def _norm_ppf(p: float) -> float:
    """标准正态分位数（二分求解，不引 scipy）。"""
    from math import erf, sqrt
    lo, hi = -12.0, 12.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if 0.5 * (1 + erf(mid / sqrt(2))) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _rho_critical(n: int, n_tests: int, alpha: float = 0.05) -> float:
    """多重比较校正后 |rho| 的临界值。

    为什么必须校正：一次滞后扫描同时做 `特征数 × 目标数 × 档位数` 次相关，
    不校正的话「挑绝对值最大」这个动作本身就是假阳性工厂。
    实测（2026-11-29）：把 y 完全打乱后，仍有 91.5% 的扫描「峰值落在 lag>0」、
    28.5% 会「|rho|>0.3」——纯噪声就足以撑起宽松判据。
    """
    if n < 5 or n_tests < 1:
        return float("nan")
    a = alpha / n_tests
    z = _norm_ppf(1 - a / 2)
    return z / ((n - 2 + z ** 2) ** 0.5)

def _bh_fdr(pvals, alpha: float = 0.05) -> list:
    """Benjamini-Hochberg FDR 校正，返回与输入同序的校正后 p 值。

    手写实现（不引 scipy）：p 升序排为 p(1)..p(m)，
    找最大的 i 使 p(i) ≤ i/m·α，该 i 及之前的检验全部拒绝；
    校正后 p 取「自身及之后所有秩的 m/j·p(j) 的最小值」并封顶 1（保证单调）。
    无效 p（None/NaN）原样返回 None，不参与校正。

    与 Bonferroni 的区别：Bonferroni 控制「一次都不犯错」，对 m 次检验
    一律除以 m，样本少时几乎必然全不显著；BH 控制「错误发现比例」，
    在同样控制假阳性的前提下保留更多检出能力。本系统两者并报：
    Bonferroni 临界值留作对照列，显著性判定以 BH 校正后 p 为准。
    """
    vals = []
    for p in pvals:
        try:
            f = float(p)
        except (TypeError, ValueError):
            f = float("nan")
        vals.append(f if np.isfinite(f) else None)
    idx = [i for i, v in enumerate(vals) if v is not None]
    m = len(idx)
    out = [None] * len(vals)
    if m == 0:
        return out
    order = sorted(idx, key=lambda i: vals[i])
    running = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        running = min(running, vals[i] * m / rank)
        out[i] = min(running, 1.0)
    return out


def strict_lag_verdict(det: pd.DataFrame, n_days: int,
                       min_days: int = 60, min_pairs: int = 30,
                       det_raw: pd.DataFrame = None) -> pd.DataFrame:
    """严格判定：五条全满足才记「支持领先」（v0.2.3 E5+N4）。

      1. 样本门槛：配对日数 ≥ min_pairs 且总交易日 ≥ min_days（沿用60天设计口径）
      2. 峰值滞后：峰值必须落在 lag>0；lag=0 是同期相关，不构成领先证据
      3. 家族显著性：峰值档 p_median 经全家族 BH-FDR 校正后 < 0.05；
         det 无 p_median 列时退回 |rho| ≥ Bonferroni 临界值（对照口径）
      4. 符号一致性：该档 ≥80% 标的同号（真关系不该标的间乱跳）
      5. 峰值唯一：该档 |rho| ≥ 相邻两档均值的1.3倍，否则只是平线

    E5：配对数是「单标的的有效配对日数」，跨标的求和会虚增 n
    （5 标的×60 日被当成 300 日），既骗过样本门槛又压低临界值；
    现统一取跨标的最大值。
    N4：一次扫描的全部 feature×target×lag 是一个检验家族，
    逐档用未校正 p 判显著等于做 m 次未校正比较；现以 BH 校正后 p 为准，
    Bonferroni 临界值保留为对照列（rho_critical）。

    ⚠ 理论上「期权领先现货」方向应为 rho>0。负号不判「不支持」，
    而判「支持领先但方向为负」——那可能是真实的反向信息，不能丢。
    """
    if det.empty:
        return pd.DataFrame()
    n_combos = det.groupby(["feature", "target"]).ngroups * det["lag"].nunique()
    # N4：全家族（所有 feature×target×lag 档）的 p_median 一起做 BH 校正
    has_p = "p_median" in det.columns
    if has_p:
        _padj_all = _bh_fdr(list(det["p_median"]))
        det = det.copy()
        det["_p_adj"] = _padj_all
    rows = []
    for (feat, tgt), g in det.groupby(["feature", "target"]):
        g = g.sort_values("lag").reset_index(drop=True)
        if g["rho_median"].isna().all():
            continue

        def _agree(lag_val):
            """该档滞后上，逐标的 rho 的符号一致率。"""
            if det_raw is None or det_raw.empty:
                return 0.0
            s = det_raw[(det_raw["feature"] == feat) &
                        (det_raw["target"] == tgt) &
                        (det_raw["lag"] == lag_val)]["rho"].dropna()
            if s.empty:
                return 0.0
            pos = int((s > 0).sum())
            return max(pos, len(s) - pos) / len(s)

        agg = []
        for lag, sub in g.groupby("lag"):
            # 配对数列名兼容：lag_scan() 聚合出来叫 `pairs`，
            # 而体检/单测里手搓的聚合表可能叫 `n`。
            # 原实现只认 `n`，导致用 lag_scan 真实输出时 n_pairs 恒为 0，
            # 「样本≥30配对」永远为假 → 提前量判定永远不可能通过。
            # 这是真 bug，2026-11-29 由体检项 verify_b_proxy_pipeline 暴露。
            # E5(v0.2.3)：跨标的取 max 而非 sum——配对数是单标的的有效
            # 配对日数，求和会把 5 标的×60 日虚增成 300 日。
            _pairs = 0
            for col in ("pairs", "n"):
                if col in sub.columns and pd.notna(sub[col]).any():
                    _pairs = int(pd.to_numeric(sub[col], errors="coerce").fillna(0).max())
                    break
            agg.append({
                "lag": int(lag),
                "rho_med": float(sub["rho_median"].iloc[0]) if len(sub) else float("nan"),
                "n_codes": int(sub["n_codes"].iloc[0]) if "n_codes" in sub.columns else int(len(sub)),
                "pairs": _pairs,
                "agreement": _agree(int(lag)),
                "p_adj": float(sub["_p_adj"].iloc[0])
                if ("_p_adj" in sub.columns and pd.notna(sub["_p_adj"].iloc[0]))
                else None,
            })
        ag = pd.DataFrame(agg).sort_values("lag").reset_index(drop=True)

        peak_i = ag["rho_med"].abs().idxmax()
        peak = ag.loc[peak_i]
        rho0_series = ag.loc[ag["lag"] == 0, "rho_med"]
        rho0 = float(rho0_series.iloc[0]) if len(rho0_series) else float("nan")

        neigh = [abs(ag.loc[k, "rho_med"]) for k in (peak_i - 1, peak_i + 1)
                 if 0 <= k < len(ag)]
        neigh_mean = sum(neigh) / len(neigh) if neigh else 0.0
        uniqueness = (abs(peak["rho_med"]) / neigh_mean) if neigh_mean > 0 else float("inf")

        n_pairs = int(ag["pairs"].max()) if "pairs" in ag.columns else 0
        crit = _rho_critical(max(n_pairs, 5), n_combos)

        # N4：家族 BH 显著性；无 p_median 列时退回 Bonferroni 对照口径
        p_adj_peak = peak["p_adj"] if "p_adj" in ag.columns else None
        if p_adj_peak is not None and pd.notna(p_adj_peak):
            sig_ok = bool(float(p_adj_peak) < 0.05)
        else:
            sig_ok = bool(np.isfinite(crit) and abs(peak["rho_med"]) >= crit)

        checks = {
            "样本达标": bool(n_days >= min_days and n_pairs >= min_pairs),
            "峰值滞后": bool(int(peak["lag"]) > 0),
            "家族显著": sig_ok,
            "符号一致": bool(peak["agreement"] >= 0.8),
            "峰值唯一": bool(uniqueness >= 1.3),
        }
        passed = all(checks.values())

        if not checks["样本达标"]:
            status = "待验证（样本未达60日）"
        elif passed:
            status = "支持领先（正向）" if peak["rho_med"] > 0 else "支持领先（负向）"
        elif not checks["峰值滞后"]:
            status = "未发现领先（峰值在lag0，同期相关不构成领先）"
        elif checks["家族显著"]:
            status = "未通过（一致性/唯一性不足）"
        else:
            status = "未发现领先"

        rows.append({
            "feature": feat, "target": tgt,
            "peak_lag": int(peak["lag"]),
            "peak_rho": float(peak["rho_med"]),
            "rho_at_lag0": rho0,
            "n_codes": int(peak["n_codes"]),
            "n_pairs": n_pairs,
            "agreement": round(float(peak["agreement"]), 2),
            "uniqueness": round(min(uniqueness, 99.0), 2),
            "rho_critical": round(crit, 3) if np.isfinite(crit) else None,
            "p_adj_peak": round(float(p_adj_peak), 4)
            if (p_adj_peak is not None and pd.notna(p_adj_peak)) else None,
            "status": status,
            "pass": passed,
        })
    return pd.DataFrame(rows)


def _lag_corr(x: pd.Series, y: pd.Series, lag: int) -> tuple:
    """x(t-lag) 与 y(t) 的相关。lag=0 即同期。返回 (rho, p, n)。"""
    x = pd.to_numeric(x, errors="coerce")
    y = pd.to_numeric(y, errors="coerce")
    # x 滞后 lag 期：把 x 整体向下移 lag，即比较 x[i-lag] 与 y[i]
    xs = x.shift(lag)
    d = pd.concat([xs.rename("x"), y.rename("y")], axis=1).dropna()
    n = len(d)
    if n < LAG_MIN_PAIRS:
        return float("nan"), float("nan"), n
    rho, p, _ = _spearman(d["x"], d["y"])
    return rho, p, n


def lag_scan(df: pd.DataFrame, opt_feature: str, spot_target: str,
             codes: list = None, max_lag: int = MAX_LAG) -> Optional[pd.DataFrame]:
    """对单个期权特征 × 现货目标做滞后扫描。

    逐标的计算后再汇总：先算每个标的在各 lag 上的相关，
    再取跨标的中位数。这样避免把不同标的的绝对水平混在一起。
    """
    if opt_feature not in df.columns or spot_target not in df.columns:
        return None
    sub_all = df if codes is None else df[df["code"].isin(codes)]
    if sub_all.empty:
        return None

    rows = []
    for code, g in sub_all.groupby("code"):
        g = g.sort_values("date")
        if len(g) < LAG_MIN_PAIRS:
            continue
        for lag in range(max_lag + 1):
            rho, p, n = _lag_corr(g[opt_feature], g[spot_target], lag)
            if np.isfinite(rho):
                rows.append({"code": code, "lag": lag, "rho": rho, "p": p, "n": n})
    if not rows:
        return None

    det = pd.DataFrame(rows)
    agg = det.groupby("lag").agg(
        n_codes=("code", "nunique"),
        rho_median=("rho", "median"),
        rho_mean=("rho", "mean"),
        p_median=("p", "median"),
        # E5(v0.2.3)：配对数=单标的有效配对日数，跨标的取 max；
        # 原 sum 会把 5 标的×60 日虚增成 300 日，骗过样本门槛并压低临界值
        pairs=("n", "max"),
    ).reset_index()
    agg["feature"] = opt_feature
    agg["target"] = spot_target
    return agg


def run_lag_scan(df: pd.DataFrame) -> pd.DataFrame:
    """A区：期权特征 → 自身现货收益 的滞后扫描。

    这是用户假设1+2的直接检验：
      - 假设1（存在因果）：需 |rho| 在某个 lag 显著非零
      - 假设2（存在提前量）：需峰值出现在 lag>0 且明显高于 lag=0
    """
    if "has_option" not in df.columns:
        return pd.DataFrame(), pd.DataFrame()
    a_df = _ensure_daily_ret(df[df["has_option"] == 1].copy())
    if a_df.empty:
        return pd.DataFrame(), pd.DataFrame()

    # 期权侧特征（来自期权链）vs 现货侧目标（1日收益，最高样本利用率）
    opt_feats = [f for f in ("atm_iv", "gex_std", "pcr_oi", "skew_near",
                             "dist_put_pct", "dist_call_pct", "term_near_far")
                 if f in a_df.columns]
    targets = []
    if "ret_1d" in a_df.columns and a_df["ret_1d"].notna().sum() > 0:
        targets.append("ret_1d")
    # 波动目标也纳进来：期权领先可能体现在波动率而非方向
    for h in HORIZONS:
        c = f"fwd_vol_{h}d"
        if c in a_df.columns and a_df[c].notna().sum() > 0:
            targets.append(c)
            break
    if not opt_feats or not targets:
        return pd.DataFrame(), pd.DataFrame()

    print(f"[提前量] A区 {a_df['code'].nunique()} 标的，"
          f"期权特征 {len(opt_feats)} 个 × 现货目标 {len(targets)} 个 × lag 0~{MAX_LAG}")
    outs = []
    det_parts = []   # 逐标的明细（feature/target/lag/code/rho），供符号一致性判定
    for feat in opt_feats:
        for tgt in targets:
            r = lag_scan(a_df, feat, tgt)
            if r is not None and not r.empty:
                outs.append(r)
            for code, g in a_df.groupby("code"):
                g = g.sort_values("date")
                if len(g) < LAG_MIN_PAIRS:
                    continue
                for lg in range(MAX_LAG + 1):
                    rho, pp, nn = _lag_corr(g[feat], g[tgt], lg)
                    if np.isfinite(rho):
                        det_parts.append({"feature": feat, "target": tgt,
                                          "lag": lg, "code": code,
                                          "rho": rho, "p": pp, "n": nn})
    if not outs:
        return pd.DataFrame(), pd.DataFrame()
    res = pd.concat(outs, ignore_index=True)
    det_all = pd.DataFrame(det_parts)

    # 严格判据（v0.2.1）：多重比较校正 + 符号一致 + 峰值唯一 + 样本门槛
    n_days = int(a_df["date"].nunique()) if "date" in a_df.columns else 0
    vdf = strict_lag_verdict(res, n_days, det_raw=det_all)

    print("\n[提前量扫描·严格判据]")
    print("  判据：样本≥60日 且 峰值lag>0 且 BH校正后p<0.05 且 符号一致≥80% 且 峰值≥邻近1.3倍"
          "（Bonferroni临界值保留为对照列）")
    if vdf.empty:
        print("  无有效结果")
    else:
        for _, r in vdf.sort_values(["pass", "peak_lag"],
                                    ascending=[False, False]).iterrows():
            mark = "*" if r["pass"] else " "
            print(f"  {mark} {r['feature']:14s} -> {r['target']:12s} "
                  f"lag={r['peak_lag']} rho={r['peak_rho']:+.3f} "
                  f"(lag0={r['rho_at_lag0']:+.3f}) "
                  f"agree={r['agreement']:.0%} uniq={r['uniqueness']:.1f}x "
                  f"crit={r['rho_critical']} [{r['status']}]")
        n_pass = int(vdf["pass"].sum())
        print(f"\n  通过严格判据: {n_pass}/{len(vdf)}")
        if n_pass == 0:
            if (vdf["status"] == "待验证（样本未达60日）").all():
                print(f"  -> 样本 {n_days} 日未达 60 日门槛，"
                      f"按设计不下结论，待样本积累后自动判定")
            else:
                print("  -> 无组合通过严格判据，当前不构成「期权领先现货」的证据")
    return res, vdf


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

    # v0.2.0：B区代理假设验证必须在「A区样本不足」提前返回**之前**跑。
    # 原因：两条链独立（原设计明确禁止外推），B区有独立门槛（H1 每组 n≥20），
    # 若挂在A区门槛后面，A区永远不够时 B 区就永远得不到检验——
    # 而这正是 v0.1.2 之前 B区从未被验证的直接原因。
    df = build_targets(df)
    print("\n[B区] 代理假设验证（H1-H4）...")
    b_res = run_b_proxy_tests(df)

    # v0.2.0：提前量检验（lag scan）——用户假设2 的唯一直接检验
    print("\n[提前量] 期权 → 现货 滞后扫描 ...")
    lag_out = run_lag_scan(df)
    lag_detail, lag_verdict = (lag_out if isinstance(lag_out, tuple)
                               else (pd.DataFrame(), pd.DataFrame()))

    enough = info[info["usable_for_group"]]
    if enough.empty:
        print(f"\n[提示] 所有标的样本 < {MIN_DAYS_FOR_GROUP} 天，A区暂不输出统计结论。")
        print(f"       当前最多 {int(info['days'].max())} 天，请继续每天跑 03 累积历史。")
        if not b_res.empty:
            _write_b_only(out_path, data_date, info, b_res, _B_DF_CACHE)
        else:
            _write_placeholder(out_path, data_date, info, n_days_total)
        # v0.2.0: 即使A区不足以做分组检验，提前量扫描仍值得输出
        _a_tmp = df[df["has_option"] == 1]
        if not lag_detail.empty or not _a_tmp.empty:
            _write_lag_markdown(out_path, data_date, _a_tmp, lag_detail, lag_verdict)
        return 0

    print(f"\n[继续] {len(enough)} 个标的样本足够做分组检验")

    a_df = df[df["has_option"] == 1].copy()
    if a_df.empty:
        print("[提示] 没有 has_option=1 的标的，05 无对象可验证")
        if not b_res.empty:
            out_file = out_path / f"leadlag_report_{data_date}.xlsx"
            with pd.ExcelWriter(out_file, engine="openpyxl") as writer:
                info.to_excel(writer, sheet_name="sample_size", index=False)
                b_res.to_excel(writer, sheet_name="B_proxy_H1H4", index=False)
            print(f"\n[OK] 仅B区结果 -> {out_file}")
        else:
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
        # v0.2.0: B区代理假设 H1-H4（独立于A区，禁止外推）
        if not b_res.empty:
            b_res.to_excel(writer, sheet_name="B_proxy_H1H4", index=False)
        # v0.2.0: 提前量扫描（期权→现货滞后相关）
        if not lag_detail.empty:
            lag_detail.to_excel(writer, sheet_name="lag_scan_detail", index=False)
        if not lag_verdict.empty:
            lag_verdict.to_excel(writer, sheet_name="lag_scan_verdict", index=False)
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

    # v0.2.0: 两份独立可读报告
    #   (1) B区代理假设 H1-H4（假设3）
    #   (2) 提前量检验 lag scan（假设2）
    if _B_DF_CACHE is not None and not _B_DF_CACHE.empty and not b_res.empty:
        _write_b_markdown(out_path, data_date, _B_DF_CACHE, b_res)
    _write_lag_markdown(out_path, data_date, a_df, lag_detail, lag_verdict)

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
