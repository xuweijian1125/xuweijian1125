"""03_spot_features.py (v0.3.3)

新增：B区代理传导力（硬编码权重，过渡版，未验证）

v0.3.3 变更（相对 v0.3.2）：
- find_spot_file 增加 data_date 参数，按日期过滤现货池文件，不再永远返回第一个；
- run() 里调用 find_spot_file(raw_path, spot_file, data_date)；
- 现货池文件名日期与 data_date 不一致时报错退出，不静默读错日期。
"""

from __future__ import annotations

import argparse
import logging
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

SCRIPT_VERSION = "0.4.1"

# ============ B区代理权重（硬编码，过渡版，未验证）============
PROXY_WEIGHTS = {
    "159865": {"510300": 0.60, "510500": 0.20, "159915": 0.20},  # 养殖
    "159611": {"510300": 0.60, "510050": 0.30, "510500": 0.10},  # 电力
    "159736": {"510300": 0.70, "510050": 0.20, "510500": 0.10},  # 食品饮料
    "512800": {"510050": 0.70, "510300": 0.30},                 # 银行
    "560280": {"510300": 0.60, "510500": 0.30, "510050": 0.10},  # 工程机械
    "159859": {"159915": 0.50, "510300": 0.30, "588000": 0.20},  # 生物医药
    "159516": {"588000": 0.70, "510300": 0.20, "159915": 0.10},  # 半导体设备
    "515210": {"510050": 0.50, "510300": 0.40, "510500": 0.10},  # 钢铁
    "560860": {"510300": 0.50, "510500": 0.30, "510050": 0.20},  # 工业有色
    "159870": {"510300": 0.60, "510500": 0.30, "510050": 0.10},  # 化工
    "512200": {"510050": 0.50, "510300": 0.40, "510500": 0.10},  # 房地产
    "512000": {"510300": 0.60, "510050": 0.20, "159915": 0.20},  # 券商
    "561360": {"510050": 0.70, "510300": 0.30},                 # 石油
    "515220": {"510050": 0.60, "510300": 0.40},                 # 煤炭
    "515880": {"159915": 0.60, "510300": 0.30, "588000": 0.10},  # 通信
}
DEFAULT_PROXY = {"510300": 1.0}
NO_PROXY_CODES = {"518880"}  # 黄金：商品类，无权益代理

SPOT_COL_ALIASES = {'code': ['代码', '交易代码', 'code'], 'name': ['名称', 'name'], 'close': ['现价', '收盘价', 'close'], 'chg': ['涨幅%', '涨幅', '涨跌幅%'], 'ret5': ['5日涨幅%', '5日涨幅'], 'ret20': ['20日涨幅%', '20日涨幅'], 'ret60': ['60日涨幅%', '60日涨幅'], 'volratio': ['量比'], 'turnover': ['换手%', '换手率%'], 'mainnet': ['主力净比%', '主力净比'], 'amount': ['总金额', '成交额'], 'ma5dist': ['距5日线%', '距5日线'], 'updays': ['连涨天'], 'share': ['份额', '总份额', '流通份额', '基金份额', '最新份额', '总股本(亿)', '总股本', 'share', 'shares'], 'shape_s': ['短期形态'], 'shape_m': ['中期形态'], 'shape_l': ['长期形态']}

ENCODINGS = ["gbk", "gb18030", "utf-8-sig", "utf-8"]

