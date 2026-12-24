"""02_compute_indicators.py (v0.3.2)

输入：data/validated/validated_{date}.parquet
输出：data/indicators/indicators_{date}.parquet
      surface_{date}.parquet / walls / iv_skew / iv_term_structure
      indicators_manifest_{date}.json

v0.3.2 变更（相对 v0.3.1）：
- _locate_input 指定 --date 但文件不存在时返回 None，不再 fallback 到最新文件；
- run_compute 报错信息区分"指定日期缺失"与"目录为空"，避免静默跑错日期。
"""

from __future__ import annotations

import argparse
import json
import logging
import platform
import sys
from dataclasses import dataclass, field, asdict
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

SCRIPT_VERSION = "0.3.9"
TRADING_DAYS_PER_YEAR = 252
CALENDAR_DAYS_PER_YEAR = 365
MIN_HV_WINDOW = 20
MIN_CONTRACTS_FOR_SKEW = 5
IV_MIN, IV_MAX = 0.0, 3.0
GEX_HALFLIFE_DAYS = 10.0
# Black-Scholes 漂移项参数（年化，小数）。
# 默认 0.0 = 保持 v0.3.2 及以前的「零利率近似」，数值向后兼容；
# 需要真实口径时在 config/settings.json 的 pricing 段设置。
RISK_FREE_RATE = 0.0
DIVIDEND_YIELD = 0.0
OPTION_TYPE_MAP = {
    "C": "CALL", "CALL": "CALL", "P": "PUT", "PUT": "PUT",
    "认购": "CALL", "认沽": "PUT",
}


def _load_pricing_params(strict: bool = False) -> None:
    """从配置读取利率/分红率/年化基准。

    strict=False 用于模块顶层（update_map.py 会 exec 顶层，
    配置缺失不应导致架构文档生成失败）；
    strict=True 在 run_compute() 入口调用，坏配置直接抛错阻断。
    """
    global RISK_FREE_RATE, DIVIDEND_YIELD
    global TRADING_DAYS_PER_YEAR, CALENDAR_DAYS_PER_YEAR, GEX_HALFLIFE_DAYS
    # 显式把本脚本所在目录加入搜索路径：
    # common 包与脚本同级，不应依赖调用方的 cwd。
    _here = str(Path(__file__).resolve().parent)
    if _here not in sys.path:
        sys.path.insert(0, _here)
    if strict:
        from common.config import load_settings_strict
        s = load_settings_strict()
    else:
        try:
            from common.config import load_settings
            s = load_settings()
        except Exception as e:
            print(f"[警告] 02 读取定价参数失败，沿用模块默认值: {e}")
            return
    pricing = s.get("pricing", {}) or {}
    RISK_FREE_RATE = float(pricing.get("risk_free_rate", RISK_FREE_RATE))
    DIVIDEND_YIELD = float(pricing.get("dividend_yield", DIVIDEND_YIELD))
    ann = s.get("annualization", {}) or {}
    TRADING_DAYS_PER_YEAR = int(ann.get("trading_days", TRADING_DAYS_PER_YEAR))
    CALENDAR_DAYS_PER_YEAR = int(ann.get("calendar_days", CALENDAR_DAYS_PER_YEAR))
    th = s.get("thresholds", {}) or {}
    GEX_HALFLIFE_DAYS = float(th.get("gex_halflife_days", GEX_HALFLIFE_DAYS))


_load_pricing_params()

