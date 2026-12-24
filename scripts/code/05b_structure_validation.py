"""05b_structure_validation.py (v0.1.0)

结构标签 + 事件研究 + 提前量 + 条件胜率 + 基线对比。
完全独立，不改动 00-07 的任何规则和逻辑。

定位：
- 05 回答"期权特征本身有没有预测力"（探索性验证）；
- 08 回答"东风（结构标签）作为加分项，有没有增量价值"（确认性验证）。

输入：
- data/features/features_history.parquet（03/04 产出，标的级）
- data/indicators/indicators_{date}.parquet（02 产出，合约级；可选，缺失自动降级）

输出：
- data/validation/structure_{date}.parquet（当日结构标签）
- data/validation/structure_events_history.parquet（事件累积，按 date+code 去重）
- data/validation/structure_report_{date}.xlsx（多 sheet）
- data/validation/structure_summary_{date}.md（人看的摘要）

不做：
- 不出交易信号；
- 不改 features_history；
- 不改 06 日报；
- 不改 07 评分卡。
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

SCRIPT_VERSION = "0.1.13"

# ============ 结构标签阈值（看到结果前写死；改阈值请打时间戳）============
STRUCTURE_THRESHOLDS = {'iv_chg_high_pct': 0.9, 'iv_chg_low_pct': 0.6, 'term_slope_flat_pct': 0.7, 'liquid_ratio_min': 0.5, 'mechanical_gamma_conc': 0.3, 'mechanical_oi_top_pct': 0.1, 'mechanical_round_tol': 0.05, 'abs_far_iv_high': 0.01, 'abs_near_iv_low': 0.005, 'abs_event_both': 0.015, 'share_chg_high': 0.05}

HORIZONS = [1, 3, 5, 10, 20]
MIN_EVENTS_PER_LABEL = 5
MIN_DAYS_FOR_PCT = 10
ROLLING_WINDOW = 60

STRUCTURE_LABELS = ['A_forward', 'B_event', 'C_noise', 'D_hedge', 'E_normal', 'F_share_divergence',
                    'G_no_option', 'H_out_of_scope']

# v0.1.6: 标签语义速查（供日报与摘要引用，避免 C_noise 一词多义）
LABEL_MEANING = {
    'A_forward': '远月先动（提前量信号）',
    'B_event': '近远月同向大幅变化（事件）',
    'C_noise': '流动性差或确实无信号',
    'D_hedge': '机械对冲（做市商/结构化产品，非方向观点）',
    'E_normal': '常态（无显著结构特征）',
    'F_share_divergence': '份额背离事件（已纳入验证）',
    'G_no_option': '无自身期权，指标天然缺失（不是没信号）',
    'H_out_of_scope': '有显著份额信号但不在验证范围（主动排除，非无信号）',
}

# ============ MODULE_INFO ============
MODULE_INFO = {
    "name": "05b_structure_validation.py",
    "version": SCRIPT_VERSION,
    "inputs": [
        "data/features/features_history.parquet",
        "data/indicators/indicators_{date}.parquet（可选）",
    ],
    "outputs": [
        "data/validation/structure_{date}.parquet",
        "data/validation/structure_events_history.parquet",
        "data/validation/structure_report_{date}.xlsx",
        "data/validation/structure_summary_{date}.md",
    ],
    "key_functions": [
        "compute_structure_labels", "define_events",
        "compute_lead_time", "stratified_event_study",
        "conditional_hit_rate", "baseline_compare",
        "_share_signal_shared",
    ],
    "known_pitfalls": [
        "v0.1.4: share_signal 改为 import 04 的 share_signal_of，本地不再复制判定；04 缺失或版本不匹配直接抛错，不静默降级",
        "v0.1.6: C_noise 拆为三个标签——G_no_option(无自身期权)/H_out_of_scope(信号在验证范围外)/C_noise(真无信号或流动性差)；实测原16个C_noise全是无期权，其中6个有显著份额变化",
        "v0.1.6: 顺势类仍不进F(保持背离语义)，但07 v0.1.4起纳入评分——direction_tag只看现货指标不含份额，原不评理由不成立",
        "v0.1.5: F白名单纳入横盘吸筹/横盘派发（经用户确认）；5%阈值不动",
        "v0.1.5: 0事件的真因是双门槛错开(变化大的属顺势/横盘被白名单拦，进白名单的又不足5%)，不是near_iv顺序——F判断早在v0.1.2就已前置",
        "v0.1.4: 04 新增横盘吸筹/横盘派发两类，方向按份额增减定bullish/bearish",
        "08 完全独立，00-07 零改动；只读 features_history 和 indicators",
        "indicators parquet 缺失时降级为粗粒度标签（无 liquid/mechanical）",
        "结构标签阈值写死；看到 60 天结果前不得修改；修改必须打时间戳",
        "date 字段在 features_history 里是字符串，08 内部统一字符串比较",
        "far_oi_chg_1d 用 groupby diff 计算，features_history 里没有现成字段",
        "分位缺失时用绝对值兜底，但报告里必须标 cold_start_fallback=True",
        "A_forward 方向由 skew_chg 符号决定；B_event 方向由 near_skew_chg 符号决定",
        "条件胜率只对 A_forward 事件计算；样本<3 不下结论",
        "事件历史按 (date, code, structure_label) 去重，同日重跑不重复",
        "08 不写回任何原表；只追加 structure_events_history",
        "v0.1.1: SCRIPT_VERSION 常量仍是 0.1.0，与 MODULE_INFO.version 不一致（工具对顶层 str value 不加引号的 bug，未修；待 full_file 时同步）",
        "v0.1.1: F_share_divergence 从 history 的 share 自己算 share_chg_5d，不依赖 04 的 pct 文件；share 列缺失时降级为“无份额数据”",
        "v0.1.1: F_share_divergence 不走 IV 阈值检查，直接用 |share_chg_5d|>5% 作为事件触发",
        "v0.1.2: F_share_divergence 判断提到 near_iv 缺失返回之前——否则 B 区 17 个行业 ETF 全部被 C_noise 拦截，F 永远不会触发",
        "v0.1.2: F 优先级高于 D_hedge——份额背离是主动信号，机械对冲是被动状态；A 区宽基 ETF 份额背离时判 F 而非 D_hedge",
        "v0.1.2: share_chg_5d 需要同一 code 至少 6 天 history，冷启动期为 NaN，F 不会触发",
        "v0.1.7: 两融数据并入(margin_*列)，数据源在项目外的两融数据目录(由 common.paths.get_margin_dir 定位)，由 fetch_margin.py 下载；目录缺失时全 NaN 不阻断",
        "v0.1.7: 两融5日变化率按全局交易日历对齐后位移，不能对该标的已有行 shift(5)——深市晚一天披露会让窗口静默错位；窗口内6个观测缺一即 NaN",
        "v0.1.7: 深市无偿还额列，一律 NaN；不得用买入减余额差分反推(实测误差0.53亿)",
        "v0.1.7: 杠杆水位比分母 share(亿份)×1e8×close 是估算流通市值，份额单位由比值区间反推确认(5只标的1.7%~4.2%)，非交易所口径",
        "v0.1.7: _mech_state_of 入参可能是 dict(并入两融字段后)或 Series，直接调 .to_dict() 会对 dict 报错",
    ],
}
# ================================================================


@dataclass
class StructureManifest:
    script: str = "08_structure_validation.py"
    version: str = SCRIPT_VERSION
    python: str = ""
    run_time: str = ""
    data_date: str = ""
    features_file: str = ""
    indicators_file: str = ""
    structure_file: str = ""
    events_file: str = ""
    report_file: str = ""
    summary_file: str = ""
    n_underlying: int = 0
    n_events_today: int = 0
    n_events_total: int = 0
    label_distribution: Dict[str, int] = field(default_factory=dict)
    thresholds_snapshot: Dict[str, Any] = field(default_factory=dict)
    cold_start_fallback: bool = False
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    infos: List[str] = field(default_factory=list)

    def add_error(self, msg: str): self.errors.append(msg)
    def add_warning(self, msg: str): self.warnings.append(msg)
    def add_info(self, msg: str): self.infos.append(msg)


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _num(v, default=np.nan) -> float:
    try:
        f = float(v)
        return f if not np.isnan(f) else default
    except Exception:
        return default


def _load_share_signal_fn():
    """取 04 的 share_signal_of 作为唯一份额判定入口。

    04 文件名以数字开头，不能直接 import，故用 importlib 按路径加载。
    加载失败时抛错而非静默降级——份额判定必须与 04 完全一致，
    宁可中断也不允许两套口径并存。
    """
    import importlib.util as _ilu
    p = Path(__file__).resolve().parent / "04_percentile.py"
    if not p.exists():
        raise FileNotFoundError(f"份额判定依赖 04_percentile.py，未找到: {p}")
    spec = _ilu.spec_from_file_location("_share_signal_src", p)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载 04_percentile.py: {p}")
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    fn = getattr(mod, "share_signal_of", None)
    if fn is None:
        raise AttributeError("04_percentile.py 缺少 share_signal_of，版本不匹配")
    return fn


_SHARE_SIGNAL_FN = _load_share_signal_fn()


def _share_signal_shared(row) -> str:
    """把行传给 04 的判定函数（ NaN 归一后调用，口径完全一致）。"""
    return _SHARE_SIGNAL_FN({
        "ret5": _num(row.get("ret5")),
        "share_chg_5d": _num(row.get("share_chg_5d")),
    })


def _rolling_pct_rank(s: pd.Series, window: int = ROLLING_WINDOW,
                      min_periods: int = MIN_DAYS_FOR_PCT) -> pd.Series:
    """当前值在过去 window 个历史值中的分位（0-1）。不含当前值本身。"""
    vals = s.values.astype(float)
    out = np.full(len(vals), np.nan)
    for i in range(len(vals)):
        start = max(0, i - window)
        hist = vals[start:i]
        cur = vals[i]
        if np.isnan(cur):
            continue
        valid = hist[~np.isnan(hist)]
        if len(valid) < min_periods:
            continue
        out[i] = float((valid < cur).mean())
    return pd.Series(out, index=s.index)


def _enrich_with_changes(features: pd.DataFrame) -> pd.DataFrame:
    """在 features_history 上算 1 日变化 + 60 日 rolling 分位。

    不覆盖原列，只新增 *_chg_1d 和 *_chg_pct。
    v0.1.1：新增 share_chg_5d 和 share_signal（份额四象限）。
    """
    df = features.sort_values(["code", "date"]).copy()

    change_targets = [
        "near_atm_iv", "far_atm_iv", "mid_atm_iv",
        "near_skew", "far_skew", "mid_skew",
        "near_pcr", "far_pcr",
        "near_gex", "far_gex",
        "term_slope_iv", "term_slope_skew", "term_slope_pcr",
        "near_oi", "far_oi", "near_oi_share", "far_oi_share",
    ]

    for feat in change_targets:
        if feat not in df.columns:
            continue
        df[f"{feat}_chg_1d"] = df.groupby("code")[feat].diff(1)
        df[f"{feat}_chg_pct"] = df.groupby("code")[f"{feat}_chg_1d"].transform(
            lambda s: _rolling_pct_rank(s)
        )

    # v0.1.1：份额变化率 + 四象限信号（从 history 原始 share 自己算）
    if "share" in df.columns:
        def _pct_chg5(s):
            prev = s.shift(5)
            v = s / prev - 1
            return v.replace([np.inf, -np.inf], np.nan)

        df["share_chg_5d"] = df.groupby("code")["share"].transform(_pct_chg5)

        # v0.1.4: 复用 04 的唯一判定入口，不再本地复制一份。
        # 原本地实现与 04 同样有 ret5==0 落空的 bug，
        # 两处各修一次极易漂移，故统一 import。
        def _share_signal_row(row):
            """兼容外壳：保留原函数名，判定统一走 04 的 share_signal_of。"""
            return _share_signal_shared(row)

        df["share_signal"] = df.apply(_share_signal_row, axis=1)
    else:
        df["share_chg_5d"] = np.nan
        df["share_signal"] = "无份额数据"

    return df


# ---------------------------------------------------------------------------
# 合约级：流动性过滤 + 机械对冲识别（只在 indicators parquet 存在时跑）
# ---------------------------------------------------------------------------

def _find_time_col(df: pd.DataFrame) -> Optional[str]:
    for c in ["last_time", "最新时间", "时间", "snapshot_time"]:
        if c in df.columns:
            return c
    return None


def _parse_lt(t: str) -> Optional[str]:
    """把各种时间格式归一成 'HH:MM:SS' 字符串，用于比较。失败返回 None。"""
    s = str(t).strip()
    if not s:
        return None
    # 含日期：取最后一段
    if " " in s:
        s = s.split(" ")[-1]
    parts = s.split(":")
    if len(parts) < 2:
        return None
    try:
        hh = int(parts[0])
        mm = int(parts[1])
        ss = int(parts[2]) if len(parts) > 2 else 0
        return f"{hh:02d}:{mm:02d}:{ss:02d}"
    except Exception:
        return None


def _mark_contract_liquidity(df: pd.DataFrame) -> pd.DataFrame:
    """标记合约流动性。v0.1.9（真实性原则 2026-11-29）：缺失不再冒充不合格。

    旧版 volume/oi 缺失 fillna(0) → 判成"流动性差"，末笔时间缺失 fillna(True)
    → 当"数据新鲜"。前者把"不知道成交量"误判成"没人交易"，
    后者把"不知道时效"当成"刚到"，两者都是静默顶替。
    现在：数据缺失 → 该合约流动性**未知**（NaN），不计入"有流动性"也不判"无流动性"；
    时效缺失 → 不阻断但单独记录，不冒充新鲜。
    """
    df = df.copy()
    vol = pd.to_numeric(df.get("volume"), errors="coerce")
    oi = pd.to_numeric(df.get("oi"), errors="coerce")

    lt_col = _find_time_col(df)
    if lt_col is not None:
        lt_norm = df[lt_col].apply(_parse_lt)
        # 时效三态：True=新鲜 / False=过旧(否决) / None=未知(不否决但记账)
        time_state = lt_norm.apply(
            lambda x: True if (x is not None and x >= "14:55:00")
            else (False if x is not None else None)
        )
    else:
        time_state = pd.Series([None] * len(df), index=df.index)

    known = vol.notna() & oi.notna()
    liquid_known = (vol >= 10) & (oi >= 100)
    out = []
    for i in range(len(df)):
        if not bool(known.iloc[i]):
            out.append(float("nan"))          # 缺数据 → 流动性未知
        elif time_state.iloc[i] is False:
            out.append(False)                  # 时效过旧 → 不合格
        else:
            out.append(bool(liquid_known.iloc[i]))
    # 用 object 承载 True/False/NaN 三态，避免 bool 列把 NaN 转成 False
    df["is_liquid"] = pd.Series(out, index=df.index, dtype="object")
    df["liq_time_unknown"] = pd.Series(
        [t is None for t in time_state], index=df.index, dtype=bool)
    return df


def _mark_mechanical_hedge(df: pd.DataFrame) -> pd.DataFrame:
    """按 underlying × expire 判断是否机械对冲区。"""
    df = df.copy()
    df["mechanical_flag"] = False

    if "strike_price" not in df.columns or "spot_price" not in df.columns:
        return df

    for (u, e), g in df.groupby(["underlying_code", "expire_date"], dropna=False):
        if len(g) < 4:
            continue
        spot_series = pd.to_numeric(g["spot_price"], errors="coerce").dropna()
        if spot_series.empty:
            continue
        spot = float(spot_series.iloc[0])
        if spot <= 0:
            continue

        g2 = g.copy()
        g2["oi_num"] = pd.to_numeric(g2["oi"], errors="coerce").fillna(0)
        g2["strike_num"] = pd.to_numeric(g2["strike_price"], errors="coerce")
        g2 = g2.dropna(subset=["strike_num"])
        if g2.empty:
            continue

        strike_oi = g2.groupby("strike_num")["oi_num"].sum().sort_values(ascending=False)
        if strike_oi.empty or strike_oi.sum() <= 0:
            continue

        top_n = max(1, int(len(strike_oi) * STRUCTURE_THRESHOLDS["mechanical_oi_top_pct"]))
        top_strikes = strike_oi.head(top_n).index.tolist()

        step = 0.10 if spot > 2 else 0.05
        near_round = 0
        for k in top_strikes:
            dist = abs(k - round(k / step) * step) / spot
            if dist < STRUCTURE_THRESHOLDS["mechanical_round_tol"]:
                near_round += 1

        gex_abs = pd.to_numeric(g2.get("gex_raw"), errors="coerce").abs().fillna(0)
        gamma_share = 0.0
        if gex_abs.sum() > 0:
            gamma_share = float(
                gex_abs[g2["strike_num"].isin(top_strikes)].sum() / gex_abs.sum()
            )

        if (near_round >= max(1, int(len(top_strikes) * 0.5))
                and gamma_share >= STRUCTURE_THRESHOLDS["mechanical_gamma_conc"]):
            mask = (df["underlying_code"] == u) & (df["expire_date"] == e)
            df.loc[mask, "mechanical_flag"] = True

    return df


def _aggregate_contract_flags(indicators: pd.DataFrame) -> pd.DataFrame:
    """合约级 -> 标的级：liquid_ratio + mechanical_flag。"""
    if indicators is None or indicators.empty:
        return pd.DataFrame(columns=["code", "liquid_ratio", "mechanical_flag"])

    ind = _mark_contract_liquidity(indicators)
    ind = _mark_mechanical_hedge(ind)

    # v0.1.9: is_liquid 为三态（True/False/NaN），必须显式计数：
    # 分母只算"可判定"的合约，未知合约不进分母也不进分子，
    # 全部未知时 liquid_ratio=NaN（渲染「—」）而非 0（冒充"全都不流动"）。
    def _flag(v):
        if v is True:
            return 1
        if v is False:
            return 0
        return None

    ind["_liq"] = ind["is_liquid"].apply(_flag)
    liquid = ind.groupby("underlying_code").agg(
        n_known=("_liq", "count"),          # 非空计数=可判定合约数
        n_liquid=("_liq", "sum"),           # 其中判定为流动的
    ).reset_index()
    liquid["liquid_ratio"] = liquid["n_liquid"] / liquid["n_known"].replace(0, np.nan)

    mech = ind.groupby("underlying_code")["mechanical_flag"].any().reset_index()
    mech.columns = ["underlying_code", "mechanical_flag"]

    out = liquid.merge(mech, on="underlying_code", how="left")
    out = out.rename(columns={"underlying_code": "code"})
    return out[["code", "liquid_ratio", "mechanical_flag"]]


# ---------------------------------------------------------------------------
# 结构标签
# ---------------------------------------------------------------------------

def _label_structure(row, thresholds: Dict[str, float]) -> str:
    # F_share_divergence 优先判断（v0.1.2）
    # B 区行业 ETF 无自身期权，near_atm_iv 为 NaN，若放在后面会被 C_noise 拦截
    # 份额背离是主动信号，优先级高于 D_hedge（机械对冲是被动状态）
    share_signal = str(row.get("share_signal", "") or "")
    share_chg = _num(row.get("share_chg_5d"))
    share_high = thresholds.get("share_chg_high", 0.05)
    # v0.1.5: 白名单纳入横盘吸筹/横盘派发（04 v0.2.4 新增的两类）。
    # 原先只认逆势申购/获利赎回，与 5% 阈值形成"双门槛错开"：
    # 变化最大的银行+10.57%、半导体+9.32% 属顺势/横盘被白名单拦，
    # 进白名单的石油+4.27%、科创50-3.18% 又不足 5% → 22 标的 0 事件。
    # 顺势加仓/减仓不进 F（保持"背离事件"语义），但自 07 v0.1.4 起纳入评分。
    _F_WL = ("逆势申购", "获利赎回", "横盘吸筹", "横盘派发")
    if (share_signal in _F_WL
            and pd.notna(share_chg)
            and abs(share_chg) > share_high):
        return "F_share_divergence"

    liquid_ratio = _num(row.get("liquid_ratio"))
    near_iv = _num(row.get("near_atm_iv"))

    # v0.1.6: 拆分原 C_noise 承载的三种含义。
    # 实测 11-13 的 16 个 C_noise 全部是"无自身期权"，其中 6 个有
    # 显著份额变化(>=3%)却被白名单排除——读者无法区分"真没信号"、
    # "没数据"、"信号被主动排除"。现按成因分三个标签：
    #   H_out_of_scope：有显著份额信号但不在 F 验证范围（主动排除）
    #   G_no_option   ：无自身期权，near_iv 天然缺失（数据缺失）
    #   C_noise       ：流动性差或确实无信号（保留原义）
    _has_share_signal = (
        share_signal not in ("", "无份额数据", "无显著信号")
        and pd.notna(share_chg)
        and abs(share_chg) >= 0.03
    )
    if _has_share_signal and share_signal not in _F_WL:
        return "H_out_of_scope"

    if pd.isna(near_iv):
        # 有份额信号但幅度不足 5%：属未达阈值，仍归数据缺失但可追溯
        if _has_share_signal:
            return "H_out_of_scope"
        return "G_no_option"
    if pd.notna(liquid_ratio) and liquid_ratio < thresholds["liquid_ratio_min"]:
        return "C_noise"

    far_iv_pct = _num(row.get("far_atm_iv_chg_pct"))
    near_iv_pct = _num(row.get("near_atm_iv_chg_pct"))
    term_pct = _num(row.get("term_slope_iv_chg_pct"))
    far_iv_abs = _num(row.get("far_atm_iv_chg_1d"))
    near_iv_abs = _num(row.get("near_atm_iv_chg_1d"))
    near_skew_chg = _num(row.get("near_skew_chg_1d"))
    far_oi_chg = _num(row.get("far_oi_chg_1d"))
    mechanical = bool(row.get("mechanical_flag", False))

    far_high = (
        (pd.notna(far_iv_pct) and far_iv_pct > thresholds["iv_chg_high_pct"])
        or (pd.notna(far_iv_abs) and far_iv_abs > thresholds["abs_far_iv_high"])
    )
    near_low = (
        (pd.notna(near_iv_pct) and near_iv_pct < thresholds["iv_chg_low_pct"])
        or (pd.notna(near_iv_abs) and abs(near_iv_abs) < thresholds["abs_near_iv_low"])
    )
    near_high = (
        (pd.notna(near_iv_pct) and near_iv_pct > thresholds["iv_chg_high_pct"])
        or (pd.notna(near_iv_abs) and near_iv_abs > thresholds["abs_event_both"])
    )

    # A_forward：远月单独变化 + 持仓或 skew 同向
    oi_up = pd.notna(far_oi_chg) and far_oi_chg > 0
    skew_same = (
        pd.notna(near_skew_chg) and pd.notna(far_iv_abs)
        and np.sign(near_skew_chg) == np.sign(far_iv_abs)
    )
    if far_high and near_low and (oi_up or skew_same):
        return "A_forward"

    # B_event：近远月同向大幅变化
    both_large = (
        (pd.notna(far_iv_abs) and abs(far_iv_abs) > thresholds["abs_event_both"])
        and (pd.notna(near_iv_abs) and abs(near_iv_abs) > thresholds["abs_event_both"])
    )
    if both_large or (far_high and near_high):
        return "B_event"

    # D_hedge
    if mechanical:
        return "D_hedge"

    return "E_normal"


def _event_direction(row) -> str:
    label = row.get("structure_label", "")
    near_skew_chg = _num(row.get("near_skew_chg_1d"))
    far_skew_chg = _num(row.get("far_skew_chg_1d"))
    near_iv_chg = _num(row.get("near_atm_iv_chg_1d"))

    if label == "A_forward":
        if pd.notna(near_skew_chg):
            return "bearish" if near_skew_chg > 0 else "bullish"
        if pd.notna(far_skew_chg):
            return "bearish" if far_skew_chg > 0 else "bullish"
        if pd.notna(near_iv_chg):
            return "bearish" if near_iv_chg > 0 else "bullish"
    elif label == "B_event":
        if pd.notna(near_skew_chg):
            return "bearish" if near_skew_chg > 0 else "bullish"
        if pd.notna(near_iv_chg):
            return "bearish" if near_iv_chg > 0 else "bullish"
    elif label == "F_share_divergence":
        signal = str(row.get("share_signal", "") or "")
        if signal == "逆势申购":
            return "bullish"
        if signal == "获利赎回":
            return "bearish"
        # v0.1.5: 横盘类按份额方向定多空。价格持平不构成方向证据，
        # 但份额显著增/减本身是资金流向证据，故给方向而非 unknown。
        if signal == "横盘吸筹":
            return "bullish"
        if signal == "横盘派发":
            return "bearish"
    return "unknown"


def _load_mechanism_module():
    """加载机制状态模块（common/mechanism_state.py）。

    v0.1.7：机制层融入本脚本，不新建 08 脚本、不新建 data/model 目录。
    模块缺失时返回 None，mech_* 列填 NaN 并标 unavailable，
    不阻断结构标签主流程（机制层是增量信息，不是必需项）。
    """
    try:
        from common import mechanism_state as _ms
        return _ms
    except Exception:
        try:
            import importlib.util as _ilu
            p = Path(__file__).resolve().parent / "common" / "mechanism_state.py"
            if not p.exists():
                return None
            spec = _ilu.spec_from_file_location("_mech_state", p)
            if spec is None or spec.loader is None:
                return None
            mod = _ilu.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
        except Exception:
            return None


_MECH_MOD = _load_mechanism_module()


def _mech_config() -> Dict[str, Any]:
    """从 settings.json 的 mechanism 段读配置；缺失则用模块默认。

    05b 本身用写死的 STRUCTURE_THRESHOLDS，没有配置加载器，
    故此处直接读 JSON，不引入 common.config 依赖（避免改动导入契约）。
    读不到就返回空 dict，由模块用 DEFAULT_CONFIG，不阻断。
    """
    try:
        p = Path(__file__).resolve().parent.parent / "config" / "settings.json"
        if not p.exists():
            return {}
        cfg = json.loads(p.read_text(encoding="utf-8"))
        return cfg.get("mechanism", {}) or {}
    except Exception:
        return {}


_MARGIN_MOD = None
_MARGIN_PANEL = None
_MARGIN_TRIED = False


def _load_margin_module():
    """加载两融读取模块。缺失时返回 None，不阻断（两融是增量信息）。"""
    try:
        from common import margin_data as _md
        return _md
    except Exception:
        try:
            import importlib.util as _ilu
            p = Path(__file__).resolve().parent / "common" / "margin_data.py"
            if not p.exists():
                return None
            spec = _ilu.spec_from_file_location("_margin_data", p)
            if spec is None or spec.loader is None:
                return None
            mod = _ilu.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
        except Exception:
            return None


def _margin_panel():
    """惰性加载两融面板（整个运行期只读一次）。

    数据目录在项目外（D:\\办公文件\\融资融券数据），由 fetch_margin.py
    每日下载。目录不存在/无文件时返回空面板，mech 去杠杆项自动 NaN。
    """
    global _MARGIN_MOD, _MARGIN_PANEL, _MARGIN_TRIED
    if _MARGIN_TRIED:
        return _MARGIN_PANEL
    _MARGIN_TRIED = True
    _MARGIN_MOD = _load_margin_module()
    if _MARGIN_MOD is None:
        return None
    try:
        raw = _MARGIN_MOD.load_margin_panel()
        _MARGIN_PANEL = _MARGIN_MOD.compute_margin_metrics(raw)
    except Exception:
        _MARGIN_PANEL = None
    return _MARGIN_PANEL


def _margin_fields_of(code: str, date: str, r) -> Dict[str, Any]:
    """取该标的当日两融字段，并算杠杆水位比。

    水位比分母 = share(亿份)×1e8×close。份额单位经区间反推确认。
    缺任一输入则 NaN，不猜、不填 0。
    """
    blank = {"margin_deleverage_5d": np.nan,
             "margin_repay_buy_ratio": np.nan,
             "margin_level_ratio": np.nan,
             "margin_data_status": "no_file"}
    panel = _margin_panel()
    if panel is None or _MARGIN_MOD is None:
        return blank
    try:
        st = _MARGIN_MOD.margin_state_of(str(code), str(date), panel)
    except Exception:
        return blank
    out = {
        "margin_deleverage_5d": st.get("margin_deleverage_5d", np.nan),
        "margin_repay_buy_ratio": st.get("margin_repay_buy_ratio", np.nan),
        "margin_data_status": st.get("margin_data_status", "no_file"),
    }
    bal = st.get("margin_balance", np.nan)
    share = r.get("share")
    close = r.get("close")
    ratio = np.nan
    try:
        if (pd.notna(bal) and share is not None and close is not None
                and pd.notna(share) and pd.notna(close)
                and float(share) > 0 and float(close) > 0):
            cap = float(share) * 1e8 * float(close)
            if cap > 0:
                ratio = float(bal) / cap
    except Exception:
        ratio = np.nan
    out["margin_level_ratio"] = ratio
    return out


def _mech_state_of(r) -> Dict[str, Any]:
    """算单标的机制状态。模块不可用时全部 NaN 并标 unavailable。"""
    cols = (getattr(_MECH_MOD, "MECH_COLUMNS", None) or [
        "mech_gamma_regime", "mech_wall_score", "mech_redemption_pressure",
        "mech_liquidity_stress", "mech_leverage_pressure", "mech_homogeneity",
        "mech_amplifier_score", "mech_buffer_score", "mech_regime_label",
        "mech_state_missing", "mech_state_status",
    ])
    if _MECH_MOD is None:
        out = {c: np.nan for c in cols}
        out["mech_regime_label"] = ""
        out["mech_state_missing"] = ""
        out["mech_state_status"] = "module_unavailable"
        return out
    try:
        # v0.1.8: 入参可能是 Series（旧调用）或 dict（并入两融字段后）
        d = r if isinstance(r, dict) else r.to_dict()
        return _MECH_MOD.compute_mechanism_state(d, _mech_config())
    except Exception as e:
        out = {c: np.nan for c in cols}
        out["mech_regime_label"] = ""
        out["mech_state_missing"] = ""
        out["mech_state_status"] = f"error:{type(e).__name__}"
        return out


def compute_structure_labels(
    features_ext: pd.DataFrame,
    date: str,
    indicators: Optional[pd.DataFrame],
    thresholds: Dict[str, float],
) -> pd.DataFrame:
    """对当日每个标的生成结构标签。"""
    today = features_ext[features_ext["date"] == date].copy()
    if today.empty:
        return pd.DataFrame()

    # 合约级 flags
    flags = _aggregate_contract_flags(indicators)
    if not flags.empty:
        today = today.merge(flags, on="code", how="left")
    else:
        today["liquid_ratio"] = np.nan
        today["mechanical_flag"] = False

    rows = []
    for _, r in today.iterrows():
        label = _label_structure(r, thresholds)
        row = {
            "date": date,
            "code": r["code"],
            "structure_label": label,
            "liquid_ratio": r.get("liquid_ratio"),
            "mechanical_flag": bool(r.get("mechanical_flag", False)),
            "near_atm_iv": r.get("near_atm_iv"),
            "far_atm_iv": r.get("far_atm_iv"),
            "near_atm_iv_chg_1d": r.get("near_atm_iv_chg_1d"),
            "far_atm_iv_chg_1d": r.get("far_atm_iv_chg_1d"),
            "near_atm_iv_chg_pct": r.get("near_atm_iv_chg_pct"),
            "far_atm_iv_chg_pct": r.get("far_atm_iv_chg_pct"),
            "term_slope_iv_chg_1d": r.get("term_slope_iv_chg_1d"),
            "term_slope_iv_chg_pct": r.get("term_slope_iv_chg_pct"),
            "near_skew_chg_1d": r.get("near_skew_chg_1d"),
            "far_skew_chg_1d": r.get("far_skew_chg_1d"),
            "far_oi_chg_1d": r.get("far_oi_chg_1d"),
            "near_oi_share": r.get("near_oi_share"),
            "far_oi_share": r.get("far_oi_share"),
            "cold_start": bool(r.get("cold_start", True)),
            "share_chg_5d": r.get("share_chg_5d"),
            "share_signal": r.get("share_signal"),
        }
        # v0.1.8: 两融数据并入（去杠杆速度/偿还买入比/杠杆水位）。
        # 先把两融字段塞进 r 的副本，机制层才能读到去杠杆通道。
        mf = _margin_fields_of(r["code"], date, r)
        row.update({
            "margin_deleverage_5d": mf["margin_deleverage_5d"],
            "margin_repay_buy_ratio": mf["margin_repay_buy_ratio"],
            "margin_level_ratio": mf["margin_level_ratio"],
            "margin_data_status": mf["margin_data_status"],
        })
        r_mech = r.to_dict()
        r_mech.update(mf)
        # v0.1.9: 透传两融5日变化的历史分位（由 04 v0.2.6 产出，需60+交易日）。
        # 供 mechanism_state 的可选分位口径使用；默认开关关闭时不产生影响。
        # 缺列时给 NaN，机制层自动回退绝对阈值口径。
        r_mech["margin_deleverage_5d_pct"] = r.get("margin_deleverage_5d_pct", np.nan)
        # v0.1.7: 机制状态层（规则版）并入本表，不新建独立管线。
        # 只新增 mech_* 列，不改上面任何既有列与 structure_label 判定。
        row.update(_mech_state_of(r_mech))
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# 事件定义
# ---------------------------------------------------------------------------

def define_events(structure: pd.DataFrame,
                  thresholds: Dict[str, float]) -> pd.DataFrame:
    if structure.empty:
        return pd.DataFrame()

    share_high = thresholds.get("share_chg_high", 0.05)
    events = []
    for _, r in structure.iterrows():
        label = r.get("structure_label")
        if label not in ("A_forward", "B_event", "F_share_divergence"):
            continue

        # F_share_divergence 是份额事件，不走 IV 阈值检查
        if label == "F_share_divergence":
            share_chg = _num(r.get("share_chg_5d"))
            if pd.isna(share_chg) or abs(share_chg) <= share_high:
                continue
            direction = _event_direction(r)
            events.append({
                "date": r["date"],
                "code": r["code"],
                "structure_label": label,
                "event_direction": direction,
                "far_atm_iv_chg_1d": r.get("far_atm_iv_chg_1d"),
                "near_atm_iv_chg_1d": r.get("near_atm_iv_chg_1d"),
                "term_slope_iv_chg_1d": r.get("term_slope_iv_chg_1d"),
                "near_skew_chg_1d": r.get("near_skew_chg_1d"),
                "far_skew_chg_1d": r.get("far_skew_chg_1d"),
                "liquid_ratio": r.get("liquid_ratio"),
                "mechanical_flag": r.get("mechanical_flag"),
                "cold_start": r.get("cold_start"),
                "share_chg_5d": share_chg,
                "share_signal": r.get("share_signal"),
            })
            continue

        # A_forward / B_event 走原有 IV 阈值检查
        core_high = False
        for col in ("far_atm_iv_chg_pct", "near_skew_chg_pct", "far_skew_chg_pct"):
            v = _num(r.get(col))
            if pd.notna(v) and v > thresholds["iv_chg_high_pct"]:
                core_high = True
                break
        if not core_high:
            for col in ("far_atm_iv_chg_1d", "near_skew_chg_1d", "far_skew_chg_1d"):
                v = _num(r.get(col))
                if pd.notna(v) and abs(v) > thresholds["abs_event_both"]:
                    core_high = True
                    break
        if not core_high:
            continue

        direction = _event_direction(r)
        events.append({
            "date": r["date"],
            "code": r["code"],
            "structure_label": label,
            "event_direction": direction,
            "far_atm_iv_chg_1d": r.get("far_atm_iv_chg_1d"),
            "near_atm_iv_chg_1d": r.get("near_atm_iv_chg_1d"),
            "term_slope_iv_chg_1d": r.get("term_slope_iv_chg_1d"),
            "near_skew_chg_1d": r.get("near_skew_chg_1d"),
            "far_skew_chg_1d": r.get("far_skew_chg_1d"),
            "liquid_ratio": r.get("liquid_ratio"),
            "mechanical_flag": r.get("mechanical_flag"),
            "cold_start": r.get("cold_start"),
        })
    return pd.DataFrame(events)


# ---------------------------------------------------------------------------
# 未来收益 / 提前量 / 分层统计 / 条件胜率 / 基线对比
# ---------------------------------------------------------------------------

def build_forward_returns(features: pd.DataFrame) -> pd.DataFrame:
    df = features.sort_values(["code", "date"]).copy()
    for h in HORIZONS:
        df[f"fwd_ret_{h}d"] = np.nan

    for code, g in df.groupby("code"):
        idx = g.index
        c = pd.to_numeric(g["close"], errors="coerce").values.astype(float)
        n = len(c)
        for h in HORIZONS:
            for i in range(n - h):
                if np.isnan(c[i]) or c[i] <= 0:
                    continue
                window = c[i + 1:i + h + 1]
                if np.any(np.isnan(window)):
                    continue
                df.at[idx[i], f"fwd_ret_{h}d"] = window[-1] / c[i] - 1
    return df


def attach_forward_returns(events: pd.DataFrame,
                           features_fwd: pd.DataFrame) -> pd.DataFrame:
    if events.empty:
        return events
    cols = ["code", "date"] + [f"fwd_ret_{h}d" for h in HORIZONS]
    merged = events.merge(
        features_fwd[cols], on=["code", "date"], how="left"
    )
    return merged


def compute_lead_time(events_ret: pd.DataFrame) -> pd.DataFrame:
    if events_ret.empty:
        return events_ret
    out = events_ret.copy()
    out["first_correct_h"] = None
    out["path_reverse"] = False

    for i, r in out.iterrows():
        direction = r.get("event_direction", "unknown")
        if direction == "unknown":
            continue
        for h in HORIZONS:
            ret = _num(r.get(f"fwd_ret_{h}d"))
            if pd.isna(ret):
                continue
            if direction == "bullish" and ret > 0 and out.at[i, "first_correct_h"] is None:
                out.at[i, "first_correct_h"] = h
            elif direction == "bearish" and ret < 0 and out.at[i, "first_correct_h"] is None:
                out.at[i, "first_correct_h"] = h
        # 路径反向：5日累计收益反向超过 2%
        ret5 = _num(r.get("fwd_ret_5d"))
        if pd.notna(ret5):
            if direction == "bullish" and ret5 < -0.02:
                out.at[i, "path_reverse"] = True
            elif direction == "bearish" and ret5 > 0.02:
                out.at[i, "path_reverse"] = True
    return out


def stratified_event_study(events_lag: pd.DataFrame) -> pd.DataFrame:
    if events_lag.empty:
        return pd.DataFrame()
    rows = []
    for label in sorted(events_lag["structure_label"].dropna().unique()):
        sub = events_lag[events_lag["structure_label"] == label]
        n = len(sub)
        row = {"structure_label": label, "n_events": n}
        for h in HORIZONS:
            hits, valid = 0, 0
            for _, r in sub.iterrows():
                ret = _num(r.get(f"fwd_ret_{h}d"))
                direction = r.get("event_direction", "unknown")
                if pd.isna(ret) or direction == "unknown":
                    continue
                valid += 1
                if direction == "bullish" and ret > 0:
                    hits += 1
                elif direction == "bearish" and ret < 0:
                    hits += 1
            row[f"hit_rate_{h}d"] = round(hits / valid, 4) if valid >= 3 else None
            row[f"n_valid_{h}d"] = valid
        fc = pd.to_numeric(sub["first_correct_h"], errors="coerce").dropna()
        row["lead_time_median"] = float(fc.median()) if len(fc) >= 3 else None
        row["lead_time_mean"] = float(fc.mean()) if len(fc) >= 3 else None
        row["path_reverse_rate"] = (
            float(sub["path_reverse"].mean()) if n > 0 else None
        )
        row["confidence"] = (
            "insufficient" if n < MIN_EVENTS_PER_LABEL else "ok"
        )
        rows.append(row)
    return pd.DataFrame(rows)


def conditional_hit_rate(events_lag: pd.DataFrame,
                         features: pd.DataFrame,
                         horizon: int = 5) -> pd.DataFrame:
    """A_forward 东风 × 现货信号一致时的胜率（方向仅认偏强/偏弱，其余含"数据不足"一律排除）。"""
    if events_lag.empty or "direction_tag" not in features.columns:
        return pd.DataFrame()

    a_ev = events_lag[events_lag["structure_label"] == "A_forward"]
    if a_ev.empty:
        return pd.DataFrame()

    # 构建 (code, date) -> direction_tag 映射
    tag_map = features.set_index(["code", "date"])["direction_tag"].to_dict()

    rows = []
    for direction in ("bullish", "bearish"):
        sub = a_ev[a_ev["event_direction"] == direction]
        hits, total = 0, 0
        for _, r in sub.iterrows():
            tag = str(tag_map.get((r["code"], r["date"]), "") or "")
            # v0.1.12（真实性原则 2026-11-29）：改为**白名单三值判定**。
            # v0.1.10 只是 `startswith("数据不足")` 单值排除，属"打补丁"写法：
            # 03 将来若新增第四种非方向标签（如"震荡"），仍会落入 else 分支
            # 被当成 neutral 静默丢弃，同类 bug 复发。现改为：只有明确落在
            # 偏强/偏弱两类才计入；空值与任何未知标签（含"数据不足"）一律排除，
            # 于是未来新标签默认安全（不会污染命中率），变化可被本函数直接忽略。
            signal_dir = (
                "bullish" if tag.startswith("偏强") else
                "bearish" if tag.startswith("偏弱") else
                None
            )
            if signal_dir is None:
                continue
            if signal_dir != direction:
                continue
            ret = _num(r.get(f"fwd_ret_{horizon}d"))
            if pd.isna(ret):
                continue
            total += 1
            if direction == "bullish" and ret > 0:
                hits += 1
            elif direction == "bearish" and ret < 0:
                hits += 1
        rows.append({
            "event_direction": direction,
            "signal_matches_wind": True,
            "n": total,
            "hit_rate": round(hits / total, 4) if total >= 3 else None,
            "horizon": horizon,
        })
    return pd.DataFrame(rows)


def baseline_compare(events_lag: pd.DataFrame,
                     features: pd.DataFrame,
                     horizon: int = 5) -> pd.DataFrame:
    """结构标签事件 vs 朴素趋势（过去5日方向）。"""
    if events_lag.empty:
        return pd.DataFrame()

    df = features.sort_values(["code", "date"]).copy()
    ret5_map = df.set_index(["code", "date"])["ret5"].to_dict()

    rows = []
    for label in sorted(events_lag["structure_label"].dropna().unique()):
        sub = events_lag[events_lag["structure_label"] == label]
        n = len(sub)
        trend_agree, trend_total = 0, 0
        for _, r in sub.iterrows():
            r5 = _num(ret5_map.get((r["code"], r["date"])))
            direction = r.get("event_direction", "unknown")
            if pd.isna(r5) or direction == "unknown":
                continue
            trend_dir = "bullish" if r5 > 0 else "bearish"
            trend_total += 1
            if trend_dir == direction:
                trend_agree += 1
        rows.append({
            "structure_label": label,
            "n_events": n,
            "trend_agreement_rate": (
                round(trend_agree / trend_total, 4) if trend_total > 0 else None
            ),
            "horizon": horizon,
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def _append_events(events_today: pd.DataFrame,
                   history_file: Path) -> pd.DataFrame:
    if events_today.empty:
        return pd.DataFrame()
    history_file.parent.mkdir(parents=True, exist_ok=True)
    if history_file.exists():
        hist = pd.read_parquet(history_file)
        key_cols = [c for c in ("date", "code", "structure_label") if c in hist.columns]
        if key_cols and key_cols == ["date", "code", "structure_label"]:
            hist = hist.merge(
                events_today[key_cols].assign(_drop=1),
                on=key_cols, how="left"
            )
            hist = hist[hist["_drop"].isna()].drop(columns=["_drop"])
        combined = pd.concat([hist, events_today], ignore_index=True, sort=False)
    else:
        combined = events_today.copy()
    combined = combined.sort_values(["date", "code"]).reset_index(drop=True)
    # v0.1.3: 原子写 + 写前备份（该表被 06 的结构标签节依赖）
    from atomic_write import atomic_write_parquet
    if history_file.exists():
        try:
            shutil.copy2(history_file, history_file.with_suffix(history_file.suffix + ".bak"))
        except Exception as e:
            print(f"[警告] 结构事件历史备份失败（继续写入）: {e}")
    atomic_write_parquet(combined, history_file, index=False)
    return combined


def run(indicators_dir: str, features_dir: str, validation_dir: str,
        data_date: str) -> StructureManifest:
    m = StructureManifest()
    m.run_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    m.python = platform.python_version()
    m.data_date = data_date
    m.thresholds_snapshot = dict(STRUCTURE_THRESHOLDS)

    feat_file = Path(features_dir) / "features_history.parquet"
    if not feat_file.exists():
        m.add_error(f"未找到 {feat_file}，先跑 03/04")
        return m
    m.features_file = str(feat_file)

    ind_candidates = [
        Path(indicators_dir) / f"indicators_{data_date}.parquet",
        Path(indicators_dir) / f"indicators_{data_date[:4]}-{data_date[4:6]}-{data_date[6:]}.parquet",
    ]
    ind_file = next((p for p in ind_candidates if p.exists()), None)
    indicators = None
    if ind_file is not None:
        try:
            indicators = pd.read_parquet(ind_file)
            m.indicators_file = str(ind_file)
        except Exception as e:
            m.add_warning(f"indicators 读取失败，降级为粗粒度标签: {e}")
    else:
        tried = " 或 ".join(p.name for p in ind_candidates)
        m.add_warning(
            f"未找到 {tried}，降级为粗粒度标签"
            f"（无 liquid_ratio / mechanical_flag）"
        )

    features = pd.read_parquet(feat_file)
    if features.empty:
        m.add_error("features_history 为空")
        return m

    # 当日是否有数据
    today_rows = features[features["date"] == data_date]
    if today_rows.empty:
        m.add_error(f"features_history 里没有 date={data_date} 的行")
        return m
    m.n_underlying = int(today_rows["code"].nunique())

    # 冷启动判定：当日所有标的 cold_start 为真
    if "cold_start" in today_rows.columns:
        m.cold_start_fallback = bool(today_rows["cold_start"].all())

    # 1. 变化 + 分位
    features_ext = _enrich_with_changes(features)

    # 2. 结构标签
    structure = compute_structure_labels(
        features_ext, data_date, indicators, STRUCTURE_THRESHOLDS
    )
    if structure.empty:
        m.add_error("结构标签为空")
        return m

    # 3. 事件
    events_today = define_events(structure, STRUCTURE_THRESHOLDS)
    m.n_events_today = len(events_today)
    m.label_distribution = (
        structure["structure_label"].value_counts().to_dict()
    )

    # 4. 事件历史
    validation_path = Path(validation_dir)
    validation_path.mkdir(parents=True, exist_ok=True)
    events_hist_file = validation_path / "structure_events_history.parquet"
    events_hist = _append_events(events_today, events_hist_file)
    m.n_events_total = len(events_hist)
    m.events_file = str(events_hist_file)

    # 5. 未来收益 + 合并
    features_fwd = build_forward_returns(features_ext)
    events_with_ret = attach_forward_returns(events_hist, features_fwd)

    # 6. 提前量
    events_lag = compute_lead_time(events_with_ret)

    # 7. 分层事件研究
    strat = stratified_event_study(events_lag)

    # 8. 条件胜率
    cond = conditional_hit_rate(events_lag, features, horizon=5)

    # 9. 基线对比
    base = baseline_compare(events_lag, features, horizon=5)

    # 10. 输出
    struct_file = validation_path / f"structure_{data_date}.parquet"
    from atomic_write import atomic_write_parquet
    atomic_write_parquet(structure, struct_file, index=False)
    m.structure_file = str(struct_file)

    report_file = validation_path / f"structure_report_{data_date}.xlsx"
    with pd.ExcelWriter(report_file, engine="openpyxl") as writer:
        structure.to_excel(writer, sheet_name="today_structure", index=False)
        if not events_today.empty:
            events_today.to_excel(writer, sheet_name="today_events", index=False)
        if not events_lag.empty:
            events_lag.to_excel(writer, sheet_name="events_with_returns", index=False)
        if not strat.empty:
            strat.to_excel(writer, sheet_name="stratified_study", index=False)
        if not cond.empty:
            cond.to_excel(writer, sheet_name="conditional_hit", index=False)
        if not base.empty:
            base.to_excel(writer, sheet_name="baseline_compare", index=False)
        pd.DataFrame([asdict(m)]).to_excel(
            writer, sheet_name="manifest", index=False
        )
    m.report_file = str(report_file)

    # 11. Markdown 摘要
    md_lines = [
        f"# 结构验证摘要 {data_date}\n",
        f"- 生成：{datetime.now():%Y-%m-%d %H:%M:%S}",
        f"- 标的：{m.n_underlying} | 当日事件：{m.n_events_today} | 累积事件：{m.n_events_total}",
        f"- 冷启动兜底：{m.cold_start_fallback}",
        f"- 合约级 indicators：{'有' if m.indicators_file else '无（粗粒度）'}",
        "",
        "> 08 完全独立，不改 00-07。只作观察，不构成交易信号。",
        "> 结构标签阈值写死；看到 60 天结果前不得修改。",
        "",
        "> **标签语义**：C_noise=真无信号或流动性差；G_no_option=无自身期权(数据缺失，非无信号)；"
        "H_out_of_scope=有显著份额信号但不在事件验证范围(主动排除，非无信号)。",
        "> **⚠ 样本口径**：本表 F_share_divergence 与分层事件研究只收四类背离信号"
        "(逆势申购/获利赎回/横盘吸筹/横盘派发)；07 评分卡 share_divergence 收全部六类"
        "(另含顺势加仓/减仓)。两份报告 n 不同是口径差异，命中率不可直接对比。\n",
        "---\n",
        "## 当日结构分布\n",
    ]
    if m.label_distribution:
        dist_df = pd.DataFrame(
            [{"label": k, "n": v} for k, v in m.label_distribution.items()]
        ).sort_values("n", ascending=False)
        md_lines.append(dist_df.to_markdown(index=False))
        md_lines.append("")

    if not strat.empty:
        md_lines.append("## 分层事件研究（累积）\n")
        md_lines.append(strat.to_markdown(index=False))
        md_lines.append("")
        if (strat["confidence"] == "insufficient").all():
            md_lines.append(
                f"> 每类事件数 < {MIN_EVENTS_PER_LABEL}，暂不下结论，只记录。\n"
            )

    if not cond.empty:
        md_lines.append("## 条件胜率（A_forward × 现货信号一致）\n")
        md_lines.append(cond.to_markdown(index=False))
        md_lines.append("")

    if not base.empty:
        md_lines.append("## 基线对比（vs 朴素趋势）\n")
        md_lines.append(base.to_markdown(index=False))
        md_lines.append("")

    md_lines.extend([
        "---\n",
        "## 怎么用这张报告\n",
        "- 当日结构分布：看今天有没有 A_forward/B_event 事件。",
        "- 分层事件研究：A_forward 的命中率是否高于 B_event 和随机。",
        "- 提前量中位数：东风平均提前几天兑现；> 你判断窗口则无效。",
        "- 路径反向率：东风方向对但中途反向的比例；过高则不能重仓。",
        "- 条件胜率：东风与现货信号一致时，胜率是否高于单独用现货信号。",
        "- 基线对比：结构标签方向是否与朴素趋势一致；一致则增量价值有限。",
        "- 样本 < 5 的事件类别只记录，不下结论。",
    ])

    summary_file = validation_path / f"structure_summary_{data_date}.md"
    with open(summary_file, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines))
    m.summary_file = str(summary_file)

    # 12. manifest
    manifest_file = validation_path / f"structure_manifest_{data_date}.json"
    with open(manifest_file, "w", encoding="utf-8") as f:
        json.dump(asdict(m), f, ensure_ascii=False, indent=2, default=str)

    return m


def main():
    parser = argparse.ArgumentParser(
        description="结构标签 + 事件研究 + 提前量 + 条件胜率（完全独立，不改 00-07）"
    )
    parser.add_argument("--date", required=True)
    parser.add_argument("--indicators-dir", default="data/indicators")
    parser.add_argument("--features-dir", default="data/features")
    parser.add_argument("--validation-dir", default="data/validation")
    args = parser.parse_args()

    m = run(args.indicators_dir, args.features_dir, args.validation_dir, args.date)

    if m.errors:
        print("[错误]")
        for e in m.errors:
            print(f"  - {e}")
        sys.exit(1)

    print(f"[OK] 结构标签 -> {m.structure_file}")
    print(f"[OK] 事件历史 -> {m.events_file}（累积 {m.n_events_total} 条）")
    print(f"[OK] 报告 -> {m.report_file}")
    print(f"[OK] 摘要 -> {m.summary_file}")
    for w in m.warnings:
        print(f"[警告] {w}")
    for i in m.infos:
        print(f"[信息] {i}")
    sys.exit(0)


if __name__ == "__main__":
    main()
