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

SCRIPT_VERSION = "0.4.16"

# ============ B区代理权重（P4配置单源：settings.json，主观权重，未验证）============
from common.config import load_settings_strict as _load_settings_strict
_P4_CFG = _load_settings_strict()
PROXY_WEIGHTS = _P4_CFG["proxy_weights"]
DEFAULT_PROXY = _P4_CFG["default_proxy"]
NO_PROXY_CODES = set(_P4_CFG["no_proxy_codes"])  # 黄金：商品类，无权益代理

SPOT_COL_ALIASES = {'code': ['代码', '交易代码', 'code'], 'name': ['名称', 'name'], 'close': ['现价', '收盘价', 'close'], 'chg': ['涨幅%', '涨幅', '涨跌幅%'], 'ret5': ['5日涨幅%', '5日涨幅'], 'ret20': ['20日涨幅%', '20日涨幅'], 'ret60': ['60日涨幅%', '60日涨幅'], 'volratio': ['量比'], 'turnover': ['换手%', '换手率%'], 'mainnet': ['主力净比%', '主力净比'], 'amount': ['总金额', '成交额'], 'ma5dist': ['距5日线%', '距5日线'], 'updays': ['连涨天'], 'share': ['份额', '总份额', '流通份额', '基金份额', '最新份额', '总股本(亿)', '总股本', 'share', 'shares'], 'shape_s': ['短期形态'], 'shape_m': ['中期形态'], 'shape_l': ['长期形态']}

ENCODINGS = ["gbk", "gb18030", "utf-8-sig", "utf-8"]