# ============ MODULE_INFO（update_map.py 读取，勿删）============
MODULE_INFO = {
    "name": "02_compute_indicators.py",
    "version": SCRIPT_VERSION,
    "inputs": ["data/validated/validated_{date}.parquet"],
    "outputs": [
        "data/indicators/indicators_{date}.parquet",
        "data/indicators/surface_{date}.parquet",
        "data/indicators/walls_{date}.parquet",
        "data/indicators/iv_skew_{date}.parquet",
        "data/indicators/iv_term_structure_{date}.parquet",
    ],
    "key_functions": [
        "_compute_gex", "_compute_surface_matrix", "_compute_iv_skew",
        "_compute_iv_term_structure", "_aggregate_walls",
        "_classify_expiry_bucket", "_classify_moneyness_bucket",
    ],
    "known_pitfalls": [
        "DTE用日历日/365，不是交易日/252",
        "GEX加半衰期10天加权，保留gex_raw和gex两列",
        "_compute_surface_matrix开头必须强制7列转数值(iv/oi/volume/gex/gex_raw/days_to_expiry/delta_raw)，否则str dtype报mean错误",
        "_compute_iv_term_structure必须处理空moneyness，idxmin对空序列崩溃",
        "pandas 3.0的groupby().agg()对str dtype更严格，聚合前列转数值",
        "v0.3.2: _locate_input 指定 --date 但文件不存在时返回 None，禁止 fallback 到最新文件",
        "v0.3.3: 补全 BS d1 的 (r-q)T 漂移项与 gamma 的 e^{-qT} 因子；"
        "旧版等价于强制 r=q=0，对远月/深实值合约有系统性偏差。"
        "默认 r=q=0 数值向后兼容，真实口径在 settings.json 的 pricing 段设置",
        "v0.3.3: 年化口径澄清——HV 用交易日√252、BS 的 T 用日历日/365，"
        "两者各自正确且产出均为年化波动率，03 的 iv_hv_ratio 相除同量纲，非缺陷",
        "v0.3.3: 定价参数经 _load_pricing_params() 从配置读取；"
        "该函数刻意吞异常，因 update_map.py 会 exec 本模块顶层",
        "v0.3.6: 分桶优先级口径（AI/新人常问）——_classify_expiry_bucket 按每个标的"
        "实际存在的到期月排序：1个月→该月记 near；2个月→[0]=near,[1]=far；"
        "≥3个月→[0]=near,[-1]=far,中间记 mid（mid 不参与近月/远月的任何展示）。"
        "**不做跨桶回退兜底**：某桶缺失即为空，不用其它桶补位，也不改标 near；"
        "故近月缺失时 near_* 为 NaN，报告渲染「—」，这是刻意设计（缺失不冒充）。"
        "_aggregate_walls 只按 (underlying, expire, strike) 汇总 gex 并按 |gex| 排名，"
        "不产出 last_* 系列字段，也不为墙做兜底锚——墙缺失即无墙。",
        "v0.3.6: OI/IV 缺失不再 fillna(0)、无效合约 gamma 不再置 0（均保留 NaN），"
        "聚合全缺失时 gex 为 NaN 而非 0——避免 GEX 伪零被当成「无 Gamma 敞口」",
        "v0.3.8(E3): HV 主路径改接采集簿 hv_raw（单位%，÷100 转年化小数）；"
        "hv_raw 全 0 视为采集端未算完，HV 置缺失并告警；"
        "--hist-close CSV 只补 hv_raw 缺失的标的，不覆盖采集簿值",
        "v0.3.8(E16): contract_multiplier 缺失或非正直接报错阻断——"
        "真实乘数=10000，fillna(1) 会让 GEX 低估约万倍，禁止用 1 顶替",
    ],
}
# ================================================================

@dataclass
class IndicatorManifest:
    script: str = "02_compute_indicators.py"
    version: str = SCRIPT_VERSION
    python: str = ""
    run_time: str = ""
    data_date: str = ""
    input_file: str = ""
    output_file: str = ""
    surface_file: str = ""
    validated_manifest: Optional[Dict[str, Any]] = None
    input_rows: int = 0
    output_rows: int = 0
    underlying_codes: List[str] = field(default_factory=list)
    columns: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    gex_halflife_days: float = GEX_HALFLIFE_DAYS

    def add_error(self, msg: str): self.errors.append(msg)
    def add_warning(self, msg: str): self.warnings.append(msg)


def _safe_float(series):
    return pd.to_numeric(series, errors="coerce")


def _parse_date_maybe(text) -> Optional[date]:
    if text is None:
        return None
    try:
        if isinstance(text, date) and not isinstance(text, datetime):
            return text
        if isinstance(text, datetime):
            return text.date()
        if isinstance(text, pd.Timestamp):
            return text.date()
    except Exception:
        pass
    s = str(text).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _normalize_iv(series):
    iv = _safe_float(series)
    med = iv.median()
    if pd.notna(med) and med > 1.0:
        iv = iv / 100.0
    return iv.clip(lower=IV_MIN, upper=IV_MAX)


