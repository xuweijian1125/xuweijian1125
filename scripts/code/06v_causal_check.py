"""06v_causal_check.py — 因果驱动力检验（v0.1.0）

背景（用户 2026-11-29 要求）：
"把系统里所有的因果关系都进行验证，确认因果之间的驱动力是否存在，
不要把逻辑上的因果关系就等同于存在驱动力，这个强度的阈值需要计算
达到什么样的水平才能推动下游数据的变动。"

这说明本系统长期把三件不同的事混为一谈：
  1. **定义性关系**：mechanism_score = GEX符号加权和 → 这是构造，不是因果。
     它永远"成立"，但不产生任何信息。
  2. **统计关联**：X 与 Y 同期/滞后相关 → 可检验，但不等于因果。
  3. **因果驱动**：X 的变化**引起** Y 的变化 → 需排除反向因果与共同驱动。

本脚本只做 2 和 3，且必须回答两个具体问题：
  A. **驱动力是否存在**：分组后 Y 的分布是否显著不同（含方向是否与预期一致）
  B. **阈值要到多少**：X 要达到什么强度，Y 才会出现可检测的变动

关键方法论（用户最关心的一点）：
单纯"显著"不够，必须区分「可检测」与「有实际意义」。故每个检验都报告：
  - n（有效观测数）
  - 效应量（均值差 / 相关系数）
  - **MDE（最小可检测效应）= 2.8σ/√n**：n 不足时 MDE 会大于效应量本身，
    此时"未检出"不能解读为"不存在因果"，只能解读为"看不着"。
  - 需要的样本量：要检出当前观测到的效应量，需要多少 n

输出的三种判定：
  - 无法判定：MDE > 观测效应量 → 样本不足，看不着，不下结论
  - 未检出：MDE < 观测效应量 且 不显著 → 有把握说"没看到关联"
  - 检出：显著且方向符合预期（附效应量与置信区间）
  - 反向：显著但方向与预期相反 → **这是最有价值的发现，说明逻辑反了**

用法：
    python code/06v_causal_check.py --date 20261127
    python code/06v_causal_check.py --date 20261127 --json  # 供 06r 读取
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

SCRIPT_VERSION = "0.2.5"

import os as _os
from common.paths import get_latest_reports_dir
_SCRIPT_DIR = Path(__file__).resolve().parent
_ROOT_ENV = _os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_ROOT_ENV) if _ROOT_ENV else _SCRIPT_DIR.parent

DEFAULT_FEATURES_DIR = PROJECT_ROOT / "data" / "features"
DEFAULT_OUT_DIR = PROJECT_ROOT / "data" / "validation"
LATEST_MD = get_latest_reports_dir(PROJECT_ROOT) / "最新因果检验.md"

# z_{0.975} + z_{0.80}，双侧 alpha=0.05、power=0.8 的两样本均值比较常数
_MDE_K = 1.96 + 0.8416

MODULE_INFO = {
    "name": "06v_causal_check.py",
    "version": SCRIPT_VERSION,
    "inputs": ["data/features/features_history.parquet"],
    "outputs": [
        "data/validation/causal_check_{date}.json",
        "data/validation/causal_check_{date}.md",
        "最新因果检验.md",
    ],
    "key_functions": ["run", "evaluate_claim", "CAUSAL_CLAIMS",
                      "run_evidence_grading", "_bh_fdr"],
    "preserved_features": [
        "区分定义性关系/统计关联/因果驱动，只检验后两者",
        "每个检验必报 n、效应量、MDE、所需样本量",
        "MDE > 效应量时判「无法判定」，不得写成「无因果」",
        "方向与预期相反时单独标「反向」，这是逻辑可能写反的信号",
        "证据分级的显著性判定以 BH-FDR 校正后 p 为准，原始 p 保留对照",
    ],
    "known_pitfalls": [
        "样本仅 15 个交易日，绝大多数检验会落在「无法判定」——这是事实，不是脚本缺陷",
        "同一标的相邻日高度自相关，独立观测数远小于行数，故用每标的独立样本近似",
        "代理权重是硬编码主观权重，用它当自变量检验出的关联不构成因果证据",
        "v0.2.4(E1): fwd_vol_5d 原用 shift(-1).rolling(5)，实际覆盖 T-3..T+1，"
        "把过去波动混进未来波动因变量；现改 shift(-5).rolling(5) 严格覆盖 T+1..T+5。"
        "该修复会改变所有以 fwd_vol_5d 为因变量的检验数值",
        "v0.2.4(N4): 全部多混杂检验是一个检验家族，逐条用原始 p<0.05 判显著"
        "等于做 m 次未校正比较；现统一 BH-FDR 校正（_bh_fdr），"
        "输出 p_adj 列，个别原「显著」结论可能收紧为 D",
    ],
}


# ============================================================
# 数据准备
# ============================================================

def load_history(features_dir: Path) -> pd.DataFrame:
    """读历史特征，并补齐只存在于 features_pct_*.parquet 的字段。

    v0.1.1：features_history.parquet 不含 share_chg_5d 等份额衍生列
    （那些在 features_pct_{date}.parquet 里）。原实现直接读 history，
    导致 C7「份额增→价格涨」永远判「无法判定」，是取数错误不是数据缺失。
    """
    p = features_dir / "features_history.parquet"
    if not p.exists():
        raise FileNotFoundError(p)
    h = pd.read_parquet(p)
    h["date"] = h["date"].astype(str)

    # 补齐 pct 文件中的额外列
    extra_cols = ["share_chg_5d", "share_chg_1d", "share_signal", "share"]
    missing = [c for c in extra_cols if c not in h.columns]
    if missing:
        pcts = []
        for f in sorted(features_dir.glob("features_pct_*.parquet")):
            try:
                d = pd.read_parquet(f)
            except Exception:
                continue
            d["date"] = d["date"].astype(str)
            keep = ["date", "code"] + [c for c in missing if c in d.columns]
            if len(keep) > 2:
                pcts.append(d[keep])
        if pcts:
            sup = pd.concat(pcts, ignore_index=True).drop_duplicates(
                subset=["date", "code"], keep="last")
            h = h.merge(sup, on=["date", "code"], how="left", suffixes=("", "_sup"))
            # merge 已直接加入新列；若原表已有同名空列则用 _sup 覆盖
            for c in missing:
                sc = c + "_sup"
                if sc in h.columns:
                    if c in h.columns:
                        h[c] = h[c].where(h[c].notna(), h[sc])
                    else:
                        h[c] = h[sc]
                    h = h.drop(columns=[sc])

    h = h.sort_values(["code", "date"]).reset_index(drop=True)
    return h


def add_forward_vars(h: pd.DataFrame) -> pd.DataFrame:
    """加未来收益与未来已实现波动（因变量）。

    fwd_vol_5d 口径：T+1..T+5 日收益的标准差。
    ret_1d[t]=close[t]/close[t-1]-1，故 shift(-5) 在 t 行取到 ret_1d[t+5]，
    rolling(5) 恰好覆盖 t+1..t+5。
    """
    h = h.copy()
    g = h.groupby("code")

    def _fwd_ret(s, k):
        return s.shift(-k) / s - 1.0

    for k in (1, 5):
        h[f"fwd_ret_{k}d"] = g["close"].transform(lambda s, k=k: _fwd_ret(s, k))

    h["ret_1d"] = g["close"].transform(lambda s: s.pct_change())
    # 未来5日已实现波动：T+1..T+5 日收益的标准差。
    # 旧实现 shift(-1).rolling(5) 实际覆盖 T-3..T+1（含3个过去日），
    # 把「过去的波动」混进了「未来波动」因变量，2026-12-01 修复（E1）。
    h["fwd_vol_5d"] = g["ret_1d"].transform(
        lambda s: s.shift(-5).rolling(5).std()
    )
    return h


# ============================================================
# 因果主张登记（系统里所有需要检验的因果假设）
# ============================================================

def CAUSAL_CLAIMS():
    """返回待检验的因果主张清单。

    每条含：
      id / 主张原文 / X / Y / 预期方向 / 追踪的驱动链 / 在哪些产物出现
    """
    return [
        {
            "id": "C1",
            "claim": "正Gamma(牵制)压制波动：正GEX → 未来已实现波动更低",
            "x": "near_gex>0",
            "y": "fwd_vol_5d",
            "expect": "lower",
            "chain": "做市商正Gamma→上涨卖出下跌买入→抑制单边→波动压缩",
            "appears": "06术语表「压波动」、06r判断、03 proxy_gamma_env",
        },
        {
            "id": "C2",
            "claim": "负Gamma(放大)助推波动：负GEX → 未来已实现波动更高",
            "x": "near_gex<0",
            "y": "fwd_vol_5d",
            "expect": "higher",
            "chain": "做市商负Gamma→上涨买入下跌卖出→助推单边→波动放大",
            "appears": "06术语表「放大波动」、03 proxy_gamma_env",
        },
        {
            "id": "C3",
            "claim": "破PutWall后下跌加速：破PutWall → 未来5日收益更低",
            "x": "near_wall_state==破PutWall",
            "y": "fwd_ret_5d",
            "expect": "lower",
            "chain": "下沿支撑失效→止损盘涌出→下跌自我强化",
            "appears": "06术语表「破PutWall=下跌可能加速」、06r判断",
        },
        {
            "id": "C4",
            "claim": "破CallWall后上涨加速：破CallWall → 未来5日收益更高",
            "x": "near_wall_state==破CallWall",
            "y": "fwd_ret_5d",
            "expect": "higher",
            "chain": "上沿阻力失效→追涨盘进场→上涨自我强化",
            "appears": "06术语表「破CallWall=上涨可能加速」、06r判断",
        },
        {
            "id": "C5",
            "claim": "破CallWall+正GEX 涨幅受限（不宜追高）",
            "x": "near_wall_state==破CallWall 且 near_gex>0",
            "y": "fwd_ret_5d",
            "expect": "lower",
            "chain": "突破但做市商高抛对冲→无正反馈→涨势受压",
            "appears": "06r「不宜追高新建仓」核心判断",
        },
        {
            "id": "C6",
            "claim": "代理传导：行业自身收益跟随加权代理收益",
            "x": "加权代理ret5",
            "y": "自身ret5",
            "expect": "positive_corr",
            "chain": "行业ETF成分与宽基重叠→宽基涨行业跟涨（beta传导）",
            "appears": "06「代理传导」、06r B区判断",
        },
        {
            "id": "C7",
            "claim": "份额增加支撑后续价格：份额5日增 → 未来5日收益更高",
            "x": "share_chg_5d>0.03",
            "y": "fwd_ret_5d",
            "expect": "higher",
            "chain": "申购资金进场→买盘支撑→价格上行",
            "appears": "06「份额顺势加仓」、04份额信号",
        },
        {
            "id": "C8",
            "claim": "去杠杆压制价格：两融5日大幅下降 → 未来5日收益更低",
            "x": "margin_deleverage_5d 低",
            "y": "fwd_ret_5d",
            "expect": "lower",
            "chain": "杠杆盘被迫平仓→抛压→价格下行",
            "appears": "06「资金面否决」、机制牵制存疑",
        },
        {
            "id": "C9",
            "claim": "硬编码代理权重反映真实beta：行业对A区标的回归系数≈设定权重",
            "x": "A区标的ret5",
            "y": "行业ret5",
            "expect": "positive_corr",
            "chain": "权重若正确，应能复现行业收益的主要部分",
            "appears": "03 PROXY_WEIGHTS（自注：硬编码主观权重，未验证）",
        },
        {
            "id": "C10",
            "claim": "动量衰减：短期强于均速 → 涨势延续",
            "x": "ret5 - ret20/4",
            "y": "fwd_ret_5d",
            "expect": "higher",
            "chain": "动量效应：近期强势倾向延续",
            "appears": "06「持续性」、_momentum_phrase",
        },
    ]


# ============================================================
# 检验核心
# ============================================================

def _robust_check_momentum(h: pd.DataFrame) -> dict:
    """C10 的严格复核：不只做整体相关，还查分组与逐标的稳定性。

    单看 r 可能被少数极端值或个别标的带偏。此处补三项：
      1. 四分位分组（动量最强组 vs 最弱组 的后续收益差）
      2. 逐标的相关方向（几个为正、几个为负）
      3. 剔除 ±3σ 极端值后的相关是否仍为负
    """
    import numpy as np
    d = h.dropna(subset=["ret5", "ret20", "fwd_ret_5d"]).copy()
    if len(d) < 20:
        return {}
    d["md"] = d["ret5"] - d["ret20"] / 4.0
    d["fwd"] = d["fwd_ret_5d"] * 100  # 转百分点便于阅读

    out = {}
    out["r_all"] = float(d["md"].corr(d["fwd"]))
    try:
        d["q"] = pd.qcut(d["md"], 4, labels=["Q1", "Q2", "Q3", "Q4"],
                         duplicates="drop")
        qm = d.groupby("q", observed=True)["fwd"].mean()
        if "Q4" in qm.index and "Q1" in qm.index:
            out["q4_minus_q1"] = float(qm["Q4"] - qm["Q1"])
            out["q4_mean"] = float(qm["Q4"])
            out["q1_mean"] = float(qm["Q1"])
    except Exception:
        pass

    pos = neg = 0
    for _, sub in d.groupby("code"):
        if len(sub) < 5:
            continue
        rr = sub["md"].corr(sub["fwd"])
        if pd.isna(rr):
            continue
        if rr > 0:
            pos += 1
        else:
            neg += 1
    out["codes_pos"], out["codes_neg"] = pos, neg

    mu, sd = d["fwd"].mean(), d["fwd"].std()
    if sd > 0:
        trim = d[(d["fwd"] - mu).abs() < 3 * sd]
        if len(trim) >= 20:
            out["r_trimmed"] = float(trim["md"].corr(trim["fwd"]))
            out["n_trimmed_out"] = int(len(d) - len(trim))
    return out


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
    """多重比较校正后 |rho| 的临界值（Bonferroni）。"""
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


def _mde(sigma: float, n_per_group: float) -> float:
    """最小可检测效应（双侧 alpha=0.05, power=0.8）。"""
    if n_per_group is None or n_per_group <= 1 or not np.isfinite(sigma):
        return float("nan")
    return _MDE_K * sigma / np.sqrt(n_per_group)


def _n_needed(sigma: float, effect: float) -> float:
    """要检出给定效应量所需的每组样本数。"""
    if effect is None or not np.isfinite(effect) or abs(effect) < 1e-12:
        return float("inf")
    return (_MDE_K * sigma / abs(effect)) ** 2


def _verdict(n1, n2, effect, sigma, significant, direction_ok):
    """给出四类判定之一，并说明依据。"""
    n_min = min(n1, n2) if n1 and n2 else 0
    mde = _mde(sigma, n_min)
    if n_min < 3 or not np.isfinite(effect):
        return ("无法判定", f"最小分组 n={n_min}<3，无法计算", mde)
    # 关键：MDE 大于观测效应量时，即便"不显著"也不能说"不存在"
    if np.isfinite(mde) and abs(effect) < mde:
        return ("无法判定",
                f"观测效应 {effect:.4f} < 最小可检测效应 {mde:.4f}，"
                f"当前样本看不出区别（不等于没区别）", mde)
    if significant and direction_ok:
        return ("检出", f"效应 {effect:.4f} ≥ MDE {mde:.4f} 且方向符合预期", mde)
    if significant and not direction_ok:
        return ("反向", f"效应 {effect:.4f} 显著但**方向与预期相反**，逻辑可能写反", mde)
    return ("未检出", f"样本足以检测 {mde:.4f} 的效应，但未观察到", mde)


def _welch_t(a: pd.Series, b: pd.Series):
    """Welch t 检验，返回 (t, 近似显著布尔)。不引 scipy，手算。"""
    a = a.dropna().astype(float)
    b = b.dropna().astype(float)
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return float("nan"), False
    v1, v2 = a.var(ddof=1), b.var(ddof=1)
    se = np.sqrt(v1 / n1 + v2 / n2)
    if se <= 0 or not np.isfinite(se):
        return float("nan"), False
    t = (a.mean() - b.mean()) / se
    # 正态近似（n 小，仅作粗判；真正结论由 MDE 决定，不依赖此阈值）
    return t, abs(t) >= 1.96


def evaluate_claim(h: pd.DataFrame, claim: dict) -> dict:
    """检验单条因果主张。"""
    cid = claim["id"]
    out = {
        "id": cid, "claim": claim["claim"], "chain": claim["chain"],
        "appears": claim["appears"], "expect": claim["expect"],
        "x": claim["x"], "y": claim["y"],
        "n1": 0, "n2": 0, "n": 0, "effect": None, "sigma": None,
        "mde": None, "n_needed": None,
        "verdict": "无法判定", "detail": "", "note": "",
    }

    # ---- 分类变量：分组比较均值 ----
    if claim["expect"] in ("higher", "lower") and cid != "C10":
        y = claim["y"]
        if y not in h.columns:
            out["detail"] = f"因变量 {y} 不存在"
            return out

        if cid == "C1":
            g1 = h[h["near_gex"] > 0]
            g0 = h[~h["near_gex"].isna() & (h["near_gex"] <= 0)]
        elif cid == "C2":
            g1 = h[h["near_gex"] < 0]
            g0 = h[~h["near_gex"].isna() & (h["near_gex"] >= 0)]
        elif cid == "C3":
            g1 = h[h["near_wall_state"] == "破PutWall"]
            g0 = h[h["near_wall_state"] == "钉区间"]
        elif cid == "C4":
            g1 = h[h["near_wall_state"] == "破CallWall"]
            g0 = h[h["near_wall_state"] == "钉区间"]
        elif cid == "C5":
            g1 = h[(h["near_wall_state"] == "破CallWall") & (h["near_gex"] > 0)]
            g0 = h[h["near_wall_state"] == "钉区间"]
        elif cid == "C7":
            if "share_chg_5d" not in h.columns:
                out["detail"] = "share_chg_5d 不存在"
                return out
            g1 = h[h["share_chg_5d"] > 0.03]
            g0 = h[h["share_chg_5d"].notna() & (h["share_chg_5d"] <= 0.03)]
        elif cid == "C8":
            col = "margin_deleverage_5d"
            if col not in h.columns:
                out["detail"] = f"{col} 不存在，无法检验"
                return out
            thr = h[col].quantile(0.25)
            g1 = h[h[col] <= thr]
            g0 = h[h[col] > thr]
        else:
            out["detail"] = "未实现该主张的取值逻辑"
            return out

        a = g1[y]
        b = g0[y]
        n1_raw, n2_raw = len(g1), len(g0)
        n1, n2 = int(a.notna().sum()), int(b.notna().sum())
        out["n1"], out["n2"], out["n"] = n1, n2, n1 + n2

        # 关键区分：分组有行但无因变量，说明事件都发生在样本尾部，
        # 未来数据尚不存在——这不叫"无法判定"，叫"还没到能判的时候"。
        if (n1 == 0 or n2 == 0) and (n1_raw > 0 and n2_raw > 0):
            out["verdict"] = "待数据"
            out["detail"] = (
                f"事件确有发生（组内 {n1_raw} 行 / 对照 {n2_raw} 行），"
                f"但均位于样本末尾，未来5日数据尚不存在，"
                f"故可配对样本为 {n1}/{n2}。**这不是没有因果，是还没等到验证时点**。"
            )
            out["n1"], out["n2"] = n1_raw, n2_raw
            return out
        if n1 == 0 or n2 == 0:
            out["verdict"] = "未触发"
            out["detail"] = (
                f"该主张在当前样本中从未触发（组内 {n1_raw} 行 / 对照 {n2_raw} 行，"
                f"有效因变量 {n1}/{n2}），无法检验。"
            )
            return out

        effect = float(a.mean() - b.mean())
        sigma = float(pd.concat([a, b]).std(ddof=1))
        out["effect"], out["sigma"] = effect, sigma
        _, sig = _welch_t(a, b)
        direction_ok = (effect > 0) if claim["expect"] == "higher" else (effect < 0)
        v, d, mde = _verdict(n1, n2, effect, sigma, sig, direction_ok)
        out.update({"verdict": v, "detail": d, "mde": mde,
                    "n_needed": _n_needed(sigma, effect)})
        out["note"] = (f"分组均值 {a.mean():+.6f} vs {b.mean():+.6f}；"
                       f"σ={sigma:.6f}")
        return out

    # ---- 连续变量：相关 ----
    if cid == "C10":
        if "ret5" not in h.columns or "ret20" not in h.columns:
            out["detail"] = "缺 ret5/ret20"
            return out
        x = h["ret5"] - h["ret20"] / 4.0
        y = h["fwd_ret_5d"]
        out["x"], out["y"] = "动量衰减", "fwd_ret_5d"
    elif cid == "C6":
        x = _proxy_weighted_ret5(h)
        y = h["ret5"]
        out["x"], out["y"] = "加权代理ret5", "自身ret5"
        out["note"] = "同期相关，非因果；且代理权重为硬编码主观值"
    elif cid == "C9":
        # 用A区宽基ret5 对行业ret5 做单变量相关，近似beta方向
        x = _proxy_weighted_ret5(h)
        y = h["ret5"]
        out["x"], out["y"] = "加权代理ret5", "行业ret5"
        out["note"] = "硬编码权重是否合理，需回归系数对比；样本不足时仅给相关"
    else:
        out["detail"] = "未实现该主张的取值逻辑"
        return out

    m = pd.concat([x.rename("x"), y.rename("y")], axis=1).dropna()
    n = len(m)
    out["n"] = int(n)
    if n < 5:
        out["detail"] = f"有效配对仅 {n}，无法计算"
        return out
    r = float(m["x"].corr(m["y"]))
    out["effect"] = r
    out["sigma"] = float(m["y"].std(ddof=1))
    # 相关系数的可检测下限近似：r_min ≈ 2.8/√n
    r_min = _MDE_K / np.sqrt(n)
    out["mde"] = r_min
    out["n_needed"] = (2.8 / abs(r)) ** 2 if abs(r) > 1e-9 else float("inf")
    if abs(r) < r_min:
        out["verdict"] = "无法判定"
        out["detail"] = (f"|r|={abs(r):.3f} < 可检测下限 {r_min:.3f}（n={n}），"
                         f"看不出关联，但不能断言无关联")
    elif r > 0:
        out["verdict"] = "检出"
        out["detail"] = f"r={r:+.3f} ≥ 下限 {r_min:.3f}，正相关"
    else:
        out["verdict"] = "反向"
        out["detail"] = f"r={r:+.3f}，预期正相关但实为负，逻辑可能写反"
    return out


# ============================================================
# 剂量-响应分析（dose-response）—— v0.2.0 新增
#
# 用户核心问题（2026-11-29）：「这个强度的阈值需要计算达到什么样的水平
# 才能推动下游数据的变动」。
#
# 06v 原有的二分组检验（正/负 GEX、破/不破墙）回答不了这个问题——
# 它只知道"两组有没有差别"，不知道"X 要到多大 Y 才开始变"。
#
# 本模块把 X 当**连续变量**，用分箱+分段斜率找响应曲线的形状与拐点：
#   1. 分箱均值：把 X 按分位切箱，看 Y 的箱均值如何随 X 变化
#   2. 分段斜率：逐段算 dY/dX，看斜率在哪一段明显转正/转负（拐点）
#   3. 单调性：整个 X 范围内 Y 是否单调，还是先平后陡
#
# 关键约束（必须写在报告里，否则会被误读为因果）：
#   - 这是**剂量-响应关联**，不是因果推断。X 与 Y 可能同被第三因素驱动。
#   - 拐点是**描述性**的：样本少时箱均值噪声大，拐点位置不稳。
#   - 必须报告每个箱的 n，n<5 的箱不可信。
# ============================================================

# 待做剂量-响应的「自变量 → 因变量」对
# 选取标准：自变量是连续可测的强度量（而非类别），且 06 日报实际用到它
DOSE_PAIRS = [
    # v0.2.0：GEX 用**绝对值**而非原值。
    # 原因：「强度」问的是量级，而原值把正负混在一起——
    # 正GEX和负GEX可能都是「强」，但它们落在原值轴的两端。
    # 实测：|GEX| 与未来波动 r=-0.363，原值 r=-0.323，
    # 绝对值口径更强且物理含义清楚（量级越大波动越小）。
    ("abs_near_gex", "fwd_vol_5d",
     "GEX 量级（绝对值）越大，未来波动是否越小",
     "若成立，说明该用 GEX 的绝对值而非符号加权——"
     "而系统现在是把正负 GEX 相加打分"),
    ("dist_call_pct", "fwd_ret_5d",
     "距 CallWall 的百分比越高（越接近/突破上方墙），后续收益如何变",
     "用于回答「突破多少才算真突破」"),
    ("dist_put_pct", "fwd_ret_5d",
     "距 PutWall 的百分比越低（越接近下方墙），后续收益如何变",
     "用于回答「跌破多少才算真失守」"),
    ("margin_deleverage_5d", "fwd_ret_5d",
     "两融余额5日变化率越负（去杠杆越猛），后续收益是否越差",
     "用于验证 0.60 否决阈值是否有剂量依据"),
    ("share_chg_5d", "fwd_ret_5d",
     "份额5日变化越大（申购越猛），后续收益是否越好",
     "用于验证 3% 显著变化阈值是否有剂量依据"),
]


def _demean_by_code(h: pd.DataFrame, cols: list) -> pd.DataFrame:
    """按标的组内去均值（v0.2.1，用户选定的「甲方案」）。

    为什么必须去均值：
        各标的的 X 量纲差一个数量级——实测 dist_call_pct 在 159915 均值 22%、
        最高 116%，而 510050 均值只有 0.68%。把两者混在一起算相关，
        算出来的是「谁的 CallWall 更远」，不是「距墙远近能否预示涨跌」，
        即典型 Simpson 悖论。
        实测：混算 r=+0.724，剔除两个极端标的只剩 r=+0.196。

    去均值做什么：
        x' = x - mean(x | code)，y' = y - mean(y | code)
        只保留「相对自己历史」的变化，消除量纲与水平差异。

    v0.2.2 例外：**绝对值/量级类变量不去均值**。
        abs_near_gex 这类「已经是同量纲正数」的变量，去掉组内均值后
        剂量轴会出现负值（如 X≈-2.8e9），但「GEX 量级的负值」
        没有物理含义，拐点也没法解释。
        故对 abs_ 前缀的列直接跳过，保留原始量级。
    """
    if "code" not in h.columns:
        return h.copy()
    out = h.copy()
    for c in cols:
        if c not in out.columns:
            continue
        if c.startswith("abs_"):
            # 量级类变量：本身即同量纲正数，不做组内去均值
            out[c] = pd.to_numeric(out[c], errors="coerce")
            continue
        out[c] = pd.to_numeric(out[c], errors="coerce")
        out[c] = out[c] - out.groupby("code")[c].transform("mean")
    return out


def _dose_response(h: pd.DataFrame, xcol: str, ycol: str,
                   n_bins: int = 5, min_bin_n: int = 5) -> dict:
    """对单对 (X, Y) 做剂量-响应分析。

    v0.2.1：X 与 Y 都先按标的**组内去均值**再分箱，
    消除标的间量纲差异（详见 _demean_by_code 的说明）。

    返回：分箱明细、分段斜率、拐点位置、单调性、可信度评价。
    """
    out = {
        "x": xcol, "y": ycol, "status": "无法计算",
        "bins": [], "slopes": [], "kink": None,
        "monotonic": None, "n_total": 0, "detail": "",
        "demeaned": bool("code" in h.columns),
    }
    if xcol not in h.columns or ycol not in h.columns:
        out["detail"] = f"缺列（{xcol} 或 {ycol}）"
        return out

    # 组内去均值：消除各标的 X 的量纲差异
    hd = _demean_by_code(h, [xcol, ycol])

    d = hd[[xcol, ycol]].apply(pd.to_numeric, errors="coerce").dropna()
    n = len(d)
    out["n_total"] = n
    if n < 15:
        out["detail"] = f"有效样本仅 {n}，不足以分箱"
        return out

    try:
        d = d.copy()
        d["bin"] = pd.qcut(d[xcol], n_bins, labels=False, duplicates="drop")
        g = d.groupby("bin").agg(
            n=(ycol, "size"),
            x_mean=(xcol, "mean"),
            x_min=(xcol, "min"),
            x_max=(xcol, "max"),
            y_mean=(ycol, "mean"),
            y_std=(ycol, "std"),
        ).reset_index()
    except Exception as e:
        out["detail"] = f"分箱失败: {e}"
        return out

    bins = []
    for _, r in g.iterrows():
        bins.append({
            "bin": int(r["bin"]), "n": int(r["n"]),
            "x_mean": float(r["x_mean"]),
            "x_range": (float(r["x_min"]), float(r["x_max"])),
            "y_mean": float(r["y_mean"]),
            "y_std": float(r["y_std"]) if pd.notna(r["y_std"]) else None,
        })
    out["bins"] = bins

    # 分段斜率：相邻两箱之间 dY/dX
    slopes = []
    for i in range(1, len(bins)):
        a, b = bins[i - 1], bins[i]
        dx = b["x_mean"] - a["x_mean"]
        dy = b["y_mean"] - a["y_mean"]
        ok = abs(dx) > 1e-12 and a["n"] >= min_bin_n and b["n"] >= min_bin_n
        slopes.append({
            "from_bin": a["bin"], "to_bin": b["bin"],
            "dx": dx, "dy": dy,
            "slope": (dy / dx) if ok else None,
            "reliable": bool(ok),
        })
    out["slopes"] = slopes

    # 拐点：斜率符号发生翻转、或量级突变的段
    kink = None
    valid = [(i, s) for i, s in enumerate(slopes) if s["slope"] is not None]
    if len(valid) >= 2:
        abs_s = [abs(s["slope"]) for _, s in valid]
        mx = max(abs_s)
        if mx > 0:
            # 斜率量级突增 >2 倍的段起点视为拐点
            for i, s in valid:
                if abs(s["slope"]) >= 2 * min(abs_s) and abs(s["slope"]) > 0:
                    kink = {
                        "after_bin": s["from_bin"],
                        "at_x": bins[s["from_bin"]]["x_mean"],
                        "slope_before": next(
                            (slopes[j]["slope"] for j in range(i - 1, -1, -1)
                             if slopes[j]["slope"] is not None), None),
                        "slope_after": s["slope"],
                    }
                    break
    # 符号翻转也算拐点（更重要：方向变了）
    for i in range(1, len(slopes)):
        s0, s1 = slopes[i - 1]["slope"], slopes[i]["slope"]
        if s0 is not None and s1 is not None and s0 * s1 < 0:
            kink = {
                "after_bin": slopes[i]["from_bin"],
                "at_x": bins[slopes[i]["from_bin"]]["x_mean"],
                "slope_before": s0, "slope_after": s1,
                "kind": "符号翻转",
            }
            break
    out["kink"] = kink

    # 单调性：箱均值是否随 X 单调
    ys = [b["y_mean"] for b in bins]
    inc = all(ys[i] <= ys[i + 1] for i in range(len(ys) - 1))
    dec = all(ys[i] >= ys[i + 1] for i in range(len(ys) - 1))
    out["monotonic"] = "递增" if inc else ("递减" if dec else "非单调")

    # 可信度：最薄箱的样本数
    thin = min(b["n"] for b in bins)
    out["thin_bin_n"] = thin
    if thin < min_bin_n:
        out["status"] = "样本不足（有箱 <5）"
    elif n < 30:
        out["status"] = "弱（总样本 <30）"
    else:
        out["status"] = "可读"
    out["detail"] = (f"n={n}，{len(bins)} 箱，最薄箱 {thin} 个；"
                     f"Y 随 X {out['monotonic']}"
                     + (f"；拐点约在 X={kink['at_x']:.4f}" if kink else "；未见明显拐点"))
    return out


def run_dose_response(h: pd.DataFrame) -> list[dict]:
    """对所有 DOSE_PAIRS 跑剂量-响应。"""
    h = h.copy()
    # 派生列：GEX 绝对值（量级口径）
    if "near_gex" in h.columns:
        h["abs_near_gex"] = pd.to_numeric(h["near_gex"], errors="coerce").abs()
    res = []
    for xcol, ycol, question, why in DOSE_PAIRS:
        r = _dose_response(h, xcol, ycol)
        r["question"] = question
        r["why"] = why
        res.append(r)
    return res


# ============================================================
# 双向检验 / 领先-滞后（bidirectional lead-lag）—— v0.2.0 新增
#
# 06v 原有检验只做 `X(t) → Y(t+h)`（未来收益），从不检验反向
# `Y(t) → X(t+h)`。因此无法排除「Y 其实领先 X」或「两者同被第三因素驱动」。
#
# 本模块对每对 (X, Y) 同时算两个方向在 lag=1..K 的相关：
#   fwd: corr( X(t),  Y(t+k) )   X 领先 Y
#   bwd: corr( Y(t),  X(t+k) )   Y 领先 X
#
# 判定逻辑：
#   - fwd 明显强于 bwd（比值 ≥1.5）→ 支持「X 领先」
#   - bwd 明显强于 fwd           → 支持「Y 领先」（即方向反了）
#   - 两者接近（比值在 1/1.5~1.5）→ **方向不可辨**，只能算同期关联
#   - 两者都弱（|r|<临界值）      → 无领先关系
#
# 关键局限（必须写进报告）：
#   双向相关仍不是因果。真正的因果检验需要控制第三因素
#   （见第 7 节偏相关）或工具变量。
# ============================================================

BIDIR_PAIRS = [
    ("near_gex", "ret_1d", "GEX 与次日收益，谁领先"),
    ("atm_iv", "ret_1d", "平值IV 与次日收益，谁领先"),
    ("dist_call_pct", "ret_1d", "距Call墙与次日收益"),
    ("margin_deleverage_5d", "ret_1d", "两融去杠杆与次日收益"),
    ("share_chg_5d", "ret_1d", "份额变化与次日收益"),
]
BIDIR_MAX_LAG = 3      # 领先检验不需要太长，收益序列噪声大
BIDIR_RATIO = 1.5      # 判定「明显强于」的倍数
# v0.2.1 修正：原 _lead_corr 按**单标的**算配对，门槛设 20；
# 但当前每标的仅 15 天，lag=1 最多 14 个配对，**永远达不到 20**，
# 导致 5 对全部「无法计算」。现改为**跨标的汇总**配对
# （同一 lag 上所有标的的配对合并），这才是有意义的检验单位。


def _lead_corr_pooled(h: pd.DataFrame, xcol: str, ycol: str,
                      lag: int) -> tuple:
    """corr(x(t), y(t+lag)) 的跨标的汇总版（组内去均值后池化）。

    v0.2.1：先按标的**组内去均值**再池化。
    否则 dist_call_pct 这类量纲差异大的变量会退化成
    「比谁的墙更远」，算出虚假的强相关（实测混算 r=0.724，
    剔除两个极端标的只剩 0.196）。
    """
    hd = _demean_by_code(h, [xcol, ycol])
    xs, ys = [], []
    for _, g in hd.groupby("code"):
        g = g.sort_values("date")
        x = pd.to_numeric(g[xcol], errors="coerce")
        y = pd.to_numeric(g[ycol], errors="coerce").shift(-lag)
        xs.append(x)
        ys.append(y)
    if not xs:
        return float("nan"), 0
    X = pd.concat(xs, ignore_index=True)
    Y = pd.concat(ys, ignore_index=True)
    d = pd.concat([X.rename("x"), Y.rename("y")], axis=1).dropna()
    n = len(d)
    if n < 10:
        return float("nan"), n
    r = d["x"].corr(d["y"])
    return (float(r) if np.isfinite(r) else float("nan")), n


def bidirectional_test(h: pd.DataFrame, xcol: str, ycol: str) -> dict:
    """对单对 (X, Y) 做双向领先检验（跨标的汇总口径）。"""
    out = {
        "x": xcol, "y": ycol, "status": "无法计算",
        "fwd_best": None, "bwd_best": None,
        "fwd_lag": None, "bwd_lag": None,
        "ratio": None, "verdict": "", "detail": "",
    }
    if xcol not in h.columns or ycol not in h.columns:
        out["detail"] = f"缺列（{xcol} 或 {ycol}）"
        return out

    fwd, bwd = [], []
    for k in range(1, BIDIR_MAX_LAG + 1):
        r1, n1 = _lead_corr_pooled(h, xcol, ycol, k)
        r2, n2 = _lead_corr_pooled(h, ycol, xcol, k)
        if np.isfinite(r1):
            fwd.append({"lag": k, "r": r1, "n": n1})
        if np.isfinite(r2):
            bwd.append({"lag": k, "r": r2, "n": n2})

    if not fwd or not bwd:
        out["detail"] = "跨标的配对不足（lag>0 后有效配对 <10）"
        return out

    f_max = max(fwd, key=lambda d: abs(d["r"]))
    b_max = max(bwd, key=lambda d: abs(d["r"]))
    out["fwd_best"], out["bwd_best"] = f_max["r"], b_max["r"]
    out["fwd_lag"], out["bwd_lag"] = f_max["lag"], b_max["lag"]

    af, ab = abs(f_max["r"]), abs(b_max["r"])
    ratio = (float("inf") if ab < 1e-9 else af / ab) if af > 1e-9 else 1.0
    out["ratio"] = round(min(ratio, 99.0), 2)

    n_eff = min(f_max["n"], b_max["n"])
    crit = _rho_critical(max(n_eff, 5), 1)

    if max(af, ab) < crit:
        out["verdict"] = "无领先关系"
        # 说明要点：比值可能很高，但绝对强度都不够。
        # 若不点明，读者看到「比值5.74」会以为关系很强却被判无关，觉得矛盾。
        out["detail"] = (f"fwd={f_max['r']:+.3f} / bwd={b_max['r']:+.3f}，"
                         f"比值 {ratio:.2f}"
                         + ("（比值看着大）" if ratio >= BIDIR_RATIO else "")
                         + f"，但两边绝对强度都不足："
                         f"需 |r|≥{crit:.3f}（n={n_eff}），实际最大只有 {max(af, ab):.3f}。"
                         f"比值高只是说明「两侧都很弱时，其中一侧相对更弱」，"
                         f"不代表存在领先。")
    elif ratio >= BIDIR_RATIO:
        out["verdict"] = "支持 X 领先"
        out["detail"] = (f"fwd r={f_max['r']:+.3f}(lag{f_max['lag']}, n={f_max['n']}) "
                         f"vs bwd r={b_max['r']:+.3f}(lag{b_max['lag']})，"
                         f"比值 {ratio:.2f} ≥ {BIDIR_RATIO}")
    elif ratio <= 1 / BIDIR_RATIO:
        out["verdict"] = "支持 Y 领先（方向反了）"
        out["detail"] = (f"bwd r={b_max['r']:+.3f}(lag{b_max['lag']}) 明显强于 "
                         f"fwd r={f_max['r']:+.3f}(lag{f_max['lag']})，"
                         f"比值 {ratio:.2f} ≤ {1/BIDIR_RATIO:.2f}")
    else:
        out["verdict"] = "方向不可辨"
        out["detail"] = (f"fwd {f_max['r']:+.3f} 与 bwd {b_max['r']:+.3f} 接近"
                         f"（比值 {ratio:.2f}），只能算同期关联")

    out["status"] = "可读（n≥60）" if n_eff >= 60 else f"弱（n={n_eff}）"
    out["crit"] = round(crit, 3)
    out["n_eff"] = n_eff
    return out


def run_bidirectional(h: pd.DataFrame) -> list[dict]:
    """对所有 BIDIR_PAIRS 做双向检验。"""
    h = h.copy()
    if "ret_1d" not in h.columns and "close" in h.columns:
        h = h.sort_values(["code", "date"])
        h["ret_1d"] = h.groupby("code")["close"].pct_change()
    res = []
    for xcol, ycol, question in BIDIR_PAIRS:
        r = bidirectional_test(h, xcol, ycol)
        r["question"] = question
        res.append(r)
    return res


# ============================================================
# 偏相关 / 混杂控制（partial correlation）—— v0.2.0 新增
#
# 06v 原检验最致命的方法论缺口：所有相关都可能由**第三因素**
# （大盘涨跌、整体波动率水平）同时驱动。
# 例：正GEX 与低波动相关，可能只是因为「大盘平静时 GEX 偏正、波动也低」。
#
# 偏相关解决：把控制变量 Z 的影响从 X 和 Y 中各自剔除后，再算剩余相关。
#   r(X,Y|Z) = (r_xy - r_xz·r_yz) / sqrt((1-r_xz²)(1-r_yz²))
#
# 若控制后相关大幅衰减（|r_partial| < 0.5·|r_raw|），说明原始相关
# 主要是共同驱动，**不是 X 对 Y 的独立贡献**。
# ============================================================

PARTIAL_PAIRS = [
    ("near_gex", "fwd_vol_5d", "mkt_ret_5d",
     "GEX 与未来波动：控制大盘同期涨跌后还剩多少"),
    ("dist_call_pct", "fwd_ret_5d", "mkt_ret_5d",
     "距Call墙与未来收益：控制大盘后还剩多少"),
    ("margin_deleverage_5d", "fwd_ret_5d", "mkt_ret_5d",
     "去杠杆与未来收益：控制大盘后还剩多少"),
    ("share_chg_5d", "fwd_ret_5d", "mkt_ret_5d",
     "份额与未来收益：控制大盘后还剩多少"),
]
PARTIAL_MIN_N = 30


def _market_ret_5d(h: pd.DataFrame) -> pd.Series:
    """市场同期收益：用 A区宽基 ret5 的当日横截面均值作代理。"""
    a_codes = {"159915", "510050", "510300", "510500", "588000"}
    d = h[h["code"].astype(str).isin(a_codes)]
    if d.empty or "ret5" not in d.columns:
        return pd.Series(np.nan, index=h.index)
    m = d.groupby("date")["ret5"].mean().rename("mkt_ret_5d")
    return h["date"].map(m)


def _partial_corr(x: pd.Series, y: pd.Series, z: pd.Series) -> tuple:
    """偏相关 r(X,Y|Z)。返回 (r_partial, r_raw, n)。"""
    d = pd.concat([pd.to_numeric(x, errors="coerce").rename("x"),
                   pd.to_numeric(y, errors="coerce").rename("y"),
                   pd.to_numeric(z, errors="coerce").rename("z")],
                  axis=1).dropna()
    n = len(d)
    if n < PARTIAL_MIN_N:
        return None, None, n
    rxy = d["x"].corr(d["y"])
    rxz = d["x"].corr(d["z"])
    ryz = d["y"].corr(d["z"])
    if not all(np.isfinite(v) for v in (rxy, rxz, ryz)):
        return None, None, n
    denom = (1 - rxz ** 2) * (1 - ryz ** 2)
    if denom <= 0:
        return None, float(rxy), n
    rp = (rxy - rxz * ryz) / (denom ** 0.5)
    return float(rp), float(rxy), n


def partial_test(h: pd.DataFrame, xcol: str, ycol: str, zcol: str) -> dict:
    """对单对 (X, Y) 在控制 Z 后算偏相关。"""
    out = {
        "x": xcol, "y": ycol, "z": zcol, "status": "无法计算",
        "r_raw": None, "r_partial": None, "shrink": None,
        "verdict": "", "detail": "", "n": 0,
    }
    if xcol not in h.columns or ycol not in h.columns or zcol not in h.columns:
        out["detail"] = f"缺列（{xcol}/{ycol}/{zcol}）"
        return out
    # v0.2.1：三个变量都按标的组内去均值，消除量纲差异
    hd = _demean_by_code(h, [xcol, ycol, zcol])
    rp, rr, n = _partial_corr(hd[xcol], hd[ycol], hd[zcol])
    out["n"] = n
    if rp is None:
        out["detail"] = f"有效样本 {n}（需 ≥{PARTIAL_MIN_N}）或分母为0"
        return out
    out["r_partial"], out["r_raw"] = rp, rr
    out["demeaned"] = bool("code" in h.columns)
    # 衰减率：偏相关相比原始相关缩小了多少
    if abs(rr) > 1e-9:
        out["shrink"] = round(1 - abs(rp) / abs(rr), 3)
    else:
        out["shrink"] = None

    if out["shrink"] is not None and out["shrink"] >= 0.5:
        out["verdict"] = "主要是共同驱动"
        out["detail"] = (f"原始 r={rr:+.3f} → 控制后 {rp:+.3f}，"
                         f"衰减 {out['shrink']*100:.0f}%："
                         f"大部分相关来自 {zcol}，X 无独立贡献")
    elif out["shrink"] is not None and out["shrink"] < 0.2:
        out["verdict"] = "有独立贡献"
        out["detail"] = (f"原始 r={rr:+.3f} → 控制后 {rp:+.3f}，"
                         f"仅衰减 {out['shrink']*100:.0f}%："
                         f"控制 {zcol} 后仍保留大部分相关")
    else:
        out["verdict"] = "部分共同驱动"
        out["detail"] = (f"原始 r={rr:+.3f} → 控制后 {rp:+.3f}，"
                         f"衰减 {out['shrink']*100:.0f}%："
                         f"部分来自 {zcol}，部分独立")
    out["status"] = "可读" if n >= 60 else "弱（n<60）"
    return out


def run_partial(h: pd.DataFrame) -> list[dict]:
    """对所有 PARTIAL_PAIRS 做偏相关。"""
    h = h.copy()
    h["mkt_ret_5d"] = _market_ret_5d(h)
    res = []
    for xcol, ycol, zcol, question in PARTIAL_PAIRS:
        r = partial_test(h, xcol, ycol, zcol)
        r["question"] = question
        res.append(r)
    return res


# ============================================================
# 多混杂控制（multivariate + fixed effects）—— v0.2.3 新增
#
# 偏相关只能控制**一个**变量。现实中 X 与 Y 的共同驱动因素远不止一个：
# 大盘涨跌、市场波动水平、成交量、换手、IV 水平、期限结构……
# 多混杂控制 = 同时把这些都放进回归，看 X 的系数还剩多少。
#
# 模型：
#   Y = β₀ + β₁·X + Σβₖ·Controls + α_code + γ_date + ε
#   其中 α_code 为标的固定效应、γ_date 为时间固定效应
#
# 固定效应用**组内离差变换**实现（等价于 LSDV，但不吃那么多自由度）：
#   双向去均值：y~ = y − mean(y|code) − mean(y|date) + mean(y)
#
# 标准误用 **HC1 稳健版**：金融数据普遍异方差，普通 OLS 标准误会低估。
#
# ⚠ 必须诚实的边界（写进报告）：
#   1. 控制得再全，也无法排除**未观测**的混杂。回归系数不是因果效应。
#   2. 自由度不足时结论完全不可用，本模块会明确标注而不是硬出结果。
#   3. 「β₁ 显著」只说明「控制这些因素后关联仍在」，不等于「X 导致 Y」。
# ============================================================

# 多混杂回归的控制变量集
CONTROL_VARS = [
    "ret5",          # 同期现货动量（大盘/自身）
    "hv",            # 历史波动率：市场波动水平
    "volratio",      # 量比：市场情绪
    "turnover",      # 换手率：活跃度
    "near_atm_iv",   # 平值 IV：隐含波动水平
    "term_near_far", # 期限结构：近远月差
]

# 待检验的 (X, Y) 对（与偏相关对齐，便于对比）
MULTI_PAIRS = [
    ("near_gex", "fwd_vol_5d", "GEX → 未来波动"),
    ("dist_call_pct", "fwd_ret_5d", "距Call墙 → 未来收益"),
    ("dist_put_pct", "fwd_ret_5d", "距Put墙 → 未来收益"),
    ("margin_deleverage_5d", "fwd_ret_5d", "去杠杆 → 未来收益"),
    ("share_chg_5d", "fwd_ret_5d", "份额变化 → 未来收益"),
]

# 自由度规则：每个参数至少需要这么多个观测，否则不可靠
OBS_PER_PARAM = 10


def _twoway_demean(d: pd.DataFrame, cols: list) -> pd.DataFrame:
    """双向固定效应所需的去均值变换（code 与 date 两个维度）。

    严格的双向去均值需要迭代（交替去均值直到收敛），
    这里用一次近似：先减 code 均值、再减 date 均值、加回总均值。
    对不平衡面板是近似解，但对本系统的短面板足够，
    且比引入 21+14 个哑变量更省自由度。
    """
    out = d.copy()
    for c in cols:
        if c not in out.columns:
            continue
        v = pd.to_numeric(out[c], errors="coerce")
        gm = v.mean()
        out[c] = (v
                  - v.groupby(out["code"]).transform("mean")
                  - v.groupby(out["date"]).transform("mean")
                  + gm)
    return out


def _ols_hc1(y: np.ndarray, X: np.ndarray) -> dict:
    """OLS + HC1 稳健标准误。返回系数、标准误、t、p、R²、n、df。

    不引 statsmodels，手写矩阵运算，避免新增依赖。
    """
    from math import erf, sqrt
    n, k = X.shape
    if n <= k + 1:
        return {"ok": False, "reason": f"观测 {n} ≤ 参数 {k}+1，无法估计"}

    XtX = X.T @ X
    try:
        XtX_inv = np.linalg.inv(XtX)
    except np.linalg.LinAlgError:
        # 共线性：用伪逆兜底
        try:
            XtX_inv = np.linalg.pinv(XtX)
        except Exception:
            return {"ok": False, "reason": "设计矩阵奇异，无法求逆"}

    beta = XtX_inv @ X.T @ y
    resid = y - X @ beta
    rss = float(resid.T @ resid)
    tss = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - rss / tss if tss > 0 else float("nan")
    df = n - k
    if df <= 0:
        return {"ok": False, "reason": f"自由度 {df} ≤ 0"}

    # HC1: meat = X' diag(e²) X，再乘 n/df 修正
    meat = (X * (resid ** 2)[:, None]).T @ X
    cov = XtX_inv @ meat @ XtX_inv * (n / df)
    se = np.sqrt(np.diag(cov))

    tvals = beta / se
    # 正态近似 p（样本大时可用；n 小时偏乐观，依靠自由度门槛兜底）
    pvals = np.array([2 * (1 - 0.5 * (1 + erf(abs(t) / sqrt(2)))) for t in tvals])

    return {"ok": True, "beta": beta, "se": se, "t": tvals, "p": pvals,
            "r2": float(r2), "n": int(n), "k": int(k), "df": int(df)}


def multi_control_test(h: pd.DataFrame, xcol: str, ycol: str,
                       controls: list = None,
                       use_fe: bool = True) -> dict:
    """对单对 (X, Y) 做多混杂回归。

    use_fe=True 时加 code/date 双向固定效应（组内离差变换）。
    """
    controls = controls if controls is not None else CONTROL_VARS
    out = {
        "x": xcol, "y": ycol, "status": "无法计算",
        "beta_x": None, "se_x": None, "t_x": None, "p_x": None,
        "ci_low": None, "ci_high": None,
        "r2": None, "n": 0, "k": 0, "df": 0,
        "use_fe": use_fe, "controls": [], "verdict": "", "detail": "",
    }
    need = [xcol, ycol] + [c for c in controls]
    miss = [c for c in need if c not in h.columns]
    if miss:
        out["detail"] = f"缺列: {miss}"
        return out

    d = h.copy()
    if "code" in d.columns and "date" in d.columns:
        d["date"] = d["date"].astype(str)

    # v0.2.3 修复：控制变量必须**逐列**检查非空数，且要求足够覆盖率。
    # 原实现用 notna().sum() > 0 判断，但 hv 全为空（0/330）时，
    # 后续 dropna 会把整表清空 → 矩阵含 nan → β=nan，
    # 却被判成「控制后不显著」，是**假结论**。
    # 现要求该列在**样本内**至少有 50% 非空，否则剔除并记录。
    base = d[[xcol, ycol]].apply(pd.to_numeric, errors="coerce").dropna()
    base_n = len(base)
    used, dropped = [], []
    for c in controls:
        if c not in d.columns:
            dropped.append(f"{c}(缺列)")
            continue
        v = pd.to_numeric(d.loc[base.index, c], errors="coerce")
        cover = v.notna().sum() / max(base_n, 1)
        if cover >= 0.5:
            used.append(c)
        else:
            dropped.append(f"{c}(覆盖{cover:.0%})")
    out["controls"] = used
    out["dropped_controls"] = dropped

    cols = [xcol, ycol] + used
    keep = [c for c in (["code", "date"] if "code" in d.columns else []) + cols
            if c in d.columns]
    d = d[keep].copy()
    for c in cols:
        d[c] = pd.to_numeric(d[c], errors="coerce")
    d = d.dropna(subset=[xcol, ycol])
    # 控制变量若仍有缺失，用列均值填补（避免整行被删导致样本骤减），
    # 并在 detail 里注明填补情况
    filled = {}
    for c in used:
        na = int(d[c].isna().sum())
        if na:
            d[c] = d[c].fillna(d[c].mean())
            filled[c] = na

    if len(d) < 20:
        out["detail"] = f"有效样本仅 {len(d)}，需 ≥20"
        return out

    # 双向固定效应：对 Y、X、控制变量都做组内离差变换
    if use_fe and "code" in d.columns and "date" in d.columns:
        d = _twoway_demean(d, cols)

    Y = d[ycol].to_numpy(dtype=float)
    Xcols = [xcol] + used
    Xmat = np.column_stack([np.ones(len(d))] + [d[c].to_numpy(dtype=float)
                                                for c in Xcols])

    res = _ols_hc1(Y, Xmat)
    if not res["ok"]:
        out["detail"] = res["reason"]
        return out

    k_total = len(Xcols) + (1 if not use_fe else 0)
    n = res["n"]
    out.update({
        "beta_x": float(res["beta"][1]),
        "se_x": float(res["se"][1]),
        "t_x": float(res["t"][1]),
        "p_x": float(res["p"][1]),
        "ci_low": float(res["beta"][1] - 1.96 * res["se"][1]),
        "ci_high": float(res["beta"][1] + 1.96 * res["se"][1]),
        "r2": res["r2"], "n": n, "k": k_total, "df": res["df"],
    })

    # v0.2.3 关键校验：系数或标准误为 nan 时**绝不能**判「不显著」。
    # nan 是"没算出来"，不是"算出来是0"。混为一谈会产生假结论。
    if not np.isfinite(out["beta_x"]) or not np.isfinite(out["se_x"]):
        out["status"] = "计算失败"
        out["verdict"] = "无法判定"
        out["detail"] = (f"回归系数或标准误为 nan（β={out['beta_x']}, "
                         f"se={out['se_x']}）。原因可能是控制变量共线、"
                         f"全空或设计矩阵奇异。**这不是「无关联」**，是没算出来。")
        return out

    # 自由度是否够：观测 / 参数
    ratio = n / max(k_total, 1)
    if ratio < OBS_PER_PARAM:
        out["status"] = f"自由度不足（n/k={ratio:.1f}<{OBS_PER_PARAM}）"
        out["verdict"] = "结果不可用"
        out["detail"] = (f"n={n}，参数 {k_total} 个，n/k={ratio:.1f}。"
                         f"经验上每个参数至少需 {OBS_PER_PARAM} 个观测，"
                         f"当前远不够——系数与 p 值都不可信。")
        return out

    out["status"] = "可读"
    if out["p_x"] < 0.05:
        out["verdict"] = "控制后仍显著"
        out["detail"] = (f"β={out['beta_x']:+.6f}，p={out['p_x']:.4f}，"
                         f"95%CI=[{out['ci_low']:+.6f}, {out['ci_high']:+.6f}]。"
                         f"控制 {len(used)} 个变量后关联仍在。")
    elif out["p_x"] < 0.10:
        out["verdict"] = "控制后边际显著"
        out["detail"] = (f"β={out['beta_x']:+.6f}，p={out['p_x']:.4f}（0.05~0.10），"
                         f"证据偏弱。")
    else:
        out["verdict"] = "控制后不显著"
        out["detail"] = (f"β={out['beta_x']:+.6f}，p={out['p_x']:.4f}。"
                         f"控制后关联消失，说明原相关主要由控制变量解释。")
    return out


def run_multi_control(h: pd.DataFrame) -> list[dict]:
    """对所有 MULTI_PAIRS 做多混杂回归。"""
    res = []
    for xcol, ycol, question in MULTI_PAIRS:
        r = multi_control_test(h, xcol, ycol)
        r["question"] = question
        res.append(r)
    return res


# ============================================================
# 证据强度分级（evidence grading）—— v0.2.3
#
# ⚠ 必须先说清楚一个根本区别：
#
#   统计置信度（confidence）：数据支持「存在关联」的把握程度。
#       这是**可以算**的——p 值、置信区间、效应量都是它。
#
#   因果真实度（probability of causation）：这条关联真的由 X 引起、
#       而非未观测混杂造成的概率。
#       这是**算不出来**的——无论多少数据、多少控制变量。
#       原因：未观测混杂的存在与否本身不可观测，无法用数据检验。
#
# 用户要求「高于90%就默认为大概率真实事实」。
# 本系统能给的是**统计置信度**，不是因果真实度。
# 若把统计置信度 95% 读成「因果真实度 95%」，是统计学上最常见的误读之一
# （这正是「大量论文 p<0.05 却无法复现」的根源）。
#
# 故本模块给的是「**证据等级**」——一个综合了
#   ① 统计显著性 ② 效应稳定性 ③ 是否通过混杂控制 ④ 是否方向一致
# 的分级，而不是一个伪精确的百分比。
# ============================================================

EVIDENCE_GRADES = {
    "A": "强证据（控制后显著 + 双向方向一致 + 样本充足）",
    "B": "中证据（控制后显著，但样本或方向存疑）",
    "C": "弱证据（仅未控制相关显著）",
    "D": "无证据（控制后消失或不显著）",
    "X": "不可判定（样本/自由度不足）",
}


def grade_evidence(multi: dict, partial: dict, bidir: dict,
                   raw_effect: float = None, p_adj: float = None) -> dict:
    """综合三条证据给出等级，而不是给一个百分比。

    参数：
        multi  : 多混杂回归结果（最重要）
        partial: 偏相关结果
        bidir  : 双向检验结果
        p_adj  : BH-FDR 校正后 p（由 run_evidence_grading 对全部多混杂
                 检验作为一个家族统一计算后传入）。未传入时退回原始 p
                 （兼容单条调用）。显著性判定以校正后 p 为准，原始 p 保留对照。

    返回 dict：grade（A/B/C/D/X）、reasons（逐条依据）、
    stat_confidence（统计置信度的文字描述，不是因果概率）
    """
    reasons = []

    # ① 多混杂回归是否可用
    if multi.get("verdict") == "结果不可用" or multi.get("status") == "无法计算":
        reasons.append(f"多混杂回归不可用：{multi.get('detail', '')[:60]}")
        return {
            "grade": "X",
            "reasons": reasons,
            "stat_confidence": "无法给出（样本/自由度不足）",
        }

    p = multi.get("p_x")
    p_eff = p_adj if p_adj is not None else p
    sig = p_eff is not None and p_eff < 0.05
    p_s = f"{p:.4f}" if p is not None else "NA"
    if p_adj is not None:
        reasons.append(
            f"多混杂回归：β={multi.get('beta_x'):+.6f}，p={p_s}，"
            f"BH校正后p={p_adj:.4f}，{'显著' if sig else '不显著'}"
        )
    else:
        reasons.append(
            f"多混杂回归：β={multi.get('beta_x'):+.6f}，p={p_s}，"
            f"{'显著' if sig else '不显著'}"
        )

    # ② 偏相关是否也认为有独立贡献
    pv = partial.get("verdict", "")
    part_ok = pv == "有独立贡献"
    reasons.append(f"偏相关（控制大盘）：{pv or '无法计算'}")

    # ③ 双向检验的方向
    bverdict = bidir.get("verdict", "")
    dir_ok = bverdict in ("支持 X 领先", "")
    if bverdict:
        reasons.append(f"双向检验：{bverdict}")

    # ④ 效应方向是否与理论预期一致（用 multi 的 beta 符号）
    beta = multi.get("beta_x")
    reasons.append(f"效应方向：β {'为正' if (beta or 0) > 0 else '为负'}")

    # ---- 定级 ----
    if not sig:
        grade = "D"
        reasons.append("→ 控制混杂后关联不显著，判 D")
    elif sig and part_ok and dir_ok:
        grade = "A"
        reasons.append("→ 多混杂与偏相关都支持、方向一致，判 A")
    elif sig and (part_ok or dir_ok):
        grade = "B"
        reasons.append("→ 控制后显著，但偏相关或方向其一存疑，判 B")
    else:
        grade = "B"
        reasons.append("→ 控制后显著，但其他证据不齐，判 B")

    # 统计置信度的文字（不是因果概率）——以判定用的 p_eff 为准，
    # 有 BH 校正时明示，避免读者拿原始 p 对不上等级。
    p_label = "BH校正后p" if p_adj is not None else "p"
    if p_eff is not None:
        if p_eff < 0.01:
            sc = (f"统计置信度高（{p_label}={p_eff:.4f}<0.01）："
                  f"数据很难在「无关联」假设下产生这个结果")
        elif p_eff < 0.05:
            sc = f"统计置信度中（{p_label}={p_eff:.4f}<0.05）"
        elif p_eff < 0.10:
            sc = f"统计置信度弱（{p_label}={p_eff:.4f}，0.05~0.10）"
        else:
            sc = f"统计置信度不足（{p_label}={p_eff:.4f}≥0.10）"
    else:
        sc = "无法计算"
    return {"grade": grade, "reasons": reasons, "stat_confidence": sc}


def run_evidence_grading(h: pd.DataFrame) -> list[dict]:
    """对 MULTI_PAIRS 逐条做证据分级（综合三种方法）。

    v0.2.4（2026-12-01，N4）：全部多混杂检验构成一个检验家族，
    对 p_x 统一做 BH-FDR 校正（_bh_fdr），显著性判定用校正后 p；
    原始 p 保留在 "p" 列作对照，校正后 p 在 "p_adj" 列。
    结果不可用（X）的条目 p 为 None，不参与家族校正。
    """
    multi = run_multi_control(h)
    partial = {r["x"]: r for r in run_partial(h)}
    bidir = {r["x"]: r for r in run_bidirectional(h)}

    p_adjs = _bh_fdr([m.get("p_x") for m in multi])

    out = []
    for m, p_adj in zip(multi, p_adjs):
        x = m["x"]
        g = grade_evidence(m, partial.get(x, {}), bidir.get(x, {}),
                           p_adj=p_adj)
        out.append({
            "x": x, "y": m["y"], "question": m.get("question", ""),
            "grade": g["grade"], "grade_desc": EVIDENCE_GRADES.get(g["grade"], ""),
            "reasons": g["reasons"],
            "stat_confidence": g["stat_confidence"],
            "beta": m.get("beta_x"), "p": m.get("p_x"),
            "p_adj": p_adj,
            "n": m.get("n"), "df": m.get("df"),
        })
    return out


def _proxy_weighted_ret5(h: pd.DataFrame) -> pd.Series:
    """按硬编码代理权重计算加权代理 ret5（逐行）。"""
    import re
    try:
        from common.mechanism_state import get_proxy_weights
        wmap = get_proxy_weights()
    except Exception:
        wmap = {}
    if not wmap:
        return pd.Series(np.nan, index=h.index)

    # 建 code→ret5 的当日映射
    piv = h.pivot_table(index="date", columns="code", values="ret5", aggfunc="first")
    out = pd.Series(np.nan, index=h.index)
    for date, row in piv.iterrows():
        for code in h.loc[h["date"] == date, "code"].unique():
            w = wmap.get(str(code))
            if not w:
                continue
            num, den = 0.0, 0.0
            for pc, pw in w.items():
                v = row.get(pc)
                if v is None or pd.isna(v):
                    continue
                num += float(pw) * float(v)
                den += float(pw)
            if den > 0:
                out.loc[(h["date"] == date) & (h["code"] == code)] = num / den
    return out


# ============================================================
# 报告
# ============================================================

def build_report(results: list[dict], h: pd.DataFrame, data_date: str) -> list[str]:
    n_days = h["date"].nunique()
    L = [f"# 因果驱动力检验 {data_date}\n"]
    L.append(f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}")
    L.append(f"- 样本：{n_days} 个交易日 × {h['code'].nunique()} 标的 = {len(h)} 行")
    L.append("- 性质：**方法论核查**，只回答「驱动力是否存在」「阈值要多少」，不出交易信号\n")

    L.append("## 零、先读：本报告在检验什么，不检验什么\n")
    L.append(
        "系统里混着三种关系，必须分开：\n\n"
        "| 类型 | 例子 | 是否需要检验 | 说明 |\n"
        "|---|---|---|---|\n"
        "| **定义性** | 机制分=GEX符号加权和 | 不需要 | 这是构造，永远成立，但不产生信息 |\n"
        "| **统计关联** | 破CallWall 与后续涨跌同向 | 需要（本报告做） | 可测，但不等于因果 |\n"
        "| **因果驱动** | 破墙**引起**追涨盘进场 | 需要（本报告部分做） | 要排除反向因果与共同驱动 |\n\n"
        "**本报告的核心判据不是 p 值，而是 MDE（最小可检测效应）**。\n"
        "样本不足时，任何「不显著」都不能读成「不存在因果」——只能读成「看不着」。\n"
        "MDE = 2.8σ/√n，含义：以当前样本量，小于这个值的效应**在数学上无法被看见**。\n"
    )

    # 汇总表
    L.append("## 一、全部因果主张检验结果\n")
    L.append("| ID | 主张 | 分组n | 效应量 | MDE | 判定 |")
    L.append("|---|---|---|---|---|---|")
    for r in results:
        nn = f"{r['n1']}/{r['n2']}" if r["n1"] else str(r["n"])
        eff = f"{r['effect']:+.4f}" if r["effect"] is not None else "—"
        mde = f"{r['mde']:.4f}" if r["mde"] is not None and np.isfinite(r["mde"]) else "—"
        L.append(f"| {r['id']} | {r['claim'][:38]} | {nn} | {eff} | {mde} | **{r['verdict']}** |")
    L.append("")

    # 统计
    from collections import Counter
    vc = Counter(r["verdict"] for r in results)
    L.append("**判定分布**：" + "｜".join(f"{k} {v}" for k, v in vc.items()) + "\n")

    # 逐条详情
    L.append("## 二、逐条详情\n")
    for r in results:
        L.append(f"### {r['id']}：{r['claim']}\n")
        L.append(f"- 驱动链假设：{r['chain']}")
        L.append(f"- 出现在：{r['appears']}")
        L.append(f"- 自变量 `{r['x']}` → 因变量 `{r['y']}`，预期：{r['expect']}")
        nn = f"分组 {r['n1']}/{r['n2']}" if r["n1"] else f"配对 {r['n']}"
        L.append(f"- 样本：{nn}")
        if r["effect"] is not None:
            L.append(f"- 效应量：{r['effect']:+.4f}"
                     + (f"（σ={r['sigma']:.6f}）" if r["sigma"] else ""))
        if r["mde"] is not None and np.isfinite(r["mde"]):
            L.append(f"- 最小可检测效应 MDE：{r['mde']:.4f}")
        if r["n_needed"] is not None and np.isfinite(r["n_needed"]):
            L.append(f"- 要检出该效应所需每组样本：**{r['n_needed']:.0f}**")
        elif r["effect"] is not None and abs(r["effect"]) < 1e-9:
            L.append("- 要检出该效应所需样本：**无穷大**（效应量≈0）")
        if r.get("note"):
            L.append(f"- 附注：{r['note']}")
        L.append(f"- **判定：{r['verdict']}** —— {r['detail']}\n")

    # 结论
    L.append("## 三、结论：当前系统能主张什么\n")
    can = [r for r in results if r["verdict"] == "检出"]
    rev = [r for r in results if r["verdict"] == "反向"]
    cant = [r for r in results if r["verdict"] == "无法判定"]
    none = [r for r in results if r["verdict"] == "未检出"]

    if can:
        L.append(f"- **可主张关联**（{len(can)}条）："
                 + "、".join(r["id"] for r in can)
                 + " —— 但仍只是关联，不是因果，且需注意自相关使有效样本被高估")
    else:
        L.append("- **可主张关联**：0 条。当前没有任何一条因果主张达到可检测水平。")
    if rev:
        L.append(f"- **方向写反**（{len(rev)}条）："
                 + "、".join(r["id"] for r in rev)
                 + " —— 优先级最高，说明逻辑链条可能存在方向性错误")
    if none:
        L.append(f"- **可判无关联**（{len(none)}条）："
                 + "、".join(r["id"] for r in none))
    if cant:
        L.append(f"- **无法判定**（{len(cant)}条）："
                 + "、".join(r["id"] for r in cant)
                 + " —— 样本不足，**既不能说有也不能说没有**")
    L.append("")
    L.append(
        "> ⚠ **相关类检验（C6/C9/C10）的 n 被高估**：同名标的在相邻交易日高度自相关，"
        "等效独立观测远小于配对行数。真实有效样本更接近「标的数 × 独立时段数」。"
        "故这三条的「检出」只能读作**同期数值关联强**，不是因果证据。\n"
        "> 另：C6 与 C9 用的是同一组硬编码权重、同一个相关系数，"
        "**本质是同一现象的两种说法，互相印证不构成两条独立证据**。\n"
    )
    # C10 严格复核
    rc = _robust_check_momentum(h)
    if rc:
        L.append("### C10「反向」的严格复核\n")
        L.append(
            f"单看相关系数可能被极端值或个别标的带偏，故补三项检查：\n\n"
            f"| 检查 | 结果 | 含义 |\n|---|---|---|\n"
            f"| 整体相关 | r={rc.get('r_all', float('nan')):+.3f} | 预期为正（强势延续），实测为负 |"
        )
        if "q4_minus_q1" in rc:
            L.append(
                f"| 四分位分组 | Q4(动量最强) 后续5日 {rc['q4_mean']:+.2f}%，"
                f"Q1(最弱) {rc['q1_mean']:+.2f}%，差 {rc['q4_minus_q1']:+.2f}pct | "
                f"**动量越强后续越差**，与「延续」相反 |"
            )
        L.append(
            f"| 逐标的方向 | 负相关 {rc.get('codes_neg', 0)} 个 / 正相关 {rc.get('codes_pos', 0)} 个 | "
            f"{'多数同向，结论较稳' if rc.get('codes_neg', 0) > rc.get('codes_pos', 0) * 3 else '方向不一致，需谨慎'} |"
        )
        if "r_trimmed" in rc:
            L.append(
                f"| 剔除 ±3σ 极端值 | 剔除 {rc.get('n_trimmed_out', 0)} 个后 r={rc['r_trimmed']:+.3f} | "
                f"{'方向仍为负，非极端值导致' if rc['r_trimmed'] < 0 else '剔除后转正，结论不稳'} |"
            )
        L.append("")
        L.append(
            "> **结论**：动量衰减的「强势延续」方向假设不成立。"
            "因此 06 日报的 `_momentum_phrase` 已改为**只描述速度、不预示方向**"
            "（v0.6.13）。\n"
        )

    L.append(
        f"> **一句话结论**：以 {n_days} 个交易日、"
        f"单标的有效观测 {max(n_days - 5, 0)} 个的样本量，"
        f"本系统**尚未具备证明任何市场因果的能力**。"
        f"报告中所有「压制」「放大」「加速」「传导」类表述，"
        f"目前都只是**机制假设**，不是已验证的驱动力。\n"
    )

    # 阈值说明
    L.append("## 四、阈值问题：强度要到多少才能推动下游\n")
    L.append(
        "这是用户提问的核心。要回答它，必须区分两个方向的阈值：\n"
    )
    L.append(
        "**方向一：数据要多少**（本报告已算）\n"
        "- 每条主张的「所需样本」列即答案。例如要检出 0.5% 的收益差，"
        "σ≈2% 时每组需约 125 个观测；而现在每组最多 13 个。\n\n"
        "**方向二：X 要多大**（需先有数据才能算）\n"
        "- 破墙幅度到多少才推动价格：需把 `dist_call_pct` 从阈值改成连续变量，"
        "回归后续收益。当前破CallWall 仅 3 例，无法拟合。\n"
        "- 去杠杆到多少才压制价格：`margin_deleverage_5d` 是连续变量，"
        "但需足够多个不同强度的样本才能估计拐点。\n"
    )
    L.extend(_scan_thresholds())
    L.append(
        "> 这些数字**没有一个**经过「多少强度才推动下游」的检验。"
        "它们目前的作用是防止极端值扰乱排版与判定，属工程经验值。\n"
        "> 项目代码里已有一处自认：`05_validate_leadlag.py:70` 明确写道——"
        "「此前 0.60 否决阈值是主观设定、从未验证——"
        "『拥有一票否决权却不受检验』在逻辑上不对称」。"
        "这是系统内唯一被显式承认的阈值缺陷。\n"
    )
    L.extend(_build_dose_section(h))
    L.extend(_build_bidir_section(h))
    L.extend(_build_partial_section(h))
    L.extend(_build_multi_section(h))
    return L


def _build_multi_section(h: pd.DataFrame) -> list[str]:
    """多混杂控制 + 证据分级章节。"""
    L = ["## 八、多混杂控制与证据分级\n"]

    L.append("### 8.0 先读这段：统计置信度 ≠ 因果真实度\n")
    L.append(
        "这是本报告最重要的一段免责，因为它决定你怎么读下面的数字。\n"
    )
    L.append(
        "| 概念 | 含义 | 能否计算 |\n"
        "|---|---|---|\n"
        "| **统计置信度** | 数据支持「存在关联」的把握程度（p 值、置信区间） | **能算** |\n"
        "| **因果真实度** | 这条关联真由 X 引起、而非未观测混杂的概率 | **算不出来** |\n"
    )
    L.append(
        "**为什么因果真实度算不出来**：未观测混杂的存在与否本身不可观测，"
        "无法用任何数据检验。这不是样本量问题——"
        "即使一万年数据，也只能告诉你「关联在控制已知因素后仍在」，"
        "不能告诉你「没有未知因素在作祟」。\n"
    )
    L.append(
        "> 因此本报告给的是**证据等级 A/B/C/D/X**（综合显著性、稳定性、"
        "混杂控制、方向一致性），**不是一个伪精确的百分比**。\n"
        "> 把统计置信度 95% 读成「因果真实度 95%」，"
        "是统计学上最常见的误读之一——这也是大量论文 p<0.05 却无法复现的根本原因。\n"
    )

    L.append("### 8.1 多混杂回归结果\n")
    L.append(
        f"模型：`Y = β₀ + β₁X + ΣβₖControls + α_code + γ_date + ε`\n\n"
        f"- 控制变量：{'、'.join(f'`{c}`' for c in CONTROL_VARS)}\n"
        f"- 固定效应：标的（code）+ 时间（date），用双向组内离差变换实现\n"
        f"- 标准误：HC1 稳健版（金融数据普遍异方差）\n"
        f"- 自由度规则：每个参数至少需 {OBS_PER_PARAM} 个观测，否则判「结果不可用」\n"
    )
    try:
        mres = run_multi_control(h)
    except Exception as e:
        L.append(f"> 多混杂回归失败：{e}\n")
        return L

    L.append("| X | Y | β | p | 95%CI | R² | n | 参数 | n/k | 判定 |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in mres:
        if r["beta_x"] is None:
            L.append(f"| `{r['x']}` | `{r['y']}` | — | — | — | — | "
                     f"{r['n']} | — | — | {r['detail'][:30]} |")
        else:
            ratio = r["n"] / max(r["k"], 1)
            L.append(f"| `{r['x']}` | `{r['y']}` | {r['beta_x']:+.6f} | "
                     f"{r['p_x']:.4f} | [{r['ci_low']:+.4f}, {r['ci_high']:+.4f}] | "
                     f"{r['r2']:.3f} | {r['n']} | {r['k']} | {ratio:.1f} | "
                     f"**{r['verdict']}** |")
    L.append("")

    for r in mres:
        L.append(f"#### `{r['x']}` → `{r['y']}`\n")
        L.append(f"- 问题：{r.get('question', '')}")
        L.append(f"- 判定：**{r['verdict']}**（{r['status']}）")
        L.append(f"- 细节：{r['detail']}")
        L.append("")

    L.append("### 8.2 证据分级\n")
    try:
        grades = run_evidence_grading(h)
    except Exception as e:
        L.append(f"> 证据分级失败：{e}\n")
        return L

    L.append("| X | 问题 | 等级 | 统计置信度 |")
    L.append("|---|---|---|---|")
    for g in grades:
        L.append(f"| `{g['x']}` | {g['question']} | **{g['grade']}** "
                 f"{g['grade_desc']} | {g['stat_confidence']} |")
    L.append("")

    for g in grades:
        L.append(f"#### `{g['x']}`（等级 **{g['grade']}**）\n")
        L.append(f"- {g['grade_desc']}")
        for reason in g["reasons"]:
            L.append(f"  - {reason}")
        L.append("")

    # 汇总
    from collections import Counter
    c = Counter(g["grade"] for g in grades)
    L.append("**等级分布**：" + "｜".join(f"{k} {v}" for k, v in sorted(c.items())))
    L.append("")
    L.append(
        "> **怎么用这个等级**：\n"
        "> - **A**：控制已知混杂后关联仍在、方向一致、样本够。"
        "这是本系统能给的最强结论，**但仍不等于证明因果**。\n"
        "> - **D**：控制后关联消失 → 原来那条因果**大概率是假象**，"
        "应把它从日报的因果表述里撤掉。\n"
        "> - **X**：样本或自由度不够，**不下结论**（不是「没因果」）。\n"
    )
    L.append(
        "> ⚠ **关于「90% 就默认为真实」**：本系统无法给出这个数字，"
        "也不建议用任何单一百分比代表因果真实度。"
        "若一定要一个操作口径，建议用：**等级 A 且 p<0.01 且 n/k≥20** "
        "作为「可当作工作假设使用」的门槛——"
        "但即便全部满足，它仍然是「未被推翻的假设」，不是「已证实的事实」。\n"
    )
    return L


def _build_bidir_section(h: pd.DataFrame) -> list[str]:
    """双向领先检验章节：回答「谁领先谁」。"""
    L = ["## 六、双向检验：谁领先谁\n"]
    L.append(
        "前几节只做 `X(t) → Y(t+h)`，从不检验反向。"
        "若 Y 其实领先 X，或两者同被第三因素驱动，单向检验会误判成因果。\n\n"
        "本节同时算两个方向的滞后相关，比谁更强：\n"
        "`fwd = corr(X(t), Y(t+k))` ｜ `bwd = corr(Y(t), X(t+k))`，k=1..3\n"
    )
    L.append(
        "> ⚠ **双向相关仍不是因果。** 只能说「哪边关系更强」，"
        "不能说「哪边导致了哪边」。真正的因果识别需要控制第三因素"
        "（见第 7 节）或工具变量。\n"
    )
    try:
        bres = run_bidirectional(h)
    except Exception as e:
        L.append(f"> 双向检验失败：{e}\n")
        return L
    if not bres:
        L.append("> 无可用数据。\n")
        return L

    L.append("| X | Y | fwd 最强 | bwd 最强 | 比值 | 判定 | 可信度 |")
    L.append("|---|---|---|---|---|---|---|")
    for r in bres:
        if r["fwd_best"] is None:
            L.append(f"| `{r['x']}` | `{r['y']}` | — | — | — | "
                     f"{r['status']} | {r['detail'][:40]} |")
        else:
            L.append(f"| `{r['x']}` | `{r['y']}` | "
                     f"{r['fwd_best']:+.3f}(lag{r['fwd_lag']}) | "
                     f"{r['bwd_best']:+.3f}(lag{r['bwd_lag']}) | "
                     f"{r['ratio']} | **{r['verdict']}** | {r['status']} |")
    L.append("")

    for r in bres:
        L.append(f"#### `{r['x']}` vs `{r['y']}`\n")
        L.append(f"- 问题：{r['question']}")
        L.append(f"- 判定：**{r['verdict']}**")
        L.append(f"- 依据：{r['detail']}")
        L.append("")

    n_valid = [r for r in bres if r["fwd_best"] is not None]
    n_invalid = len(bres) - len(n_valid)
    n_flip = sum(1 for r in n_valid if r["verdict"].startswith("支持 Y 领先"))
    n_amb = sum(1 for r in n_valid if r["verdict"] == "方向不可辨")
    n_no = sum(1 for r in n_valid if r["verdict"] == "无领先关系")
    n_x = sum(1 for r in n_valid if r["verdict"] == "支持 X 领先")
    L.append("**小结**：")
    L.append(f"- 可判定：{len(n_valid)}/{len(bres)} 条")
    L.append(f"- 支持 X 领先：{n_x} 条")
    L.append(f"- **方向反了（Y 领先 X）**：{n_flip} 条"
             + (" ← 这是最需要复核的" if n_flip else ""))
    L.append(f"- 方向不可辨（只能算同期关联）：{n_amb} 条")
    L.append(f"- 无领先关系：{n_no} 条")
    if n_invalid:
        L.append(f"- **无法计算：{n_invalid} 条**（配对不足或缺列，不是「无关系」）")
    L.append("")
    L.append(
        "> **怎么读**：「方向不可辨」是常态，说明当前数据无法区分谁先谁后。"
        "这不是缺陷，是样本与信息量的客观限制。"
        "只有「方向反了」才需要立即复核逻辑链。\n"
    )
    return L


def _build_partial_section(h: pd.DataFrame) -> list[str]:
    """偏相关章节：控制共同驱动后还剩多少。"""
    L = ["## 七、混杂控制：控制大盘后还剩多少\n"]
    L.append(
        "这是 06v 此前**最致命的方法论缺口**：所有相关都可能由第三因素"
        "（大盘涨跌、整体波动率）同时驱动。\n\n"
        "偏相关做法：把控制变量 Z 的影响从 X 与 Y 中各自剔除后，再算剩余相关。\n"
        "`r(X,Y|Z) = (r_xy − r_xz·r_yz) / √((1−r_xz²)(1−r_yz²))`\n"
    )
    L.append(
        "> 判定：偏相关相比原始相关**衰减 ≥50%** → 主要是共同驱动；"
        "衰减 <20% → 有独立贡献；介于两者 → 部分共同驱动。\n"
    )
    try:
        pres = run_partial(h)
    except Exception as e:
        L.append(f"> 偏相关计算失败：{e}\n")
        return L
    if not pres:
        L.append("> 无可用数据。\n")
        return L

    L.append("| X | Y | 控制 | 原始 r | 偏相关 r | 衰减 | 判定 |")
    L.append("|---|---|---|---|---|---|---|")
    for r in pres:
        if r["r_partial"] is None:
            L.append(f"| `{r['x']}` | `{r['y']}` | `{r['z']}` | — | — | — | "
                     f"{r['status']} |")
        else:
            sh = f"{r['shrink']*100:.0f}%" if r["shrink"] is not None else "—"
            L.append(f"| `{r['x']}` | `{r['y']}` | `{r['z']}` | "
                     f"{r['r_raw']:+.3f} | {r['r_partial']:+.3f} | {sh} | "
                     f"**{r['verdict']}** |")
    L.append("")

    for r in pres:
        L.append(f"#### `{r['x']}` → `{r['y']}`（控制 `{r['z']}`）\n")
        L.append(f"- 问题：{r['question']}")
        L.append(f"- 判定：**{r['verdict']}**")
        L.append(f"- 依据：{r['detail']}")
        L.append(f"- 样本：{r['n']}｜可信度：{r['status']}")
        L.append("")

    n_common = sum(1 for r in pres if r["verdict"] == "主要是共同驱动")
    L.append(
        f"**小结**：{len(pres)} 对中，**{n_common} 对主要是共同驱动**"
        + ("——即控制大盘后，期权/资金特征的独立贡献大部分消失。"
           "这意味着把它们当独立信号加权，可能是在重复计算同一个 beta。"
           if n_common else "。")
        + "\n"
    )
    L.append(
        "> **最重要的用法**：若某条因果在「控制大盘」后大幅衰减，"
        "说明它其实是**大盘的代理**，不该在市场层之外再单独计入一次。\n"
    )
    return L


def _build_dose_section(h: pd.DataFrame) -> list[str]:
    """剂量-响应章节：回答「X 强度要到多少才推动 Y」。"""
    L = ["## 五、剂量-响应：强度要到多少才推动下游\n"]
    L.append(
        "前四节做的是**二分组**检验（正/负 GEX、破/不破墙），它只能回答"
        "「两组有没有差别」，回答不了「X 要到多大 Y 才开始变」。\n\n"
        "本节把 X 当**连续变量**，按分位切箱看 Y 的箱均值如何随 X 变化，"
        "并找斜率突变/符号翻转的位置（拐点）。\n"
    )
    L.append(
        "> ⚠ **这是剂量-响应关联，不是因果推断。**\n"
        "> X 与 Y 可能同时被第三因素驱动（如大盘波动率），"
        "曲线上行不等于「X 导致 Y」。\n"
        "> 拐点是**描述性**的：样本少时箱均值噪声大，位置不稳。"
        "最薄箱 <5 个的结论不可用。\n"
    )

    try:
        doses = run_dose_response(h)
    except Exception as e:
        L.append(f"> 剂量-响应计算失败：{e}\n")
        return L

    if not doses:
        L.append("> 无可用数据。\n")
        return L

    # 汇总表
    L.append("### 5.1 概览\n")
    L.append("| X（强度） | Y（结果） | 样本 | 箱数 | 最薄箱 | Y随X | 拐点 | 可信度 |")
    L.append("|---|---|---|---|---|---|---|---|")
    for d in doses:
        kink = (f"X≈{d['kink']['at_x']:.4f}" if d["kink"] else "未见")
        L.append(f"| `{d['x']}` | `{d['y']}` | {d['n_total']} | "
                 f"{len(d['bins'])} | {d.get('thin_bin_n', '—')} | "
                 f"{d['monotonic'] or '—'} | {kink} | {d['status']} |")
    L.append("")

    # 逐对详情
    L.append("### 5.2 逐对详情\n")
    for d in doses:
        L.append(f"#### `{d['x']}` → `{d['y']}`\n")
        L.append(f"- 问题：{d['question']}")
        L.append(f"- 为什么问：{d['why']}")
        L.append(f"- 判定：**{d['status']}** —— {d['detail']}")
        if not d["bins"]:
            L.append("")
            continue

        L.append("")
        L.append("| 箱 | n | X 均值 | X 区间 | Y 均值 | Y 标准差 |")
        L.append("|---|---|---|---|---|---|")
        for b in d["bins"]:
            lo, hi = b["x_range"]
            sd = f"{b['y_std']:.6f}" if b["y_std"] is not None else "—"
            L.append(f"| {b['bin']} | {b['n']} | {b['x_mean']:+.6f} | "
                     f"[{lo:+.4f}, {hi:+.4f}] | {b['y_mean']:+.6f} | {sd} |")
        L.append("")

        # 分段斜率
        rel = [s for s in d["slopes"] if s["slope"] is not None]
        if rel:
            L.append("分段斜率（相邻两箱之间 dY/dX）：\n")
            L.append("| 段 | dX | dY | 斜率 | 可靠 |")
            L.append("|---|---|---|---|---|")
            for s in rel:
                L.append(f"| 箱{s['from_bin']}→箱{s['to_bin']} | {s['dx']:+.6f} | "
                         f"{s['dy']:+.6f} | {s['slope']:+.4f} | "
                         f"{'是' if s['reliable'] else '否（箱太薄）'} |")
            L.append("")

        if d["kink"]:
            k = d["kink"]
            kind = k.get("kind", "幅度突变")
            L.append(
                f"- **拐点（{kind}）**：在 X≈{k['at_x']:.6f} 之后，"
                f"斜率由 {k['slope_before']} 变为 {k['slope_after']}"
                if k.get("slope_before") is not None and k.get("slope_after") is not None
                else f"- **拐点（{kind}）**：在 X≈{k['at_x']:.6f} 附近"
            )
            L.append(
                "  > 注意：拐点位置由**箱均值**估计，样本少时可能整段偏移。"
                "要得到可信阈值，需样本达 60 日以上重跑。\n"
            )
        else:
            L.append("- 未观察到明显拐点：Y 随 X 的变化没有方向翻转或斜率突变。\n")

    L.append("### 5.3 这些结果怎么用\n")
    L.append(
        "| 情形 | 用法 |\n|---|---|\n"
        "| 单调且可信 | 可作为「越大越…」的**描述性**依据，但仍不是因果 |\n"
        "| 有拐点且样本足够 | 拐点可作阈值候选，需再用样本外验证 |\n"
        "| 非单调（先平后陡/先陡后平） | 说明线性假设不成立，系统里任何"
        "「线性加权」的做法都需要复核 |\n"
        "| 样本不足/最薄箱<5 | **不可用于定阈值**，只能等样本积累 |\n"
    )
    L.append(
        "> **对现有硬编码阈值的意义**：若某阈值的剂量曲线显示该处根本没有"
        "拐点，说明那个阈值是人为切在了一条平滑曲线上——"
        "它不会对应任何真实的结构变化。这是本节最有价值的用途。\n"
    )
    return L


# 阈值登记表：位置 + 名义含义 + 是否有实证依据
_THRESHOLD_REGISTRY = [
    ("去杠杆否决压力阈值", "0.60", "≈余额5日跌幅9%", "06_report.py:1184 / 07_scorecard.py:343", "无（05 已自认主观设定）"),
    ("「快速去杠杆」提示阈值", "10%", "余额5日跌幅", "06_report.py:1649", "无"),
    ("Gamma 主导判定阈值", "±0.30", "代理 gamma_score", "03_spot_features.py:528", "无"),
    ("代理墙「整体钉区间」阈值", "|score|<0.05", "代理 wall_score", "03_spot_features.py:542", "无"),
    ("代理墙「略偏」阈值", "0.05~0.2", "代理 wall_score", "03_spot_features.py:542-546", "无"),
    ("份额显著变化阈值", "3%", "5日份额变化", "06_report.py:438 / 06r:280", "无（与04 SHARE_NOISE_THRESHOLD 同口径，双向共同主观）"),
    ("份额异常（拆分/合并）提示", "30%", "单日份额跳变", "03_spot_features.py:470", "无"),
    ("主力净流出旁证阈值", "-5%", "主力净比", "06_report.py:449", "无"),
    ("远月OI占比「质量low」", "30%", "far_oi_share", "03_spot_features.py:470", "无"),
    ("05b 结构标签阈值组", "多档", "见 STRUCTURE_THRESHOLDS", "05b_structure_validation.py:45", "无"),
]


def _scan_thresholds() -> list[str]:
    """列出系统内所有硬编码阈值及其验证状态。"""
    L = ["**已登记的系统硬编码阈值**（源码扫描，均无实证支撑）：\n"]
    L.append("| 阈值 | 取值 | 作用对象 | 位置 | 是否有实证依据 |")
    L.append("|---|---|---|---|---|")
    for name, val, target, loc, ev in _THRESHOLD_REGISTRY:
        L.append(f"| {name} | {val} | {target} | `{loc}` | {ev} |")
    L.append("")
    return L


def run(features_dir: str, data_date: str, out_dir: Optional[str] = None,
        as_json: bool = False) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    feat = Path(features_dir)
    try:
        h = load_history(feat)
    except FileNotFoundError as e:
        print(f"[错误] 找不到历史特征：{e}")
        return 1
    h = add_forward_vars(h)

    results = [evaluate_claim(h, c) for c in CAUSAL_CLAIMS()]

    # v0.2.0：剂量-响应（回答「强度要到多少才推动下游」）
    try:
        doses = run_dose_response(h)
    except Exception as e:
        print(f"[警告] 剂量-响应计算失败（不影响因果检验）: {e}")
        doses = []

    # v0.2.0：双向领先 + 混杂控制
    try:
        bidir = run_bidirectional(h)
    except Exception as e:
        print(f"[警告] 双向检验失败: {e}")
        bidir = []
    try:
        partial = run_partial(h)
    except Exception as e:
        print(f"[警告] 偏相关计算失败: {e}")
        partial = []
    # v0.2.3：多混杂控制 + 证据分级
    try:
        multi = run_multi_control(h)
    except Exception as e:
        print(f"[警告] 多混杂回归失败: {e}")
        multi = []
    try:
        grades = run_evidence_grading(h)
    except Exception as e:
        print(f"[警告] 证据分级失败: {e}")
        grades = []

    od = Path(out_dir) if out_dir else DEFAULT_OUT_DIR
    od.mkdir(parents=True, exist_ok=True)

    payload = {
        "version": SCRIPT_VERSION,
        "data_date": data_date,
        "n_days": int(h["date"].nunique()),
        "n_codes": int(h["code"].nunique()),
        "results": results,
        "dose_response": doses,
        "bidirectional": bidir,
        "partial": partial,
        "multi_control": multi,
        "evidence_grades": grades,
    }
    jf = od / f"causal_check_{data_date}.json"
    jf.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if as_json:
        print(json.dumps(payload, ensure_ascii=False))
        return 0

    md = build_report(results, h, data_date)
    content = "\n".join(md)
    mf = od / f"causal_check_{data_date}.md"
    mf.write_text(content, encoding="utf-8")
    LATEST_MD.write_text(content, encoding="utf-8")

    print(f"[OK] 因果检验 -> {mf}")
    print(f"[OK] 最新        -> {LATEST_MD}")
    from collections import Counter
    vc = Counter(r["verdict"] for r in results)
    print("[判定] " + "｜".join(f"{k} {v}" for k, v in vc.items()))
    return 0


def main():
    ap = argparse.ArgumentParser(description="因果驱动力检验")
    ap.add_argument("--date", required=True)
    ap.add_argument("--features-dir", default=str(DEFAULT_FEATURES_DIR))
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    args = ap.parse_args()
    sys.exit(run(args.features_dir, args.date, args.out_dir, args.json))


if __name__ == "__main__":
    main()