# ============ MODULE_INFO（update_map.py 读取，勿删）============
MODULE_INFO = {
    "name": "03_spot_features.py",
    "version": SCRIPT_VERSION,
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
        "merge_features", "compute_box_features", "append_history",
    ],
    "preserved_features": [
        "A区近远月聚合(near_*/far_*)",
        "A区背离(term_slope_*/divergence_pattern/verdict/far_data_quality)",
        "B区代理传导(proxy_*/PROXY_WEIGHTS配置单源settings.json)",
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
        "PROXY_WEIGHTS是主观权重（settings.json配置单源），报告必须标'未验证'",
        "append_history必须按(date, code)去重，同日重跑不重复",
        "_classify_expiry_bucket按标的分别分near/mid/far，不能全局分",
        "B区代理依赖A区先算完",
        "term_slope_skew与near_skew均为小数口径，阈值0.01=1个IV点，不是1.0（2026-11-09修复）",
        "v0.3.3: find_spot_file 按 data_date 过滤现货池，不一致报错",
        "v0.3.2: locate_indicators 指定date但文件不存在时返回None，禁止fallback最新文件",
        "v0.3.4: 现货池份额列走 load_spot_pool 的 else 分支自动 _safe_float，无需改函数；share 原始值写进 features_history，变化率在 04 算",
        "v0.4.2: proxy_wall_state 三段分档——|score|<0.05整体钉区间、0.05~0.2略偏X(多数仍钉区间)、>=0.2偏X破位；"
        "原<0.2一律钉区间会把515880的-0.10标成钉区间与负分数打架；只改文案不改墙分数值",
        "v0.4.8(E12): proxy_skew/proxy_pcr 按有效观测数判缺失——有观测就输出(含真0)，"
        "全部缺失才记None；原 `if sum != 0 else None` 把加权恰好为0的真实中性观测误记缺失，"
        "下游分位/方向链路因此弃权",
        "v0.4.9(E2): max_pain 认购/认沽损失公式对调修正——call 损失=max(k−Ki,0)、"
        "put 损失=max(Ki−k,0)，旧版两式相反导致最大痛点选错；历史 max_pain 值须重算",
        "v0.4.9(E4): term_near_far 只在同 option_type 内比较近远月 IV（优先 CALL，"
        "不足 2 档用 PUT）；旧版跨 CALL/PUT 首尾相减把类型间天然 IV 差混进期限差；"
        "旧格式无类型列时退回旧行为",
        "v0.4.9(E16): gex_std 名义金额的 contract_multiplier 缺失或非正直接报错——"
        "fillna(1) 会让名义金额低估约万倍、gex_std 虚高万倍",
        "v0.4.10(P4): PROXY_WEIGHTS/DEFAULT_PROXY/NO_PROXY_CODES 改从 settings.json "
        "严格加载（配置单源），不再硬编码；坏配置在导入期即抛 ConfigError 阻断，"
        "权重数值与原硬编码完全一致，仅来源归一",
        "v0.4.11(P5/N1): 新增 compute_box_features 箱体识别（仅close,W=20）——"
        "band≤8%且|20日净涨幅|≤0.4×band且上下沿各≥2次贴沿判箱体；box_days连续天数；"
        "幅度预测=band，寿命预测仅历史完结箱体≥3段取中位数否则None；"
        "<20天全None标样本不足、20-59天置信低(冷启动)、≥60天正常；"
        "用截至前一日历史算箱体避免当日自我参照；只增box_*列失败不阻断",
        "v0.4.12(P6/N5): compute_proxy_conduction 新增 proxy_weight_coverage"
        "（有数据代理权重和÷配置权重总和）；覆盖率<1时 proxy_confidence 追加"
        "「降置信:权重覆盖X%」标注；无可用代理记0.0、商品类无权益代理记None；"
        "黄金 NO_PROXY_CODES 明示维持不变",
        "v0.4.13(接线1): 新增成交量PCR观测列 {near/mid/far}_pcr_vol/last_pcr_vol/"
        "all_pcr_vol/pcr_vol/proxy_pcr_vol（put成交量÷call成交量，call量≤0→NaN）；"
        "volume 列缺失（旧产物/测试fixture）时全部置NaN不阻断；"
        "仅观测+分位+报告展示，不进方向投票/信号判定/回归控制变量/机制标签；"
        "proxy_pcr_vol 沿用 E12 口径：有有效观测就输出(含真0)，全缺失才None",
        "v0.4.16(F-B): skew_near 恒空修复——02 落盘 _expire_date 是短横线 isoformat"
        "('2026-12-23')，iv_skew.expire_date 是紧凑串('20261223')，"
        "aggregate_option_features 里直接 == 比对永不命中→skew_near 恒 NaN；"
        "现两侧 replace('-','') 归一后 join。连带 term_near_far(F-A, 见 02 v0.3.9)"
        "两列本是分位特征 04 PCT_FEATURES 成员，恒空＝两个情绪分位维度长期无输入",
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
    """最大痛点：让全部期权买方到期总损失最小的结算价 k。

    v0.4.9(E2) 修正认购/认沽损失公式对调：
    - 认购(Ki)在结算价 k 的内在价值 = max(k - Ki, 0)（k 高于行权价才值钱）；
    - 认沽(Ki)在结算价 k 的内在价值 = max(Ki - k, 0)（k 低于行权价才值钱）。
    旧版两式恰好写反（call 用 Ki-k、put 用 k-Ki），把实值方向整个颠倒，
    选出的"痛点"系统性偏向错误一侧。修正后与业界 max pain 定义一致。
    """
    if g.empty or "strike_price" not in g.columns:
        return np.nan
    strikes = sorted(g["strike_price"].dropna().unique())
    if not strikes:
        return np.nan
    call = g[g["option_type_norm"] == "CALL"]
    put = g[g["option_type_norm"] == "PUT"]
    best_k, best_pain = np.nan, float("inf")
    for k in strikes:
        c_loss = float(((k - call["strike_price"]).clip(lower=0) * call["oi"]).sum())
        p_loss = float(((put["strike_price"] - k).clip(lower=0) * put["oi"]).sum())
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

def _filter_iv_sentinels(sub: pd.DataFrame) -> pd.DataFrame:
    """过滤 IV 反解边界哨兵值（0.0001 下界 / 3.0 上界）。

    v0.4.14 新增：到期日附近 IV 反解常产出极端哨兵值，简单算术平均会被
    严重拉偏（实测 20261223 510500 near 桶平值 IV 被两个 0.0001 从 0.15
    拉到 0.075）。本函数在聚合前剔除这些非真实定价的合约行。

    阈值选取：0.0001 是数据源最小精度哨兵；3.0（年化 300%）超出 ETF 期权
    合理波动率上界，属反解失败残值。
    """
    if sub.empty or "iv" not in sub.columns:
        return sub
    mask = (sub["iv"] > 0.0002) & (sub["iv"] < 2.999)
    return sub[mask]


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

    # 成交量PCR（接线1）：volume 缺失（旧产物/测试fixture）时整列置NaN，不阻断。
    # 仅观测特征，不进方向投票/信号判定/回归控制变量。
    has_vol = "volume" in ind.columns
    if has_vol:
        ind["_vol"] = pd.to_numeric(ind["volume"], errors="coerce").fillna(0.0)
    else:
        ind["_vol"] = np.nan

    rows = []
    for code, g in ind.groupby("underlying_code"):
        spot_series = g["spot_price"].dropna()
        spot = float(spot_series.iloc[0]) if not spot_series.empty else np.nan
        row = {"code": code}

        for bucket in ["near", "mid", "far"]:
            sub = g[g["expiry_bucket"] == bucket]
            if sub.empty:
                continue
            # v0.4.14: 到期日闸——near 桶 dte < 0.005（约 1.8 天）时
            # IV 反解崩溃，整体跳过该桶，避免污染下游分位与状态判定。
            # far/mid 不受影响（dte 远大于阈值）。
            if bucket == "near" and "dte" in sub.columns:
                median_dte = float(sub["dte"].median()) if not sub["dte"].empty else 1.0
                if median_dte < 0.005:
                    row["near_expiry_skip"] = True
                    continue
            # v0.4.14: 过滤 IV 哨兵值后再聚合，防止 0.0001/3.0 拉偏均值。
            sub_clean = _filter_iv_sentinels(sub)
            atm = sub_clean[sub_clean["moneyness_bucket"] == "atm"]
            row[f"{bucket}_atm_iv"] = float(atm["iv"].mean()) if not atm.empty else np.nan
            otm_put = sub_clean[(sub_clean["moneyness_bucket"].isin(["otm5", "otm10"])) & (sub_clean["option_type_norm"] == "PUT")]
            otm_call = sub_clean[(sub_clean["moneyness_bucket"].isin(["otm5", "otm10"])) & (sub_clean["option_type_norm"] == "CALL")]
            row[f"{bucket}_otm_put_iv"] = float(otm_put["iv"].mean()) if not otm_put.empty else np.nan
            row[f"{bucket}_otm_call_iv"] = float(otm_call["iv"].mean()) if not otm_call.empty else np.nan
            if pd.notna(row[f"{bucket}_otm_put_iv"]) and pd.notna(row[f"{bucket}_otm_call_iv"]):
                row[f"{bucket}_skew"] = row[f"{bucket}_otm_put_iv"] - row[f"{bucket}_otm_call_iv"]
            else:
                row[f"{bucket}_skew"] = np.nan
            put_oi = float(sub[sub["option_type_norm"] == "PUT"]["oi"].sum())
            call_oi = float(sub[sub["option_type_norm"] == "CALL"]["oi"].sum())
            row[f"{bucket}_pcr"] = put_oi / call_oi if call_oi > 0 else np.nan
            put_vol = float(sub[sub["option_type_norm"] == "PUT"]["_vol"].sum())
            call_vol = float(sub[sub["option_type_norm"] == "CALL"]["_vol"].sum())
            row[f"{bucket}_pcr_vol"] = put_vol / call_vol if (has_vol and call_vol > 0) else np.nan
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
            l_put_vol = float(last_sub[last_sub["option_type_norm"] == "PUT"]["_vol"].sum())
            l_call_vol = float(last_sub[last_sub["option_type_norm"] == "CALL"]["_vol"].sum())
            row["last_pcr_vol"] = l_put_vol / l_call_vol if (has_vol and l_call_vol > 0) else np.nan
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
        all_put_vol = float(g[g["option_type_norm"] == "PUT"]["_vol"].sum())
        all_call_vol = float(g[g["option_type_norm"] == "CALL"]["_vol"].sum())
        row["all_pcr_vol"] = all_put_vol / all_call_vol if (has_vol and all_call_vol > 0) else np.nan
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
        near_put_vol = float(near_sub[near_sub["option_type_norm"] == "PUT"]["_vol"].sum())
        near_call_vol = float(near_sub[near_sub["option_type_norm"] == "CALL"]["_vol"].sum())
        row["pcr_vol"] = near_put_vol / near_call_vol if (has_vol and near_call_vol > 0) else np.nan
        put_wall, dist_put = _wall_oi(near_sub, "PUT", spot)
        call_wall, dist_call = _wall_oi(near_sub, "CALL", spot)
        row["put_wall_oi"] = put_wall
        row["call_wall_oi"] = call_wall
        row["dist_put_pct"] = dist_put
        row["dist_call_pct"] = dist_call
        row["wall_state"] = _wall_state(spot, put_wall, call_wall)
        row["gex_raw_sum"] = float(g["gex_raw"].sum()) if "gex_raw" in g.columns else np.nan
        row["gex_weighted_sum"] = float(g["gex"].sum()) if "gex" in g.columns else np.nan
        # v0.4.9(E16): 乘数缺失/非正禁止用 1 顶替（真实乘数=10000，
        # fillna(1) 会让名义金额低估约万倍、gex_std 虚高万倍），直接报错阻断。
        _mult = pd.to_numeric(g["contract_multiplier"], errors="coerce")
        if (_mult.isna() | (_mult <= 0)).any():
            raise ValueError(
                f"标的 {code} 存在 contract_multiplier 缺失或非正的行（E16 阻断）。"
                "禁止用 1 顶替乘数，请补齐采集数据后重跑。")
        notional = float((g["oi"].fillna(0) * _mult * spot).sum())
        row["gex_std"] = row["gex_weighted_sum"] / notional if notional > 0 else np.nan
        row["max_pain"] = _max_pain(g)
        row["has_option"] = 1

        sk = np.nan
        if not skew.empty:
            exps = sorted(g["_expire_date"].dropna().astype(str).unique())
            if exps:
                # v0.4.16(F-B): expire_date 格式失配修复。02 落盘的 _expire_date
                # 是短横线 isoformat('2026-12-23')，而 iv_skew 的 expire_date 是
                # 紧凑串('20261223')，直接 == 比对永不命中 → skew_near 恒空。
                # 现两侧统一去掉短横线归一后再 join（只影响本列，不动其它逻辑）。
                _norm = lambda v: str(v).replace("-", "")
                s = skew[(skew["underlying_code"] == code) &
                         (skew["expire_date"].map(_norm) == _norm(exps[0]))]
                if not s.empty:
                    sk = float(s.iloc[0]["iv_skew"])
        row["skew_near"] = sk
        tm = np.nan
        if not ts.empty:
            t = ts[ts["underlying_code"] == code]
            # v0.4.9(E4): ts 每行带 option_type（02 按标的×类型分组产出）。
            # 旧版不筛类型直接首尾相减，可能拿 CALL 近月减 PUT 远月，
            # 把认购/认沽天然 IV 差混进期限差。现仅同类型内比较；
            # 优先 CALL，无 CALL 用 PUT；旧格式无类型列时退回旧行为（向后兼容）。
            if "option_type" in t.columns:
                tc = t[t["option_type"] == "CALL"].sort_values("dte")
                tp = t[t["option_type"] == "PUT"].sort_values("dte")
                t = tc if len(tc) >= 2 else tp
            else:
                t = t.sort_values("dte")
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
            "proxy_skew": None, "proxy_pcr": None, "proxy_pcr_vol": None,
            "proxy_strength": "—", "proxy_direction": "无代理(不适用)",
            "proxy_confidence": "不适用",
            "proxy_weight_coverage": 0.0,
        }

    total_w = sum(w for w, _, _ in items)
    gamma_score = 0.0
    wall_score = 0.0
    skew_sum = 0.0
    pcr_sum = 0.0
    # E12 修复（v0.4.8）：记录有效观测数，区分"真 0"与"全缺失"。
    # 原输出 `if skew_sum != 0 else None` 把加权恰好为 0（各代理 skew 全 0
    # 或正负相消）误记为缺失，下游分位/方向链路把真实中性观测当无数据弃权。
    skew_n = 0
    pcr_n = 0
    # 接线1：成交量PCR加权累计（与 pcr 同口径，E12 有效观测数判缺失）
    pcr_vol_sum = 0.0
    pcr_vol_n = 0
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
            skew_n += 1
        pc = f.get("near_pcr")
        if pd.notna(pc):
            pcr_sum += wn * pc
            pcr_n += 1
        pcv = f.get("near_pcr_vol")
        if pd.notna(pcv):
            pcr_vol_sum += wn * pcv
            pcr_vol_n += 1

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

    # v0.4.2: 三段分档。原 |score|<0.2 一律"整体钉区间"，
    # 但 515880 实测 score=-0.10（10%权重代理破墙）被标钉区间，
    # 文字与负分数打架。现 0.05~0.2 改标"略偏X(多数仍钉区间)"，
    # 既承认加权偏移、又说明多数代理仍钉区间，文字与分数一致。
    if abs(wall_score) < 0.05:
        wtxt = "整体钉区间"
    elif abs(wall_score) < 0.2:
        _side = "上" if wall_score > 0 else "下"
        wtxt = f"略偏{_side}方(多数仍钉区间)({wall_score:+.2f})"
    elif wall_score > 0:
        wtxt = f"偏上方破位({wall_score:+.2f})"
    else:
        wtxt = f"偏下方破位({wall_score:+.2f})"

    n = len(items)
    confidence = ("间接传导·置信度低(多代理加权)" if n >= 2 else "仅1个代理·置信度最低")
    strength = "强" if n >= 2 else "弱"

    # N5（P6）：权重覆盖率 = 有数据的代理权重和 ÷ 配置权重总和。
    # 权重和 <1（部分代理缺数据被跳过）时降置信标注，让读者知道
    # 加权结论只代表部分代理，不是完整配置。覆盖率本身落列可核对。
    configured_w = sum(weights.values())
    coverage = (total_w / configured_w) if configured_w > 0 else 0.0
    if coverage < 1.0:
        confidence += f"｜降置信:权重覆盖{coverage:.0%}(配置{configured_w:.2f}/可用{total_w:.2f})"

    return {
        "proxy_n": n,
        "proxy_weights": " ".join(detail),
        "proxy_gamma_score": round(gamma_score, 3),
        "proxy_gamma_env": genv,
        "proxy_wall_score": round(wall_score, 3),
        "proxy_wall_state": wtxt,
        # E12：有有效观测就输出（含真 0），全部缺失才记 None
        "proxy_skew": round(skew_sum, 3) if skew_n > 0 else None,
        "proxy_pcr": round(pcr_sum, 3) if pcr_n > 0 else None,
        "proxy_pcr_vol": round(pcr_vol_sum, 3) if pcr_vol_n > 0 else None,
        "proxy_strength": strength,
        "proxy_direction": direction,
        "proxy_confidence": confidence,
        "proxy_weight_coverage": round(coverage, 3),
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
            "near_pcr_vol": r.get("near_pcr_vol"),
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
                "proxy_skew": None, "proxy_pcr": None, "proxy_pcr_vol": None,
                "proxy_strength": "—", "proxy_direction": "无期权代理(不适用)",
                "proxy_confidence": "不适用",
                "proxy_weight_coverage": None,
            })
            continue
        weights = PROXY_WEIGHTS.get(code, DEFAULT_PROXY)
        result = compute_proxy_conduction(weights, a_dict)
        result["code"] = code
        rows.append(result)

    return pd.DataFrame(rows)