def _compute_hv(close_series, window=MIN_HV_WINDOW):
    # 历史波动：按交易日年化（√252），业界惯例。
    # 与下方 DTE 的日历日/365 是两套各自正确的惯例：
    #   - HV 的输入是「每个交易日一个收益」，故用交易日数年化；
    #   - DTE 是期权存续的自然日长度，BS 的 T 必须用日历日/365。
    # 两者产出的都是「年化波动率」，因此 03 的 iv_hv_ratio 相除是同量纲的。
    log_ret = np.log(close_series / close_series.shift(1))
    vol = log_ret.rolling(window=window, min_periods=max(1, window - 2)).std()
    return vol * np.sqrt(TRADING_DAYS_PER_YEAR)


def _compute_dte(expire_date, valuation_date):
    # BS 的 T 用日历日/365（含周末与节假日），这是期权定价标准口径。
    delta = (expire_date - valuation_date).days
    return max(delta / CALENDAR_DAYS_PER_YEAR, 1e-6)


def _build_basic_fields(df, valuation_date):
    df = df.copy()
    for c in ["strike_price", "spot_price", "oi", "volume", "contract_multiplier"]:
        if c in df.columns:
            df[c] = _safe_float(df[c])
    df["iv"] = _normalize_iv(df["iv"])

    df["_expire_date"] = df["expire_date"].apply(_parse_date_maybe)
    bad = df["_expire_date"].isna()
    if bad.any():
        raise ValueError(f"到期日无法解析行数={bad.sum()}。应在 00_validate.py 阻断。")

    df["dte"] = df["_expire_date"].apply(lambda x: _compute_dte(x, valuation_date))

    if "days_to_expiry" in df.columns:
        df["days_to_expiry"] = _safe_float(df["days_to_expiry"]).fillna(
            df["_expire_date"].apply(lambda x: (x - valuation_date).days))
    else:
        df["days_to_expiry"] = df["_expire_date"].apply(lambda x: (x - valuation_date).days)

    df["moneyness"] = df["strike_price"] / df["spot_price"].replace(0, np.nan)
    df["option_type_norm"] = df["option_type"].astype(str).str.strip().str.upper().map(
        lambda x: OPTION_TYPE_MAP.get(x, x))
    return df


def _compute_gex(df):
    from scipy.stats import norm
    df = df.copy()
    spot = df["spot_price"]
    iv = df["iv"]
    dte = df["dte"]
    strike = df["strike_price"]
    # v0.3.6: 缺失不冒充 0（用户真实性原则 2026-11-29）。
    # 旧版 oi.fillna(0) 会让"未知持仓"变成"无 Gamma 贡献"，
    # 汇总后产出误导性的 GEX 伪零。现保留 NaN，由下游 sum(skipna) 自然处理，
    # 全部缺失时聚合结果为 NaN（渲染「—」）而非 0。
    oi = df["oi"]
    # v0.3.8(E16): 乘数缺失/非正 → 报错阻断，不再 fillna(1)。
    # ETF 期权真实乘数=10000，填 1 会把 GEX 低估约一万倍；
    # 「不影响符号方向」掩盖了量级错误，下游 gex_std/机制评分全部失真。
    mult = pd.to_numeric(df["contract_multiplier"], errors="coerce")
    bad_mult = mult.isna() | (mult <= 0)
    if bad_mult.any():
        raise ValueError(
            f"contract_multiplier 缺失或非正的行数={int(bad_mult.sum())}（E16 阻断）。"
            "乘数缺失时 GEX 会被低估约万倍，禁止用 1 顶替；请补齐采集数据后重跑。")

    valid = (spot > 0) & (iv > 0) & (dte > 0) & (strike > 0)
    d1 = pd.Series(np.nan, index=df.index)
    # 完整 Black-Scholes d1：
    #   d1 = [ln(S/K) + (r - q + σ²/2)·T] / (σ·√T)
    # v0.3.2 及以前缺 (r - q)·T 项（等价于强制 r=q=0），
    # 对远月与深实值合约的 gamma/GEX 有系统性偏差。
    # 现补全该项；默认 r=q=0 时数值与旧版完全一致。
    drift = (RISK_FREE_RATE - DIVIDEND_YIELD + 0.5 * iv.loc[valid] ** 2) * dte.loc[valid]
    d1.loc[valid] = (
        np.log(spot.loc[valid] / strike.loc[valid]) + drift
    ) / (iv.loc[valid] * np.sqrt(dte.loc[valid]))

    # v0.3.6: 无效合约（IV/DTE/价格缺失）gamma 置 NaN 而非 0，
    # 避免"无法计算"被渲染成"Gamma 为零"，进而在汇总时产出 GEX 伪零。
    gamma = pd.Series(np.nan, index=df.index)
    # 含分红时的 gamma：e^{-qT}·φ(d1) / (S·σ·√T)
    # q=0 时退化为旧版 φ(d1)/(S·σ·√T)
    gamma.loc[valid] = (
        np.exp(-DIVIDEND_YIELD * dte.loc[valid]) * norm.pdf(d1.loc[valid])
    ) / (spot.loc[valid] * iv.loc[valid] * np.sqrt(dte.loc[valid]))
    df["gamma_proxy"] = gamma

    raw = gamma * oi * mult * spot ** 2
    put_mask = df["option_type_norm"] == "PUT"
    raw.loc[put_mask] = -raw.loc[put_mask]
    df["gex_raw"] = raw

    df["expiry_weight"] = 0.5 ** (df["days_to_expiry"].clip(lower=0) / GEX_HALFLIFE_DAYS)
    df["gex"] = raw * df["expiry_weight"]
    return df