# ============ MODULE_INFO（update_map.py 读取，勿删）============
MODULE_INFO = {
    "name": "03_spot_features.py",
    "version": "0.4.1",
    "inputs": [
        "data/indicators/indicators_{date}.parquet",
        "data/indicators/iv_skew_{date}.parquet",
        "data/indicators/iv_term_structure_{date}.parquet",
        "data/raw/现货观察池*.xls",
    ],
    "outputs": [
        "data/features/features_today_{date}.parquet",
        "data/features/features_history.parquet",
    ],
    "key_functions": [
        "aggregate_option_features", "compute_divergence",
        "compute_b_proxy_features", "compute_proxy_conduction",
        "merge_features", "append_history",
    ],
    "preserved_features": [
        "A区近远月聚合(near_*/far_*)",
        "A区背离(term_slope_*/divergence_pattern/verdict/far_data_quality)",
        "B区代理传导(proxy_*/PROXY_WEIGHTS硬编码)",
        "NO_PROXY_CODES含518880(黄金不适用)",
        "v0.3.4: 现货池新增 share 列（份额），缺失时 NaN，不阻断",
        "v0.3.6: 新增 last_*/all_*/mid_oi_share/near_far_oi_coverage/n_expiries，旧列一个不删",
    ],
    "known_pitfalls": [
        "v0.4.0 口径变更: _quality 移除 GEX占比条件，只看 far_oi/far_oi_share；GEX占比分母是净额非绝对值之和，不适合做质量判据(510500实测181.5%)",
        "v0.4.0 版本号说明: 分桶改动原编为0.3.6，与历史工程化四期的0.3.6撞号(同指两事)，故升次版号到0.4.0区分；语义变更属破坏性改动",
        "v0.3.6(本系列) 口径变更: far 由末月改为次月，末月另存 last_*；far_*/term_slope_* 历史值不可直接跨版本比较，须重跑历史",
        "文档与代码不一致(已核实): CHANGELOG 称 v0.3.5 新增 far_gex_share_v2(绝对值分母)，但 v0.2.19~v0.2.22 代码中均无此字段，勿据文档以为已实现",
        "v0.3.6: direction_score 持平/缺失记0（原记-1），方向分会变，_vote 为唯一投票入口",
        "v0.3.6: proxy_gamma_score 只取GEX符号不看量级，各代理同号时恒为±1.00，是设计取舍不是bug",
        "PROXY_WEIGHTS是硬编码主观权重，报告必须标'未验证'",
        "append_history必须按(date, code)去重，同日重跑不重复",
        "_classify_expiry_bucket按标的分别分near/mid/far，不能全局分",
        "B区代理依赖A区先算完",
        "term_slope_skew与near_skew均为小数口径，阈值0.01=1个IV点，不是1.0（2026-11-09修复）",
        "v0.3.3: find_spot_file 按 data_date 过滤现货池，不一致报错",
        "v0.3.2: locate_indicators 指定date但文件不存在时返回None，禁止fallback最新文件",
        "v0.3.4: 现货池份额列走 load_spot_pool 的 else 分支自动 _safe_float，无需改函数；share 原始值写进 features_history，变化率在 04 算",
    ],
}
# ================================================================