_VOTE_FIELDS = ("ret20", "ret5", "mainnet", "ma5dist", "updays")


def _vote(v):
    """单项投票：>0 记 +1，<0 记 -1，恰好持平记 0，**缺失返回 None（不投票）**。

    v0.3.6：原实现 `1 if v>0 else -1` 把持平和缺失都判成看空，
    导致 ret5=0 的标的白拿一张空头票（如 159516 被打到 -5）。
    v0.3.7（真实性原则 2026-11-29）：缺失不再记 0 中性票——"不知道"
    不等于"中性"，记 0 会稀释真实信号并让全缺失标的显得"方向中性"。
    缺失项整票弃权，由 direction_score 按有效票数归一。
    """
    if v is None:
        return None
    try:
        f = float(v)
    except Exception:
        return None
    if pd.isna(f):
        return None
    if f > 0:
        return 1
    if f < 0:
        return -1
    return 0


def direction_score(row):
    """按有效票计算方向分；全缺失返回 ("数据不足", None)。

    返回 (tag, score)。score 为有效票之和；n_valid 由 direction_n_valid 给出。
    """
    votes = [_vote(row.get(k)) for k in _VOTE_FIELDS]
    valid = [v for v in votes if v is not None]
    if not valid:
        return "数据不足", None
    s = sum(valid)
    # 阈值沿用原口径（不按票数放大），缺失只体现在 n_valid 与全缺失分支，
    # 避免"缺数据的标的因少一票反而更容易被判偏强"。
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