def _aggregate_walls(df):
    walls = (
        df.dropna(subset=["strike_price", "gex"])
        .groupby(["underlying_code", "expire_date", "strike_price"], as_index=False)["gex"]
        .sum()
    )
    walls = walls.sort_values(["underlying_code", "expire_date", "strike_price"])
    walls["gex_abs"] = walls["gex"].abs()
    walls["gex_rank"] = walls.groupby(["underlying_code", "expire_date"])["gex_abs"].rank(
        method="first", ascending=False)
    walls["is_call_wall"] = walls["gex"] > 0
    walls["is_put_wall"] = walls["gex"] < 0
    return walls


def _compute_iv_skew(df):
    rows = []
    for (u, e), g in df.groupby(["underlying_code", "expire_date"]):
        if len(g) < MIN_CONTRACTS_FOR_SKEW:
            continue
        g = g.dropna(subset=["iv", "moneyness", "option_type_norm"])
        if g.empty:
            continue
        put = g[(g["option_type_norm"] == "PUT") & (g["moneyness"] < 1.0)]["iv"].mean()
        call = g[(g["option_type_norm"] == "CALL") & (g["moneyness"] > 1.0)]["iv"].mean()
        if pd.notna(put) and pd.notna(call):
            rows.append({"underlying_code": u, "expire_date": e,
                         "iv_skew": put - call, "iv_put_otm": put, "iv_call_otm": call})
    if not rows:
        return pd.DataFrame(columns=["underlying_code", "expire_date", "iv_skew", "iv_put_otm", "iv_call_otm"])
    return pd.DataFrame(rows)


def _compute_iv_term_structure(df):
    rows = []
    # v0.3.9(F-A): groupby 必须含 expire_date。原实现按 (标的, 类型) 分组，
    # 把所有到期日的 ATM 行混在一起 mean()，每标的每类型只吐 1 个期限点
    # （且 dte 是跨到期日的平均，口径本身错误），下游 03 要求 len(t) >= 2
    # 才计算 term_near_far → 该列恒空。现按 (标的, 类型, 到期日) 分组，
    # 每个到期日一个期限点，并输出 expire_date 键供下游核对。
    for (u, t, e), g in df.groupby(["underlying_code", "option_type_norm", "expire_date"]):
        g = g.dropna(subset=["iv", "dte", "moneyness"])
        if g.empty:
            continue
        atm = g[(g["moneyness"] >= 0.95) & (g["moneyness"] <= 1.05)]
        if atm.empty:
            diffs = g["moneyness"].sub(1).abs()
            if diffs.dropna().empty:
                continue
            idx = diffs.idxmin()
            atm = g.loc[[idx]]
        iv_m, dte_m = atm["iv"].mean(), atm["dte"].mean()
        if pd.notna(iv_m) and pd.notna(dte_m):
            rows.append({"underlying_code": u, "option_type": t, "expire_date": e,
                         "dte": dte_m, "iv": iv_m})
    if not rows:
        return pd.DataFrame(columns=["underlying_code", "option_type", "expire_date", "dte", "iv"])
    return pd.DataFrame(rows).sort_values(["underlying_code", "option_type", "dte"])