def _clean_code(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    m = re.search(r'(\d{6})', str(v))
    return m.group(1) if m else ""


def _find_col(df, candidates):
    cols = [str(c).strip() for c in df.columns]
    for cand in candidates:
        for c in cols:
            if cand == c:
                return c
    for cand in candidates:
        for c in cols:
            if cand in c:
                return c
    return None


def _read_spot_raw(path):
    if path.suffix.lower() == ".xlsx":
        return pd.read_excel(path, dtype=str)
    if path.suffix.lower() == ".xls":
        try:
            return pd.read_excel(path, engine="xlrd", dtype=str)
        except Exception:
            pass
        for enc in ENCODINGS:
            try:
                df = pd.read_csv(path, sep="\t", encoding=enc, dtype=str)
                if df.shape[1] > 3:
                    return df
            except Exception:
                continue
        raise ValueError(f"现货池读取失败: {path}")
    if path.suffix.lower() == ".csv":
        for enc in ENCODINGS:
            try:
                return pd.read_csv(path, encoding=enc, dtype=str)
            except Exception:
                continue
        raise ValueError(f"现货池 CSV 读取失败: {path}")
    raise ValueError(f"不支持: {path}")


def _safe_float(v):
    try:
        return float(str(v).replace(",", "").replace("=", "").replace('"', ""))
    except Exception:
        return float("nan")


def load_spot_pool(path):
    raw = _read_spot_raw(path)
    out = pd.DataFrame()
    missing = []
    for target, cands in SPOT_COL_ALIASES.items():
        col = _find_col(raw, cands)
        if col is None:
            if target in ("code", "name", "close"):
                missing.append(target)
            out[target] = np.nan
            continue
        if target == "code":
            out["code"] = raw[col].apply(_clean_code)
        elif target == "name":
            out["name"] = raw[col].astype(str)
        elif target.startswith("shape_"):
            out[target] = raw[col].astype(str)
        else:
            out[target] = raw[col].apply(_safe_float)
        if target == "share":
            # 指数（999xxx）的“总股本”是全市场股本，不是 ETF 份额，置 NaN
            out.loc[out["code"].astype(str).str.startswith("999"), "share"] = np.nan
    if missing:
        raise ValueError(f"现货池缺关键列: {missing}")
    out = out[out["code"].str.len() == 6].copy()
    out = out[out["close"] > 0].copy()
    return out


def load_indicators(path):
    return pd.read_parquet(path)


def load_optional_parquet(path):
    if path.exists():
        return pd.read_parquet(path)
    return pd.DataFrame()


def _nearest_atm_iv(g, spot):
    g = g.dropna(subset=["iv", "strike_price"])
    if g.empty:
        return np.nan
    g = g.copy()
    g["dist"] = (g["strike_price"] - spot).abs()
    return float(g.nsmallest(3, "dist")["iv"].mean())


def _wall_oi(g, opt_type, spot):
    sub = g[(g["option_type_norm"] == opt_type) & g["oi"].notna()]
    if sub.empty:
        return np.nan, np.nan
    grp = sub.groupby("strike_price")["oi"].sum().sort_values(ascending=False)
    wall = float(grp.index[0])
    return wall, (wall - spot) / spot * 100 if spot > 0 else np.nan


def _wall_state(spot, put_wall, call_wall):
    if pd.isna(put_wall) or pd.isna(call_wall):
        return "Wall缺失"
    if spot < put_wall:
        return "破PutWall"
    if spot > call_wall:
        return "破CallWall"
    return "钉区间"


def _max_pain(g):
    if g.empty or "strike_price" not in g.columns:
        return np.nan
    strikes = sorted(g["strike_price"].dropna().unique())
    if not strikes:
        return np.nan
    call = g[g["option_type_norm"] == "CALL"]
    put = g[g["option_type_norm"] == "PUT"]
    best_k, best_pain = np.nan, float("inf")
    for k in strikes:
        c_loss = float(((call["strike_price"] - k).clip(lower=0) * call["oi"]).sum())
        p_loss = float(((k - put["strike_price"]).clip(lower=0) * put["oi"]).sum())
        pain = c_loss + p_loss
        if pain < best_pain:
            best_pain, best_k = pain, k
    return float(best_k)


def _classify_expiry_bucket(df):
    """按标的分别分桶。

    v0.3.6 口径变更（原 far=末月，中间月全部塞 mid 且日报不展示）：
    - near = 首月（不变）
    - far  = 次月（原 mid 的第一个月）；只有 1 个到期月时无 far
    - mid  = 第 3 个及以后的到期月（仍然计算，供追溯）
    - last = 末月标记列 is_last_expiry，另在聚合里产出 last_* 字段

    变更原因：末月持仓常不足 2%，导致 far_data_quality 恒为 low、
    远虑/伏笔建立在极小样本上，而占比最大的次月被完全丢弃。
    """
    result = df.copy()
    result["expiry_bucket"] = ""
    result["is_last_expiry"] = False
    for code, g in result.groupby("underlying_code"):
        exps = sorted(g["_expire_date"].dropna().astype(str).unique())
        n = len(exps)
        if n == 0:
            continue
        if n == 1:
            mapping = {exps[0]: "near"}
        elif n == 2:
            mapping = {exps[0]: "near", exps[1]: "far"}
        else:
            mapping = {exps[0]: "near", exps[1]: "far"}
            for e in exps[2:]:
                mapping[e] = "mid"
        mask = result["underlying_code"] == code
        result.loc[mask, "expiry_bucket"] = result.loc[mask, "_expire_date"].astype(str).map(mapping)
        result.loc[mask & (result["_expire_date"].astype(str) == exps[-1]), "is_last_expiry"] = True
    return result


def _classify_moneyness_bucket(row):
    m, t = row.get("moneyness"), row.get("option_type_norm")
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


def aggregate_option_features(ind, skew, ts):
    if ind.empty:
        return pd.DataFrame()
    ind = ind.copy()
    if "_expire_date" not in ind.columns:
        ind["_expire_date"] = ind["expire_date"]
    ind = _classify_expiry_bucket(ind)
    if "moneyness" not in ind.columns:
        ind["moneyness"] = ind["strike_price"] / ind["spot_price"].replace(0, np.nan)
    ind["moneyness_bucket"] = ind.apply(_classify_moneyness_bucket, axis=1)

    rows = []
    for code, g in ind.groupby("underlying_code"):
        spot_series = g["spot_price"].dropna()
        spot = float(spot_series.iloc[0]) if not spot_series.empty else np.nan
        row = {"code": code}

        for bucket in ["near", "mid", "far"]:
            sub = g[g["expiry_bucket"] == bucket]
            if sub.empty:
                continue
            atm = sub[sub["moneyness_bucket"] == "atm"]
            row[f"{bucket}_atm_iv"] = float(atm["iv"].mean()) if not atm.empty else np.nan
            otm_put = sub[(sub["moneyness_bucket"].isin(["otm5", "otm10"])) & (sub["option_type_norm"] == "PUT")]
            otm_call = sub[(sub["moneyness_bucket"].isin(["otm5", "otm10"])) & (sub["option_type_norm"] == "CALL")]
            row[f"{bucket}_otm_put_iv"] = float(otm_put["iv"].mean()) if not otm_put.empty else np.nan
            row[f"{bucket}_otm_call_iv"] = float(otm_call["iv"].mean()) if not otm_call.empty else np.nan
            if pd.notna(row[f"{bucket}_otm_put_iv"]) and pd.notna(row[f"{bucket}_otm_call_iv"]):
                row[f"{bucket}_skew"] = row[f"{bucket}_otm_put_iv"] - row[f"{bucket}_otm_call_iv"]
            else:
                row[f"{bucket}_skew"] = np.nan
            put_oi = float(sub[sub["option_type_norm"] == "PUT"]["oi"].sum())
            call_oi = float(sub[sub["option_type_norm"] == "CALL"]["oi"].sum())
            row[f"{bucket}_pcr"] = put_oi / call_oi if call_oi > 0 else np.nan
            row[f"{bucket}_gex"] = float(sub["gex_raw"].sum()) if "gex_raw" in sub.columns else np.nan
            put_wall, dist_put = _wall_oi(sub, "PUT", spot)
            call_wall, dist_call = _wall_oi(sub, "CALL", spot)
            row[f"{bucket}_put_wall"] = put_wall
            row[f"{bucket}_call_wall"] = call_wall
            row[f"{bucket}_dist_put"] = dist_put
            row[f"{bucket}_dist_call"] = dist_call
            row[f"{bucket}_wall_state"] = _wall_state(spot, put_wall, call_wall)
            row[f"{bucket}_oi"] = float(sub["oi"].sum())
            row[f"{bucket}_n_contracts"] = int(len(sub))

        # v0.3.6: 末月单独聚合（原 far 口径），保证历史可追溯
        last_sub = g[g.get("is_last_expiry", pd.Series(False, index=g.index)) == True]
        if not last_sub.empty:
            l_atm = last_sub[last_sub["moneyness_bucket"] == "atm"]
            row["last_atm_iv"] = float(l_atm["iv"].mean()) if not l_atm.empty else np.nan
            l_put = float(last_sub[last_sub["option_type_norm"] == "PUT"]["oi"].sum())
            l_call = float(last_sub[last_sub["option_type_norm"] == "CALL"]["oi"].sum())
            row["last_pcr"] = l_put / l_call if l_call > 0 else np.nan
            row["last_gex"] = float(last_sub["gex_raw"].sum()) if "gex_raw" in last_sub.columns else np.nan
            row["last_oi"] = float(last_sub["oi"].sum())
            row["last_expiry_date"] = str(last_sub["_expire_date"].iloc[0])
        row["n_expiries"] = int(g["_expire_date"].dropna().astype(str).nunique())

        total_oi = float(g["oi"].sum())
        total_gex = float(g["gex_raw"].sum()) if "gex_raw" in g.columns else np.nan
        for b in ["near", "far", "mid", "last"]:
            oi = row.get(f"{b}_oi", np.nan)
            gex = row.get(f"{b}_gex", np.nan)
            row[f"{b}_oi_share"] = oi / total_oi if pd.notna(oi) and total_oi > 0 else np.nan
            row[f"{b}_gex_share"] = gex / total_gex if pd.notna(gex) and pd.notna(total_gex) and abs(total_gex) > 0 else np.nan

        # v0.3.6: 全到期汇总（不丢任何持仓），用于核对分桶覆盖率
        row["all_oi"] = total_oi
        row["all_gex"] = total_gex
        all_put = float(g[g["option_type_norm"] == "PUT"]["oi"].sum())
        all_call = float(g[g["option_type_norm"] == "CALL"]["oi"].sum())
        row["all_pcr"] = all_put / all_call if all_call > 0 else np.nan
        covered = sum(row.get(f"{b}_oi", 0) or 0 for b in ["near", "far"])
        row["near_far_oi_coverage"] = covered / total_oi if total_oi > 0 else np.nan

        row["spot_price"] = spot
        near_sub = g[g["expiry_bucket"] == "near"]
        row["atm_iv"] = row.get("near_atm_iv", np.nan)
        hv_series = g["hv"].dropna() if "hv" in g.columns else pd.Series([], dtype=float)
        row["hv"] = float(hv_series.iloc[0]) if not hv_series.empty else np.nan
        row["iv_hv_ratio"] = (row["atm_iv"] / row["hv"]) if (pd.notna(row["atm_iv"]) and pd.notna(row["hv"]) and row["hv"] > 0) else np.nan
        call_oi = float(near_sub[near_sub["option_type_norm"] == "CALL"]["oi"].sum())
        put_oi = float(near_sub[near_sub["option_type_norm"] == "PUT"]["oi"].sum())
        row["pcr_oi"] = put_oi / call_oi if call_oi > 0 else np.nan
        put_wall, dist_put = _wall_oi(near_sub, "PUT", spot)
        call_wall, dist_call = _wall_oi(near_sub, "CALL", spot)
        row["put_wall_oi"] = put_wall
        row["call_wall_oi"] = call_wall
        row["dist_put_pct"] = dist_put
        row["dist_call_pct"] = dist_call
        row["wall_state"] = _wall_state(spot, put_wall, call_wall)
        row["gex_raw_sum"] = float(g["gex_raw"].sum()) if "gex_raw" in g.columns else np.nan
        row["gex_weighted_sum"] = float(g["gex"].sum()) if "gex" in g.columns else np.nan
        notional = float((g["oi"].fillna(0) * g["contract_multiplier"].fillna(1) * spot).sum())
        row["gex_std"] = row["gex_weighted_sum"] / notional if notional > 0 else np.nan
        row["max_pain"] = _max_pain(g)
        row["has_option"] = 1

        sk = np.nan
        if not skew.empty:
            exps = sorted(g["_expire_date"].dropna().astype(str).unique())
            if exps:
                s = skew[(skew["underlying_code"] == code) & (skew["expire_date"].astype(str) == exps[0])]
                if not s.empty:
                    sk = float(s.iloc[0]["iv_skew"])
        row["skew_near"] = sk
        tm = np.nan
        if not ts.empty:
            t = ts[ts["underlying_code"] == code].sort_values("dte")
            if len(t) >= 2:
                tm = float(t.iloc[0]["iv"] - t.iloc[-1]["iv"])
        row["term_near_far"] = tm
        rows.append(row)

    return pd.DataFrame(rows)


def compute_divergence(nf):
    if nf.empty:
        return nf
    df = nf.copy()
    df["term_slope_iv"] = df.get("near_atm_iv", np.nan) - df.get("far_atm_iv", np.nan)
    df["term_slope_skew"] = df.get("near_skew", np.nan) - df.get("far_skew", np.nan)
    df["term_slope_pcr"] = df.get("near_pcr", np.nan) - df.get("far_pcr", np.nan)
    df["term_slope_gex"] = df.get("near_gex", np.nan) - df.get("far_gex", np.nan)

    def _pattern(row):
        iv_s, sk_s = row.get("term_slope_iv"), row.get("term_slope_skew")
        pcr_s, gex_s = row.get("term_slope_pcr"), row.get("term_slope_gex")
        if pd.isna(iv_s) or pd.isna(sk_s):
            return "数据不足"
        if iv_s > 0.02 and sk_s > 0.01:
            return "近月紧张、远月平静"
        if iv_s < -0.02 and sk_s < -0.01:
            return "近月平静、远月紧张"
        if pd.notna(pcr_s) and pd.notna(gex_s):
            if pcr_s < -0.1 and gex_s < 0:
                return "近月进攻、远月防守"
            if pcr_s > 0.1 and gex_s > 0:
                return "近月防守、远月进攻"
        return "无明显背离"

    df["divergence_pattern"] = df.apply(_pattern, axis=1)

    def _verdict(row):
        p = row["divergence_pattern"]
        if p in ("近月平静、远月紧张", "近月进攻、远月防守"):
            return "远虑大于近忧"
        if p in ("近月紧张、远月平静", "近月防守、远月进攻"):
            return "近忧大于远虑"
        if p == "无明显背离":
            return "无明显伏笔"
        return "数据不足"

    df["verdict"] = df.apply(_verdict, axis=1)

    def _quality(row):
        """远月数据质量：只看持仓，不看 GEX 占比。

        v0.4.0 口径变更（经用户确认，方案B）：
        移除 `abs(far_gex_share) < 0.15 → low` 这一条。

        理由：far_gex_share 的分母是各到期 GEX 的**净额**而非绝对值之和，
        近远月符号相反时正负相消，比值可超 100%（510500 实测 181.5%）
        或异常小（588000 1.70%）。它不是"占比"，不适合做质量判据。
        持仓厚薄由 far_oi / far_oi_share 已能充分反映。

        GEX 占比异常改为在日报单独警示，不参与降级。
        """
        far_oi = row.get("far_oi", np.nan)
        far_share = row.get("far_oi_share", np.nan)
        if pd.isna(far_oi) or far_oi < 1000:
            return "low"
        if pd.notna(far_share) and far_share < 0.15:
            return "low"
        if pd.notna(far_share) and far_share >= 0.30:
            return "high"
        return "medium"

    df["far_data_quality"] = df.apply(_quality, axis=1)
    return df


# ============ B区代理传导力（过渡版）============

def compute_proxy_conduction(weights: Dict[str, float], a_dict: Dict[str, Dict]) -> Dict:
    items = []
    for proxy_code, w in weights.items():
        feat = a_dict.get(proxy_code)
        if not feat:
            continue
        items.append((w, proxy_code, feat))

    if not items:
        return {
            "proxy_n": 0, "proxy_weights": "无可用代理",
            "proxy_gamma_score": None, "proxy_gamma_env": "代理无数据",
            "proxy_wall_score": None, "proxy_wall_state": "Wall缺失",
            "proxy_skew": None, "proxy_pcr": None,
            "proxy_strength": "—", "proxy_direction": "无代理(不适用)",
            "proxy_confidence": "不适用",
        }

    total_w = sum(w for w, _, _ in items)
    gamma_score = 0.0
    wall_score = 0.0
    skew_sum = 0.0
    pcr_sum = 0.0
    detail = []

    for w, code, f in items:
        wn = w / total_w
        gex = f.get("near_gex")
        # 设计取舍（v0.3.6 显式说明，不改算法）：
        # 只取 GEX 符号、不看量级，故各代理同号时 gamma_score 恒为 ±1.00。
        # 它只回答"压波动还是放大"，不回答"压得多强"；
        # 不同标的 Gamma 环境相同是预期行为，差异体现在 wall_score。
        gdir = 1.0 if (pd.notna(gex) and gex > 0) else (-1.0 if (pd.notna(gex) and gex < 0) else 0.0)
        gamma_score += wn * gdir

        ws = f.get("near_wall_state", "")
        bsc = {"钉区间": 0.0, "破PutWall": -1.0, "破CallWall": 1.0}.get(ws, 0.0)
        wall_score += wn * bsc

        sk = f.get("near_skew")
        if pd.notna(sk):
            skew_sum += wn * sk
        pc = f.get("near_pcr")
        if pd.notna(pc):
            pcr_sum += wn * pc

        detail.append(f"{code}x{wn:.2f}[{ws}]")

    if gamma_score >= 0.3:
        genv = "正Gamma主导：压波动，beta被钉区间"
        direction = "大盘beta正Gamma：压波动，行业走自身逻辑"
    elif gamma_score <= -0.3:
        genv = "负Gamma主导：放大波动，趋势传导强"
        direction = "大盘beta负Gamma：放大波动，跟随大盘放大"
    else:
        genv = "多代理交织：方向不清"
        direction = "大盘beta多空交织：方向不清"

    if abs(wall_score) < 0.2:
        wtxt = "整体钉区间"
    elif wall_score > 0:
        wtxt = f"偏上方破位({wall_score:+.2f})"
    else:
        wtxt = f"偏下方破位({wall_score:+.2f})"

    n = len(items)
    confidence = ("间接传导·置信度低(多代理加权)" if n >= 2 else "仅1个代理·置信度最低")
    strength = "强" if n >= 2 else "弱"

    return {
        "proxy_n": n,
        "proxy_weights": " ".join(detail),
        "proxy_gamma_score": round(gamma_score, 3),
        "proxy_gamma_env": genv,
        "proxy_wall_score": round(wall_score, 3),
        "proxy_wall_state": wtxt,
        "proxy_skew": round(skew_sum, 3) if skew_sum != 0 else None,
        "proxy_pcr": round(pcr_sum, 3) if pcr_sum != 0 else None,
        "proxy_strength": strength,
        "proxy_direction": direction,
        "proxy_confidence": confidence,
    }


def compute_b_proxy_features(spot, a_feat):
    if a_feat.empty:
        return pd.DataFrame()

    a_dict = {}
    for _, r in a_feat.iterrows():
        a_dict[r["code"]] = {
            "near_gex": r.get("near_gex"),
            "near_wall_state": r.get("near_wall_state"),
            "near_skew": r.get("near_skew"),
            "near_pcr": r.get("near_pcr"),
        }

    a_codes = set(a_feat["code"].unique())
    rows = []
    for _, r in spot.iterrows():
        code = r["code"]
        if code in a_codes:
            continue
        if code in NO_PROXY_CODES:
            rows.append({
                "code": code, "proxy_n": 0, "proxy_weights": "商品类无权益代理",
                "proxy_gamma_score": None, "proxy_gamma_env": "不适用",
                "proxy_wall_score": None, "proxy_wall_state": "—",
                "proxy_skew": None, "proxy_pcr": None,
                "proxy_strength": "—", "proxy_direction": "无期权代理(不适用)",
                "proxy_confidence": "不适用",
            })
            continue
        weights = PROXY_WEIGHTS.get(code, DEFAULT_PROXY)
        result = compute_proxy_conduction(weights, a_dict)
        result["code"] = code
        rows.append(result)

    return pd.DataFrame(rows)


def _vote(v):
    """单项投票：>0 记 +1，<0 记 -1，持平或缺失记 0。

    v0.3.6：原实现 `1 if v>0 else -1` 把持平和缺失都判成看空，
    导致 ret5=0 的标的白拿一张空头票（如 159516 被打到 -5）。
    """
    if v is None:
        return 0
    try:
        f = float(v)
    except Exception:
        return 0
    if pd.isna(f):
        return 0
    if f > 0:
        return 1
    if f < 0:
        return -1
    return 0


def direction_score(row):
    s = 0
    s += _vote(row.get("ret20", 0))
    s += _vote(row.get("ret5", 0))
    s += _vote(row.get("mainnet", 0))
    s += _vote(row.get("ma5dist", 0))
    s += _vote(row.get("updays", 0))
    if s >= 4:
        tag = "偏强"
    elif s >= 2:
        tag = "偏强(弱)"
    elif s >= -1:
        tag = "中性"
    elif s >= -3:
        tag = "偏弱(弱)"
    else:
        tag = "偏弱"
    return tag, s


def merge_features(spot, opt_feat):
    spot = spot.copy()
    spot["has_option"] = spot["code"].isin(opt_feat["code"].unique()).astype(int) if not opt_feat.empty else 0
    if not opt_feat.empty:
        merged = spot.merge(opt_feat.drop(columns=["spot_price", "has_option"], errors="ignore"),
                            on="code", how="left")
    else:
        merged = spot.copy()
    tags = merged.apply(direction_score, axis=1)
    merged["direction_tag"] = [t[0] for t in tags]
    merged["direction_score"] = [t[1] for t in tags]
    return merged


def append_history(today, history_path):
    history_path.parent.mkdir(parents=True, exist_ok=True)
    if history_path.exists():
        hist = pd.read_parquet(history_path)
        hist = hist[~((hist["date"] == today["date"].iloc[0]) & (hist["code"].isin(today["code"])))]
        combined = pd.concat([hist, today], ignore_index=True, sort=False)
    else:
        combined = today.copy()
    combined = combined.sort_values(["date", "code"]).reset_index(drop=True)
    # v0.3.5: 主表原子写 + 写前备份。
    # features_history.parquet 被 04/05/05b/06/07 全部依赖，
    # 旧实现直接 to_parquet 覆盖：中途异常会留下半截文件，
    # 且旧数据已被读入内存、磁盘上无副本可退。
    _atomic_write_history(combined, history_path)
    return len(combined)


def _atomic_write_history(df: pd.DataFrame, history_path: Path) -> None:
    """原子写历史主表，并在覆盖前保留一份 .bak。"""
    from atomic_write import atomic_write_parquet
    if history_path.exists():
        bak = history_path.with_suffix(history_path.suffix + ".bak")
        try:
            shutil.copy2(history_path, bak)
        except Exception as e:
            print(f"[警告] 历史主表备份失败（继续写入）: {e}")
    atomic_write_parquet(df, history_path, index=False)


def find_spot_file(raw_dir, explicit, data_date=None):
    """v0.3.3：按 data_date 过滤现货池，不再永远返回第一个匹配"现货"的文件。"""
    if explicit:
        p = Path(explicit)
        if not p.exists():
            return None
        if data_date:
            date_str = data_date.replace("-", "")
            if date_str not in p.name:
                print(f"[错误] 显式指定的现货池 {p.name} 与日期 {date_str} 不匹配")
                return None
        return p
    if not raw_dir.exists():
        return None
    candidates = [
        f for f in raw_dir.iterdir()
        if f.suffix.lower() in (".xls", ".xlsx", ".csv")
        and ("现货" in f.name or "观察" in f.name)
    ]
    if not candidates:
        return None
    if data_date:
        date_str = data_date.replace("-", "")
        matched = [f for f in candidates if date_str in f.name]
        if not matched:
            print(f"[错误] 未找到与日期 {date_str} 匹配的现货池文件")
            print(f"  候选: {[f.name for f in candidates]}")
            return None
        return matched[0]
    # 未指定日期才 fallback 第一个（仅手工调用兜底）
    return candidates[0]


def locate_indicators(ind_dir, data_date):
    """v0.3.2：指定 date 但文件不存在时返回 None，不再 fallback 到最新文件。"""
    d = data_date.replace("-", "")
    iso = f"{d[:4]}-{d[4:6]}-{d[6:]}" if len(d) == 8 else data_date
    candidates = [data_date, d, iso]
    result = {}
    for name, pattern in [("indicators", "indicators_{}.parquet"),
                          ("skew", "iv_skew_{}.parquet"),
                          ("term", "iv_term_structure_{}.parquet")]:
        found = None
        for c in candidates:
            p = ind_dir / pattern.format(c)
            if p.exists():
                found = p
                break
        result[name] = found
    return result


def run(raw_dir, indicators_dir, features_dir, data_date, spot_file=None):
    raw_path = Path(raw_dir)
    ind_path = Path(indicators_dir)
    feat_path = Path(features_dir)
    feat_path.mkdir(parents=True, exist_ok=True)

    files = locate_indicators(ind_path, data_date)
    if files["indicators"] is None:
        print(f"[错误] 未找到 indicators_{data_date}.parquet（指定日期不存在，禁止 fallback）")
        print(f"  → 目录: {ind_path}")
        print(f"  → 先跑 02_compute_indicators.py --date {data_date}")
        return 1
    print(f"[输入] indicators: {files['indicators'].name}")

    ind = load_indicators(files["indicators"])
    skew = load_optional_parquet(files["skew"]) if files["skew"] else pd.DataFrame()
    ts = load_optional_parquet(files["term"]) if files["term"] else pd.DataFrame()

    spot_path = find_spot_file(raw_path, spot_file, data_date)
    if spot_path is None:
        print(f"[错误] 未找到与日期 {data_date} 匹配的现货池: {raw_path}")
        return 1
    print(f"[输入] 现货池: {spot_path.name}")

    spot = load_spot_pool(spot_path)
    print(f"[现货] 清洗后 {len(spot)} 行")

    opt_feat = aggregate_option_features(ind, skew, ts)
    print(f"[期权] 标的级 {len(opt_feat)} 行")
    if not opt_feat.empty:
        opt_feat = compute_divergence(opt_feat)
        n_verdict = opt_feat["verdict"].value_counts().to_dict()
        print(f"[背离] 判定分布: {n_verdict}")

    merged = merge_features(spot, opt_feat)

    if not opt_feat.empty:
        b_proxy = compute_b_proxy_features(spot, opt_feat)
        if not b_proxy.empty:
            merged = merged.merge(b_proxy, on="code", how="left")
            n_proxy = int((b_proxy["proxy_n"] > 0).sum())
            n_no = int((b_proxy["proxy_n"] == 0).sum())
            print(f"[代理] B区 {len(b_proxy)} 个，有代理 {n_proxy} 个，无代理 {n_no} 个")

    merged["date"] = data_date
    merged["script_version"] = MODULE_INFO["version"]
    merged["run_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    merged = merged.sort_values(["has_option", "direction_score"], ascending=[False, False])

    today_file = feat_path / f"features_today_{data_date}.parquet"
    merged.to_parquet(today_file, index=False)
    print(f"[OK] 当天特征 -> {today_file}")

    history_file = feat_path / "features_history.parquet"
    n = append_history(merged, history_file)
    hist = pd.read_parquet(history_file)
    n_days = hist["date"].nunique()
    print(f"[OK] 历史特征 {n} 行 / {n_days} 个交易日 -> {history_file}")
    if n_days < 60:
        print(f"[提示] 还需 {60 - n_days} 个交易日才能做验证")
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--raw-dir", default="data/raw")
    parser.add_argument("--indicators-dir", default="data/indicators")
    parser.add_argument("--features-dir", default="data/features")
    parser.add_argument("--spot-file", default=None)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sys.exit(run(args.raw_dir, args.indicators_dir, args.features_dir, args.date, args.spot_file))


if __name__ == "__main__":
    main()