def direction_n_valid(row) -> int:
    """有效投票项数（0~5），供报告标注「有效票 N/5」。"""
    return sum(1 for k in _VOTE_FIELDS if _vote(row.get(k)) is not None)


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
    # 全缺失时为 None → 落成 NaN，报告渲染「—」而非伪造 0 分
    merged["direction_score"] = [t[1] for t in tags]
    # v0.3.7: 有效票数（0~5），供报告标注「有效票 N/5」，让读者知道分有多可信
    merged["direction_n_valid"] = merged.apply(direction_n_valid, axis=1)
    return merged


def attach_margin_columns(merged: pd.DataFrame, data_date: str) -> pd.DataFrame:
    """把两融客观指标并入特征表，使其进入 features_history 长表。

    动机（2026-11-23）：两融原先只落在 structure_{date}.parquet 按日快照里，
    从未进历史长表 → 04 拿不到历史序列算不了分位、05 拿不到面板做不了检验、
    07 也就无从追踪其命中率。根因是「没入库」而非「顺序靠后」。

    非破坏保证：
    - **只增列不改列**：新增 margin_* 列，现有任何列一个字节都不动；
    - 下游 04/05/07 对不存在的列一律自动跳过，故本函数失败也不影响主流程；
    - 两融缺文件/未披露时留 NaN，不填充、不反推（诚实降级）；
    - 口径复用 common.margin_data.compute_margin_metrics（按全局交易日历
      对齐后位移，避免深市晚披露导致「5日」窗口静默错位）。
    """
    try:
        from common.margin_data import load_margin_panel, compute_margin_metrics
        panel = compute_margin_metrics(load_margin_panel())
        if panel.empty:
            print("[两融] 无可用面板，margin_* 列留空（不阻断）")
            return merged
        cols = [c for c in ("margin_balance", "margin_buy", "margin_repay",
                            "margin_deleverage_5d", "margin_repay_buy_ratio",
                            "margin_source")
                if c in panel.columns]
        sub = panel[panel["date"] == str(data_date)][["code"] + cols].copy()
        if sub.empty:
            print(f"[两融] {data_date} 无数据（可能尚未披露），margin_* 列留空")
            return merged
        sub["code"] = sub["code"].astype(str)
        out = merged.copy()
        out["code"] = out["code"].astype(str)
        # 只补新列：若已存在同名列（重跑）先丢弃再合并，避免 _x/_y 后缀
        out = out.drop(columns=[c for c in cols if c in out.columns], errors="ignore")
        out = out.merge(sub, on="code", how="left")
        n_ok = int(out["margin_deleverage_5d"].notna().sum()) if "margin_deleverage_5d" in out.columns else 0
        print(f"[两融] 已并入历史特征：{len(sub)} 个标的有明细，{n_ok} 个可算5日变化率")
        return out
    except Exception as e:
        print(f"[提示] 两融列并入失败（不影响期权与现货）: {type(e).__name__}: {e}")
        return merged