def _classify_expiry_bucket(df):
    result = df.copy()
    result["expiry_bucket"] = ""
    for code, g in result.groupby("underlying_code"):
        exps = sorted(g["expire_date"].dropna().astype(str).unique())
        n = len(exps)
        if n == 0:
            continue
        if n == 1:
            mapping = {exps[0]: "near"}
        elif n == 2:
            mapping = {exps[0]: "near", exps[1]: "far"}
        else:
            mapping = {exps[0]: "near", exps[-1]: "far"}
            for e in exps[1:-1]:
                mapping[e] = "mid"
        mask = result["underlying_code"] == code
        result.loc[mask, "expiry_bucket"] = result.loc[mask, "expire_date"].astype(str).map(mapping)
    return result


def _classify_moneyness_bucket(df):
    result = df.copy()

    def _classify(row):
        m = row.get("moneyness")
        t = row.get("option_type_norm")
        if pd.isna(m) or t not in ("CALL", "PUT"):
            return "other"
        if 0.95 <= m <= 1.05:
            return "atm"
        if t == "PUT":
            if 0.90 <= m < 0.95:
                return "otm5"
            if 0.85 <= m < 0.90:
                return "otm10"
            if m < 0.85:
                return "deep_otm"
        else:
            if 1.05 < m <= 1.10:
                return "otm5"
            if 1.10 < m <= 1.15:
                return "otm10"
            if m > 1.15:
                return "deep_otm"
        return "other"

    result["moneyness_bucket"] = result.apply(_classify, axis=1)
    return result


def _compute_surface_matrix(df):
    if df.empty:
        return pd.DataFrame()
    df = _classify_expiry_bucket(df)
    df = _classify_moneyness_bucket(df)

    for c in ["iv", "oi", "volume", "gex", "gex_raw", "days_to_expiry", "delta_raw"]:
        if c in df.columns:
            df[c] = _safe_float(df[c])

    agg = {
        "iv_mean": ("iv", "mean"),
        "iv_median": ("iv", "median"),
        "oi_sum": ("oi", "sum"),
        "volume_sum": ("volume", "sum"),
        "gex_sum": ("gex", "sum"),
        "gex_raw_sum": ("gex_raw", "sum"),
        "n_contracts": ("contract_code", "count"),
        "dte_mean": ("days_to_expiry", "mean"),
    }
    if "delta_raw" in df.columns:
        agg["delta_mean"] = ("delta_raw", "mean")

    return df.groupby(
        ["underlying_code", "expiry_bucket", "moneyness_bucket", "option_type_norm"],
        as_index=False
    ).agg(**agg)


def _locate_input(validated_dir, data_date_str):
    """v0.3.2：指定日期但文件不存在时返回 None，不再 fallback 到最新文件。"""
    if data_date_str:
        for name in (f"validated_{data_date_str}.parquet",
                     f"validated_{data_date_str.replace('-', '')}.parquet"):
            p = validated_dir / name
            if p.exists():
                return p
        d = _parse_date_maybe(data_date_str)
        if d:
            p = validated_dir / f"validated_{d.isoformat()}.parquet"
            if p.exists():
                return p
        # 指定日期但三处都找不到 → 明确返回 None
        return None
    # 未指定日期才 fallback 最新（CLI 里 --date 几乎总会被传，仅手工调用兜底）
    candidates = sorted(validated_dir.glob("validated_*.parquet"))
    return candidates[-1] if candidates else None


def _locate_validation_json(parquet_path):
    date_part = parquet_path.stem.replace("validated_", "")
    p = parquet_path.parent / f"validation_{date_part}.json"
    if p.exists():
        return p
    candidates = sorted(parquet_path.parent.glob("validation_*.json"))
    return candidates[-1] if candidates else None