def compute_box_features(history: pd.DataFrame, today_codes, data_date: str) -> pd.DataFrame:
    """N1（P5）：现货价格箱体识别 + 震荡幅度/持续时间预测（仅用 close，W=20）。

    业务定位：对「无期权结构的现货」也能给出震荡区间判断——用最近20个交易日
    的高低点界定箱体，预测后续震荡幅度（band）与可能持续时长（历史完结箱体中位数）。

    箱体判定（三条件同时成立，逐日滚动）：
    - band = (20日max − 20日min) / ((max+min)/2) × 100 ≤ 8%（区间够窄）；
    - |20日净涨幅| ≤ 0.4×band（没有单边趋势，净位移小于区间四成）；
    - 距上沿≤15%带宽、距下沿≤15%带宽的收盘各≥2次（上下沿都被反复测试）。

    门槛与置信（用户定案：20天起算）：
    - 历史<20天：全列 None / box_state="样本不足"，不伪造区间；
    - 20–59天：box_conf="低(冷启动)"；≥60天：box_conf="正常"。

    预测：
    - box_amp_pred = 当前 band（震荡幅度预测，%）；
    - box_life_pred = 历史「完结箱体」持续天数中位数（仅≥3段才给，否则 None）；
      完结箱体 = 一段连续 is_box=True 且其后出现 is_box=False（已破箱）。
    - box_days = 截至当日连续满足箱体的天数（0 表示当日非箱体）。

    非破坏保证：只增 box_* 列，现有任何列一个字节不动；history 缺 close 或
    为空时返回空表，run() 自动跳过。box_conf 按全局历史天数计（与 04/05 冷启动
    口径一致），非按单标的。
    """
    codes = [str(c) for c in today_codes]
    out = pd.DataFrame({"code": codes})
    out["box_state"] = "样本不足"
    for c in ("box_band_pct", "box_days", "box_amp_pred", "box_life_pred"):
        out[c] = np.nan
    out["box_conf"] = "样本不足"
    if history is None or history.empty or "close" not in history.columns:
        return out
    hist = history.copy()
    hist["code"] = hist["code"].astype(str)
    hist["date"] = hist["date"].astype(str)
    n_days_global = int(hist["date"].nunique())
    if n_days_global < 20:
        return out  # 全列保持样本不足
    conf = "正常" if n_days_global >= 60 else "低(冷启动)"
    W = 20
    rows = {}
    for code in codes:
        g = hist[hist["code"] == code].sort_values("date")
        c = pd.to_numeric(g["close"], errors="coerce").values.astype(float)
        n = len(c)
        if n < W:
            rows[code] = {"box_state": "样本不足", "box_conf": "样本不足"}
            continue
        s = pd.Series(c)
        hi = s.rolling(W, min_periods=W).max()
        lo = s.rolling(W, min_periods=W).min()
        mid = (hi + lo) / 2.0
        band = (hi - lo) / mid.replace(0, np.nan) * 100.0
        net = (s / s.shift(W - 1) - 1.0).abs() * 100.0
        bw = hi - lo
        near_hi = (hi - s) <= 0.15 * bw
        near_lo = (s - lo) <= 0.15 * bw
        cnt_hi = near_hi.rolling(W, min_periods=W).sum()
        cnt_lo = near_lo.rolling(W, min_periods=W).sum()
        is_box = ((band <= 8.0) & (net <= 0.4 * band)
                  & (cnt_hi >= 2) & (cnt_lo >= 2)).fillna(False).values
        # 连续满足天数（截至每日）
        streak = np.zeros(n, dtype=int)
        run_len = 0
        for i in range(n):
            run_len = run_len + 1 if is_box[i] else 0
            streak[i] = run_len
        # 历史完结箱体段长（is_box=True 连续段且其后有 False）
        completed = []
        i = 0
        while i < n:
            if is_box[i]:
                j = i
                while j < n and is_box[j]:
                    j += 1
                if j < n:  # 段后出现非箱体 → 已完结
                    completed.append(j - i)
                i = j
            else:
                i += 1
        life_pred = float(np.median(completed)) if len(completed) >= 3 else np.nan
        last = n - 1
        if bool(is_box[last]):
            state = "箱体"
            band_val = float(band.iloc[last])
            days_val = int(streak[last])
            amp_val = band_val
        else:
            state = "非箱体"
            band_val = float(band.iloc[last]) if pd.notna(band.iloc[last]) else np.nan
            days_val = 0
            amp_val = np.nan
        rows[code] = {
            "box_state": state, "box_band_pct": band_val, "box_days": days_val,
            "box_amp_pred": amp_val, "box_life_pred": life_pred, "box_conf": conf,
        }
    for col in ("box_state", "box_band_pct", "box_days", "box_amp_pred", "box_life_pred", "box_conf"):
        out[col] = out["code"].map(lambda cc: rows.get(cc, {}).get(col, np.nan if col != "box_state" else "样本不足"))
    return out