def run_compute(validated_dir, output_dir, data_date_str=None, hv_window=MIN_HV_WINDOW, hist_close_path=None):
    # v0.3.4: 业务入口严格校验配置，坏 JSON 直接抛错而非静默用默认值
    _load_pricing_params(strict=True)
    m = IndicatorManifest()
    m.run_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    m.python = platform.python_version()

    vdir = Path(validated_dir)
    odir = Path(output_dir)
    odir.mkdir(parents=True, exist_ok=True)

    if data_date_str:
        m.data_date = str(_parse_date_maybe(data_date_str) or data_date_str)

    candidate = _locate_input(vdir, data_date_str)
    if candidate is None:
        if data_date_str:
            m.add_error(
                f"未找到 validated_{data_date_str}.parquet（指定日期不存在，禁止 fallback 到最新文件）"
                f"\n  → 先跑 00_validate.py --date {data_date_str}"
                f"\n  → 或确认 data/validated/ 下有对应文件"
            )
        else:
            m.add_error(f"未找到任何 validated parquet: {validated_dir}")
        return m
    m.input_file = str(candidate)

    vj = _locate_validation_json(candidate)
    if vj is not None:
        try:
            with open(vj, "r", encoding="utf-8") as f:
                m.validated_manifest = json.load(f)
        except Exception as e:
            m.add_warning(f"读 validation json 失败: {e}")

    df = pd.read_parquet(candidate)
    m.input_rows = len(df)
    if df.empty:
        m.add_error("validated parquet 为空")
        return m

    required = {
        "contract_code", "underlying_code", "option_type", "strike_price",
        "expire_date", "iv", "oi", "volume", "contract_multiplier", "spot_price",
    }
    missing = required - set(df.columns)
    if missing:
        m.add_error(f"缺少字段: {sorted(missing)}")
        return m

    df = df[df["underlying_code"].notna() & (df["underlying_code"] != "")].copy()

    data_date = _parse_date_maybe(data_date_str) if data_date_str else None
    if data_date is None and "data_date" in df.columns and len(df) > 0:
        data_date = _parse_date_maybe(str(df["data_date"].iloc[0]))
    if data_date is None:
        data_date = date.today()
        m.add_warning("未传入数据日期，fallback 当天")
    m.data_date = str(data_date)

    # v0.3.5: 真实验证利率接入计算层（用户授权 2026-11-23）。
    # 只有「取到中债真实值且通过交叉验证」(verified/real) 才把真实利率入模；
    # 否则沿用 config 的估算值。逐日标注 rf_label/rf_used，向前不向后：
    # 每日重算时用该日自己的利率，历史不追溯改写。
    global RISK_FREE_RATE
    _rf_est = RISK_FREE_RATE
    _rf_label = "estimated"
    try:
        from common.risk_free import get_rate_state, rate_label, LABEL_REAL
        _d8 = data_date.strftime("%Y%m%d")
        _st = get_rate_state(_d8)
        if rate_label(_st) == LABEL_REAL:
            RISK_FREE_RATE = float(_st["chinabond"]["yield_pct"]) / 100.0
            _rf_label = "real"
        else:
            RISK_FREE_RATE = _rf_est
    except Exception as _e:
        RISK_FREE_RATE = _rf_est
        m.add_warning(f"真实利率接入失败，沿用估算值: {type(_e).__name__}")
    df["rf_used"] = RISK_FREE_RATE
    df["rf_label"] = _rf_label
    m.add_warning(f"利率口径: {_rf_label} r={RISK_FREE_RATE:.4%}"
                  if _rf_label == "real" else
                  f"利率口径: {_rf_label} r={RISK_FREE_RATE:.4%}（估算）")

    df = _build_basic_fields(df, data_date)

    if "hv" not in df.columns:
        df["hv"] = np.nan
    # v0.3.8(E3): HV 主路径接采集簿 hv_raw（00 已映射「历史波动率%」列，单位%）。
    # 原实现只认 --hist-close CSV，日常一键流程从不传该参数 → hv 恒 NaN、
    # iv_hv_ratio 断链。现优先用 hv_raw/100 转小数（与 iv 同量纲）；
    # 全 0 视为「通达信未算完」置 NaN+告警（宁缺勿假，与原始数据门禁同哲学）。
    # CSV 路径保留为次级补充：只填仍缺的标的，不覆盖采集簿值。
    if "hv_raw" in df.columns:
        _hvr = pd.to_numeric(df["hv_raw"], errors="coerce")
        _nz = _hvr[_hvr.notna() & (_hvr != 0)]
        if _hvr.notna().any() and _nz.empty:
            m.add_warning("hv_raw 全为 0：视为采集端未算完，HV 置缺失（E3）")
        elif not _nz.empty:
            df["hv"] = (_hvr / 100.0).where(_hvr != 0)
            _no_hv = sorted(df.loc[df["hv"].isna(), "underlying_code"].dropna().unique())
            if _no_hv:
                m.add_warning(f"以下标的 hv_raw 缺失/为0，HV 记缺失: {_no_hv}（E3）")
        else:
            m.add_warning("hv_raw 全缺失，HV 待 CSV 补充或记缺失（E3）")
    if hist_close_path and Path(hist_close_path).exists():
        try:
            close_df = pd.read_csv(hist_close_path)
            date_col = next((c for c in close_df.columns if c.lower() in ("date", "日期")), None)
            code_col = next((c for c in close_df.columns if c.lower() in ("code", "代码")), None)
            price_col = next((c for c in close_df.columns if c.lower() in ("close", "收盘价")), None)
            if date_col and code_col and price_col:
                close_df[date_col] = pd.to_datetime(close_df[date_col])
                for u in df["underlying_code"].unique():
                    sub = close_df[
                        close_df[code_col].astype(str).str.extract(r'(\d{6})')[0] == u
                    ].sort_values(date_col)
                    if len(sub) >= hv_window:
                        hv = _compute_hv(pd.to_numeric(sub[price_col], errors="coerce"), hv_window)
                        last = hv.dropna()
                        # v0.3.8(E3): CSV 只补 hv 仍缺失的标的，不覆盖采集簿 hv_raw 值
                        _umask = (df["underlying_code"] == u) & df["hv"].isna()
                        if not last.empty and _umask.any():
                            df.loc[_umask, "hv"] = float(last.iloc[-1])
            else:
                m.add_warning("历史收盘价 CSV 缺 date/code/close 列，HV 跳过")
        except Exception as e:
            m.add_warning(f"HV 计算失败: {e}")

    df["iv_hv_ratio"] = df["iv"] / df["hv"].replace(0, np.nan)

    df = _compute_gex(df)
    walls = _aggregate_walls(df)
    skew = _compute_iv_skew(df)
    ts = _compute_iv_term_structure(df)
    surface = _compute_surface_matrix(df)

    out_df = df.copy()
    if "_expire_date" in out_df.columns:
        out_df["_expire_date"] = out_df["_expire_date"].apply(
            lambda x: x.isoformat() if hasattr(x, "isoformat") else str(x)
        )

    # v0.3.4: 全部产物走原子写，避免中断留下半截 parquet
    from atomic_write import atomic_write_parquet, atomic_write_json

    out_file = odir / f"indicators_{m.data_date}.parquet"
    atomic_write_parquet(out_df, out_file, index=False)
    m.output_file = str(out_file)
    m.output_rows = len(out_df)
    m.underlying_codes = sorted(df["underlying_code"].dropna().unique().tolist())
    m.columns = list(out_df.columns)

    surface_file = odir / f"surface_{m.data_date}.parquet"
    atomic_write_parquet(surface, surface_file, index=False)
    m.surface_file = str(surface_file)

    atomic_write_parquet(walls, odir / f"walls_{m.data_date}.parquet", index=False)
    atomic_write_parquet(skew, odir / f"iv_skew_{m.data_date}.parquet", index=False)
    atomic_write_parquet(ts, odir / f"iv_term_structure_{m.data_date}.parquet", index=False)

    atomic_write_json(odir / f"indicators_manifest_{m.data_date}.json", asdict(m))

    return m


def main():
    parser = argparse.ArgumentParser(description="期权链指标计算")
    parser.add_argument("--date", default=None)
    parser.add_argument("--validated-dir", default="data/validated")
    parser.add_argument("--output-dir", default="data/indicators")
    parser.add_argument("--hv-window", type=int, default=MIN_HV_WINDOW)
    parser.add_argument("--hist-close", default=None)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    m = run_compute(args.validated_dir, args.output_dir, args.date, args.hv_window, args.hist_close)

    if m.errors:
        logging.error("指标计算失败")
        for e in m.errors:
            logging.error("ERROR: %s", e)
        sys.exit(1)
    logging.info("指标计算完成: %s", m.output_file)
    for w in m.warnings:
        logging.warning("WARN: %s", w)
    sys.exit(0)


if __name__ == "__main__":
    main()