def append_history(today, history_path):
    history_path.parent.mkdir(parents=True, exist_ok=True)
    if history_path.exists():
        hist = pd.read_parquet(history_path)
        # v0.3.9: 落列前两道校验（技术债 #6 机制化）。
        # 用 find_collisions（查询式，返回名单）而非 check_new_columns（守卫式，抛异常）：
        # 历史主表被 04/05/05b/06/07 全链依赖，撞名中断写入的代价高于一次告警，
        # 故此处**只告警不阻断**。若要"撞名即失败"请用 check_new_columns（见单测）。
        #   ① 撞名：本次新增列与历史列同名 → parquet 同名列会被静默顶掉；
        #   ② 未知前缀：新增列带全新前缀 → 提示同步更新 columns.FEATURE_PREFIXES。
        try:
            from common.columns import find_collisions, unknown_prefix_columns
            _new_cols = [c for c in today.columns if c not in hist.columns]
            _hits = find_collisions(hist.columns, _new_cols)
            if _hits:
                print(f"[警告] 新增列与历史列撞名（可能静默覆盖）: {_hits}")
            _unk = unknown_prefix_columns(_new_cols)
            if _unk:
                print(f"[提示] 新增列出现未知前缀（请更新 columns.FEATURE_PREFIXES）: {_unk}")
        except Exception as e:
            print(f"[提示] 列名校验未执行（不影响写入）: {type(e).__name__}: {e}")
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

    # v0.4.4: 透传 02 落下的利率标注（rf_label/rf_used），使历史表逐日记录
    # 该日 GEX 实际用的是真实验证利率还是估算利率，供评分卡真实性统计。
    for _c in ("rf_label", "rf_used"):
        if _c in ind.columns:
            _v = ind[_c].dropna()
            merged[_c] = _v.iloc[0] if len(_v) else ("estimated" if _c == "rf_label" else np.nan)
        else:
            merged[_c] = "estimated" if _c == "rf_label" else np.nan

    if not opt_feat.empty:
        b_proxy = compute_b_proxy_features(spot, opt_feat)
        if not b_proxy.empty:
            merged = merged.merge(b_proxy, on="code", how="left")
            n_proxy = int((b_proxy["proxy_n"] > 0).sum())
            n_no = int((b_proxy["proxy_n"] == 0).sum())
            print(f"[代理] B区 {len(b_proxy)} 个，有代理 {n_proxy} 个，无代理 {n_no} 个")

    # v0.4.3: 两融客观指标并入历史长表（只增列，失败不阻断）。
    # 目的是让 04 分位 / 05 检验 / 07 命中率从今日起就开始积累两融样本，
    # 不必等 60 天后才补建管道（那时前面的历史已永久缺失）。
    merged = attach_margin_columns(merged, data_date)

    # N1(P5): 现货箱体识别 + 幅度/时长预测（仅 close，W=20，只增 box_* 列）。
    # 用截至前一日的历史算箱体，避免当日收盘自我参照；失败不阻断主流程。
    try:
        history_file = feat_path / "features_history.parquet"
        hist_for_box = pd.read_parquet(history_file) if history_file.exists() else pd.DataFrame()
        box = compute_box_features(hist_for_box, merged["code"].tolist(), data_date)
        if not box.empty:
            merged = merged.merge(box, on="code", how="left")
            n_box = int((merged["box_state"] == "箱体").sum())
            n_insuf = int((merged["box_state"] == "样本不足").sum())
            print(f"[箱体] {len(box)} 个标的：箱体 {n_box} 个，样本不足 {n_insuf} 个")
    except Exception as e:
        print(f"[提示] 箱体列并入失败（不影响期权与现货）: {type(e).__name__}: {e}")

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
