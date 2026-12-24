"""04c_long_history_pcr.py

职责：
- 读长历史（11 年）合约级原始三表，重建 **PCR 水平值日度序列**：
    data/long_history/external/qqday/{sh,sz}/*qq_history.parquet   合约日度行情
    data/long_history/external/history/contract_map_{sh,sz}.parquet 合约静态映射
- 对每个 code 的 10 个 PCR 水平值算**长窗历史分位**
  （252 / 504 / 全历史三档，PIT 滚动，不含未来值）；
- 输出四份产物到 data/features/：
    pcr_long_history_levels.parquet   水平值日度序列（★新增核心资产）
    pcr_long_history_pct.parquet      全序列长窗分位（供审计与回溯）
    pcr_long_history_current.parquet  当前快照长表（code × feature）
    pcr_long_history_state.json       幂等签名与披露记账

为什么要这个脚本（批4-A 的全部价值所在）：
- 短历史 features_history 只有 34 个交易日，near_pcr 非空率仅 21.05%，
  04_percentile 的分位在这个样本量上**结构性算不出来**。
- 长历史重建后每个标的有 777~2602 个 near_pcr 有效观测（11 年），
  「当前 PCR 处在该标的 11 年分布的什么位置」第一次可算。
- 实测坐实长窗与短窗不可互换：同一当前值，长历史 2883 日分位 vs 短历史
  34 日分位最大相差 **-84.2pp**（159901：5.8 vs 90.0）。

口径来源（逐字对齐，不另写；验证脚本 工作区/_verify_pcr_rebuild.py 已坐实
重建侧 near_pcr 与短历史 features_history 在两者同时非空的 160 行里逐位相等）：
- 03_spot_features.py:385-387  {bucket}_pcr = put_oi/call_oi if call_oi>0 else NaN
                               （**全 moneyness 汇总，不过滤 ATM**）
- 03_spot_features.py:388-390  {bucket}_pcr_vol = put_vol/call_vol
- 03_spot_features.py:429-434  all_pcr / all_pcr_vol（全到期汇总）
- 03_spot_features.py:444-449  pcr_oi / pcr_vol（near 桶，**闸外恒算**）
- 03_spot_features.py:264-295  _classify_expiry_bucket：exps[0]=near,
                               exps[1]=far, exps[2:]=mid
- 03_spot_features.py:368-372  near 桶到期日闸：median(dte)<0.005 → 整桶跳过
- 03_spot_features.py:349-353  _vol = to_numeric(volume).fillna(0.0)
- 03_spot_features.py:512      term_slope_pcr = near_pcr - far_pcr
- 02_compute_indicators.py:198-201  dte = max((expire-val).days/365, 1e-6)
- 02_compute_indicators.py:29-30    CALENDAR_DAYS_PER_YEAR = 365

★到期日闸为什么必须施加（实测坐实）：短历史中 near_pcr 与 pcr_oi 在同时非空的
  160 行里逐位相等；另有 22 行 near_pcr=NaN 而 pcr_oi 有值，纯由该闸造成。
  判定层消费的正是 near_pcr（06r:151 pairs），故长历史重建必须同样施加此闸，
  否则两套分位不可比。重建侧闸触发率实测 12.1%。

不做（边界）：
- 不写 long_history/ 下任何文件（只读资产，产物落 data/features/）；
- 不写 features_history.parquet（短历史产物，属日链）；
- 不改 iv_history_rules.json（判据 sealed，hash dd32dea4…）；
- 不做任何**跨源混算**：本脚本只产出长历史源自身的干净资产。生产源（通达信
  xls）与本脚本输入源（外部 qqday）的 oi 有 1.12% 平均绝对相对偏差（vol 100%
  一致），跨源喂入判定层会翻转 30/70 投票 2.6%（4/154）；该代价由 C 阶段
  06r 集中披露，不在本脚本内混算；
- 不进 run_backfill.SCRIPT_ORDER（长历史是冻结快照，与补跑日期无关）；
- 不把分位喂进 common/option_direction 投票链（接入判定须用户另行批准）。

★命名 04c_ 会被 run_all.discover_scripts 的 glob "[0-9][0-9]*_*.py"
  自动纳入日链，故本脚本必须吃下 --date 参数并幂等秒退。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_VERSION = "0.1.0"

# ---- 10 个 PCR 水平值列（重建产物，命名与 03_spot_features 输出列一致）----
PCR_LEVELS: List[str] = [
    "near_pcr",         # ★判定层消费列（06r:151 pairs）
    "near_pcr_vol",
    "far_pcr",
    "far_pcr_vol",
    "mid_pcr",
    "all_pcr",
    "all_pcr_vol",
    "pcr_oi",           # near 桶闸外恒算，与 near_pcr 同式但独立赋值
    "pcr_vol",          # 同上
    "term_slope_pcr",   # = near_pcr - far_pcr（03:512）
]

# 长窗档位，与 04b 同口径（252 = 04 的 MAIN_WINDOW 长度；504 ≈ 两年）
LH_WINDOWS: List[int] = [252, 504]
LH_MIN_SAMPLE = 60          # 与 04 的 MIN_SAMPLE 同语义：不足则标 cold_start
LH_MIN_VALID = 10           # 与 04 的 _pct_of 硬门槛一致

# ---- 口径常量（逐字来自生产脚本，勿改）----
DTE_GATE = 0.005            # 03:370 near 桶到期日闸阈值
CAL_DAYS = 365.0            # 02:30 CALENDAR_DAYS_PER_YEAR
DTE_FLOOR = 1e-6            # 02:200 clip(lower=1e-6)

# ---- 目标 6 标的（对齐 iv_term_long_by_code.parquet）----
# ★须过滤掉 588080 / 159919 / 159922：588080≠588000、159919≠159915，
#   是不同标的，混入会污染分桶（到期日排序被别的标的的合约干扰）。
CODES6: List[str] = ["510050", "510300", "510500", "159901", "159915", "588000"]

# ---- 输入（长历史只读资产，均在 long_history/ 下）----
QQDAY_REL: List[Tuple[str, ...]] = [
    ("external", "qqday", "sh", "shqq_history.parquet"),
    ("external", "qqday", "sz", "szqq_history.parquet"),
]
CMAP_REL: List[Tuple[str, ...]] = [
    ("external", "history", "contract_map_sh.parquet"),
    ("external", "history", "contract_map_sz.parquet"),
]
RULES_REL = ("config", "iv_history_rules.json")

OUT_LEVELS_NAME = "pcr_long_history_levels.parquet"
OUT_FULL_NAME = "pcr_long_history_pct.parquet"
OUT_CURRENT_NAME = "pcr_long_history_current.parquet"
STATE_NAME = "pcr_long_history_state.json"

# ============ MODULE_INFO（update_map.py 读取，勿删）============
MODULE_INFO = {
    "name": "04c_long_history_pcr.py",
    "version": SCRIPT_VERSION,
    "inputs": [
        "data/long_history/external/qqday/sh/shqq_history.parquet",
        "data/long_history/external/qqday/sz/szqq_history.parquet",
        "data/long_history/external/history/contract_map_sh.parquet",
        "data/long_history/external/history/contract_map_sz.parquet",
        "data/long_history/config/iv_history_rules.json",
    ],
    "outputs": [
        "data/features/pcr_long_history_levels.parquet",
        "data/features/pcr_long_history_pct.parquet",
        "data/features/pcr_long_history_current.parquet",
        "data/features/pcr_long_history_state.json",
    ],
    "key_functions": [
        "build_join", "aggregate_levels", "compute_for_code",
        "_rolling_pct", "_pct_of", "build_current", "resolve_asof", "run",
    ],
    "known_pitfalls": [
        "长历史是**冻结快照**：末日 20261223 落后于日链 data_date（实测滞后 "
        "1 天、无同日重叠），current 快照按 (code, feature) 各自回退到最近"
        "非 NaN 日，不同特征的 asof_date 可能不同，不可当成同一天读",
        "★**跨源偏差**：本脚本输入源（外部 qqday）与生产源（通达信 xls）的 "
        "oi 平均绝对相对偏差 1.12%（vol 100% 一致，偏差仅集中 6 个交易日、"
        "归因下载快照时点不同）。把生产当前值喂进本脚本的长历史分布，30/70 "
        "投票有 2.6%(4/154) 概率翻转（far_pcr 仅 0.6%）。本脚本不做跨源混算，"
        "该代价须在消费端（06r）如实披露",
        "near 桶必须施加到期日闸（median dte<0.005 → 整桶 NaN），否则与短历史 "
        "near_pcr 口径不可比：短历史有 22 行 near_pcr=NaN 而 pcr_oi 有值，"
        "纯由此闸造成；重建侧闸触发率 12.1%",
        "option_type 在 contract_map 里是 'C'/'P'，与生产侧 indicators 的 "
        "option_type_norm（'CALL'/'PUT'）**字面不同**，join 后直接用 C/P，"
        "不要按生产侧字面过滤（否则全表零命中）",
        "qqday 的 date 是 int64、contract_map 的 expire_date 是 8 位字符串，"
        "两列类型不同；输出统一 astype(str) 后再比较，避免 int/str 混比恒 False",
        "分位列后缀 _lpct_* 与短历史 04 的 _pct_* 严格区分：长窗(252/504/全) "
        "与短窗(20) 口径已实测证伪不可互换（同一当前值最大相差 -84.2pp），"
        "禁止互相替代或混用",
        "common/option_direction.compute_percentile_by_code 内有 "
        "hist.iloc[-window:]（ROLL_WINDOW=20）截断，把 11 年原始值喂进去算出"
        "的仍是『最近 20 天位置』。消费端必须直接读本脚本产出的 _lpct_* 列",
        "本产物**不进** common/option_direction 投票链、**不写入** "
        "run_backfill.SCRIPT_ORDER；接入判定层须用户另行批准",
        "恒 exit 0：输入缺失或异常都只披露不阻断日链，异常摘要写入 state 的 "
        "last_error 供事后审计",
        "幂等签名含 SCRIPT_VERSION + 口径常量 + data_date + 五个输入文件的 "
        "SHA256（qqday 两表合计约 21MB、contract_map 两表约 2MB，签名耗时 "
        "亚秒级），任一变化即重算；未变则跳过写盘，保证二跑零漂移",
        "lvalid_* 列是该窗口内**非空值个数**，不等于窗口长度（near_pcr 因到期"
        "日闸与 call_oi=0 有天然 NaN）；判读分位可信度须看它而非 lh_sample_days",
        "GEX 无法用同法重建：contract_map_sh.unit 在 2015-2025 年 100% 缺失、"
        "仅 2026 年有 67.2% 缺失且有值 [10000,10179,10180]（证明乘数非常数），"
        "唯一可补源 hybg_contracts 与沪市 contract_code 交集为 0；02::_compute_gex "
        "的 E16 硬阻断禁止 fillna(1)。故本脚本只重建 PCR，不含 GEX",
    ],
}
# ================================================================


# ---- 分位算法（与 04b / 04_percentile 逐字同式，保证三套分位同源）----

def _pct_of(values: np.ndarray, current: float) -> float:
    """历史分位（与 04b._pct_of / 04_percentile._pct_of 逐字同式）。

    至少 LH_MIN_VALID(=10) 个有效值才返回，否则 NaN；
    current 本身为 NaN 时同样返回 NaN（不返回 0 分位）。
    """
    valid = values[~np.isnan(values)]
    if len(valid) < LH_MIN_VALID or np.isnan(current):
        return np.nan
    return float((valid < current).mean() * 100.0)


def _rolling_pct(vals: np.ndarray, window: Optional[int]) -> Tuple[np.ndarray, np.ndarray]:
    """PIT 滚动分位。window=None 表示全历史扩张窗。

    与 04b._rolling_pct 同式：start = max(0, i - w + 1)，
    取 vals[start : i+1]（含当日、不含未来）交给 _pct_of。

    返回 (分位序列, 每点窗口内有效样本数)。
    """
    n = len(vals)
    out = np.full(n, np.nan)
    nvalid = np.zeros(n, dtype=np.int64)
    for i in range(n):
        start = 0 if window is None else max(0, i - window + 1)
        seg = vals[start:i + 1]
        nvalid[i] = int(seg.size - np.count_nonzero(np.isnan(seg)))
        out[i] = _pct_of(seg, vals[i])
    return out, nvalid


def compute_for_code(g: pd.DataFrame) -> pd.DataFrame:
    """单标的全序列长窗分位。输入须已按 date 升序且含 PCR_LEVELS 列。"""
    g = g.sort_values("date").reset_index(drop=True)
    n = len(g)
    out = pd.DataFrame({
        "date": g["date"].astype(str).values,
        "code": g["code"].astype(str).values,
        "lh_sample_days": np.arange(1, n + 1, dtype=np.int64),
    })

    for feat in PCR_LEVELS:
        if feat not in g.columns:
            for w in LH_WINDOWS:
                out[f"{feat}_lpct_{w}"] = np.nan
                out[f"{feat}_lvalid_{w}"] = 0
            out[f"{feat}_lpct_all"] = np.nan
            out[f"{feat}_lvalid_all"] = 0
            continue
        vals = pd.to_numeric(g[feat], errors="coerce").values.astype(float)
        for w in LH_WINDOWS:
            p, nv = _rolling_pct(vals, w)
            out[f"{feat}_lpct_{w}"] = p
            out[f"{feat}_lvalid_{w}"] = nv
        p, nv = _rolling_pct(vals, None)
        out[f"{feat}_lpct_all"] = p
        out[f"{feat}_lvalid_all"] = nv

    out["lh_cold_start"] = out["lh_sample_days"] < LH_MIN_SAMPLE
    return out


# ---- 三表 join（向量化实现，口径逐字对齐 _verify_pcr_rebuild.build_join）----

def _cmap_truncation_note(qq: pd.DataFrame, cm: pd.DataFrame,
                          known_all: set) -> Dict:
    """contract_map 时间截断披露（取证文档第十二节）。

    映射表是某一时点抓取的静态快照（`map_state.latest_data_date` /
    `contract_map.last_seen`），而 qqday 行情可能更新到更晚日期。截断日之后
    新上市的合约「有行情、无映射」，`build_join` 的 inner merge 必然丢弃。

    ★红线：禁止用 fillna 或任何猜测补齐 underlying / option_type / expire_date
    （与 02::_compute_gex 的 E16 硬阻断、map_state.json 的「不猜不补」一致）。
    本函数只做**披露与记账**，不修数据；修复路径是重跑映射抓取后重算本脚本。
    """
    qq_date = pd.to_numeric(qq["date"], errors="coerce")
    cutoff: Optional[int] = None
    if "last_seen" in cm.columns:
        ls = pd.to_numeric(cm["last_seen"], errors="coerce").dropna()
        if len(ls):
            cutoff = int(ls.max())
    qq_max = int(qq_date.max()) if qq_date.notna().any() else None
    note: Dict = {
        "cm_last_seen_max": cutoff,
        "qq_date_max": qq_max,
        "truncated": False,
    }
    if cutoff is None or qq_max is None:
        note["note"] = "映射表无 last_seen 列或行情无有效日期，无法判定截断"
        return note
    if qq_max <= cutoff:
        note["note"] = "映射表覆盖到行情末日，无时间截断"
        return note

    # 用**全量**映射集合判别，才能把「非目标标的」与「真映射缺口」分开
    miss = qq[(qq_date > cutoff) & (~qq["code"].astype(str).isin(known_all))]
    note["truncated"] = True
    note["qq_rows_after_cutoff"] = int((qq_date > cutoff).sum())
    note["qq_rows_unmatched_after_cutoff"] = int(len(miss))
    note["n_unmatched_contracts"] = int(miss["code"].nunique())
    note["unmatched_contracts"] = sorted(
        miss["code"].astype(str).unique().tolist())[:32]
    note["affected_dates"] = sorted(
        pd.to_numeric(miss["date"], errors="coerce").dropna()
        .astype("int64").unique().tolist())[:40]
    note["note"] = (
        f"contract_map 停在 {cutoff}，qqday 行情到 {qq_max}；截断后 "
        f"{note['n_unmatched_contracts']} 个合约有行情无映射，inner merge 已丢弃"
        f"（不猜不补）。修复须重跑映射抓取后重算本脚本。")
    return note


def build_join(lh_dir: Path) -> Tuple[pd.DataFrame, Dict]:
    """qqday 合约日度 × contract_map 静态映射 → 带 dte / 分桶键的明细表。

    返回 (明细表, 披露信息 dict)。任一输入缺失由调用方降级处理，本函数只
    在文件确实存在时被调用。
    """
    qq_parts = [pd.read_parquet(lh_dir.joinpath(*rel)) for rel in QQDAY_REL]
    cm_parts = [pd.read_parquet(lh_dir.joinpath(*rel)) for rel in CMAP_REL]
    qq = pd.concat(qq_parts, ignore_index=True)
    cm = pd.concat(cm_parts, ignore_index=True)
    info: Dict = {"qq_rows": int(len(qq)), "cm_rows": int(len(cm))}

    # ★全量映射合约集合（过滤 6 标的**之前**取）：用于把「映射时间截断缺口」
    #   与「非目标标的」区分开——截断后未匹配且不在全量映射表中的才是真缺口。
    known_all = set(cm["contract_code"].astype(str))

    # 过滤到 6 标的（588080/159919/159922 是不同标的，须剔除）
    n_cm_before = len(cm)
    cm = cm[cm["underlying"].astype(str).isin(CODES6)].copy()
    info["cm_rows_target6"] = int(len(cm))
    info["cm_rows_dropped"] = int(n_cm_before - len(cm))

    keep = ["contract_code", "underlying", "option_type", "expire_date"]
    df = qq.merge(cm[keep], left_on="code", right_on="contract_code", how="inner")
    info["join_rows"] = int(len(df))
    info["join_coverage_of_qq_pct"] = float(len(df) / max(len(qq), 1) * 100.0)
    info["qq_rows_unmatched"] = int(len(qq) - len(df))

    df["date"] = df["date"].astype("int64")
    df["_exp"] = pd.to_datetime(df["expire_date"].astype(str), format="%Y%m%d", errors="coerce")
    df["_val"] = pd.to_datetime(df["date"].astype(str), format="%Y%m%d", errors="coerce")
    bad = df["_exp"].isna() | df["_val"].isna()
    info["date_parse_bad_rows"] = int(bad.sum())
    df = df[~bad].copy()

    # 02:198-201  dte = max((expire - valuation).days / 365, 1e-6)
    df["dte"] = ((df["_exp"] - df["_val"]).dt.days / CAL_DAYS).clip(lower=DTE_FLOOR)
    # 03:349-353  volume 缺失 fillna(0.0)
    df["_vol"] = pd.to_numeric(df["vol"], errors="coerce").fillna(0.0)
    df["_oi"] = pd.to_numeric(df["open_interest"], errors="coerce").fillna(0.0)
    # contract_map 的 option_type 是 'C'/'P'（与生产侧 'CALL'/'PUT' 字面不同）
    df["_ot"] = df["option_type"].astype(str).str.upper().str.strip()
    df["_udl"] = df["underlying"].astype(str)
    df["_expd"] = df["expire_date"].astype(str)
    info["cmap_truncation"] = _cmap_truncation_note(qq, cm, known_all)
    return df, info


def aggregate_levels(df: pd.DataFrame) -> pd.DataFrame:
    """(date, code) 级 PCR 水平值，向量化实现。

    口径逐字对齐 03_spot_features（见模块 docstring）与已验证的
    _verify_pcr_rebuild.aggregate_day：
    - 分桶：同 (date, code) 内到期日升序，rank1=near、rank2=far、rank>=3=mid
      （expire_date 是 YYYYMMDD 字符串，字典序 == 时间序，rank 安全）
    - near 桶到期日闸：median(dte) < 0.005 → near_pcr / near_pcr_vol 置 NaN，
      但 pcr_oi / pcr_vol 在闸外恒算（03:444-449）
    - PCR = put_oi / call_oi，call_oi<=0 → NaN（全 moneyness 汇总，不过滤 ATM）
    """
    if df.empty:
        return pd.DataFrame()

    # ---- 1) 到期日排序 → 桶标记 ----
    key = (df.groupby(["date", "_udl", "_expd"], sort=True)
             .size().reset_index(name="_n_contracts"))
    # expire_date 是 YYYYMMDD 字符串，字典序 == 时间序，rank 安全
    key["_rank"] = key.groupby(["date", "_udl"])["_expd"].rank(method="first", ascending=True)
    key["_b"] = np.where(key["_rank"] == 1, "near",
                         np.where(key["_rank"] == 2, "far", "mid"))
    df = df.merge(key[["date", "_udl", "_expd", "_b", "_n_contracts"]],
                  on=["date", "_udl", "_expd"], how="left")

    # ---- 2) 按 (date, code, 桶, C/P) 求和 oi / vol ----
    # ★用 pivot 而非 pivot_table：groupby 后索引已唯一，pivot 不做二次聚合。
    #   pivot_table(aggfunc="sum") 会把单值 NaN 聚合成 0.0，把「该桶整体不存在」
    #   也变成 0，既违反「缺失不冒充」红线又与 03 口径不一致，故禁用。
    agg = (df.groupby(["date", "_udl", "_b", "_ot"], sort=True)
             .agg(oi=("_oi", "sum"), vol=("_vol", "sum"))
             .reset_index())
    piv = agg.pivot(index=["date", "_udl", "_b"], columns="_ot", values=["oi", "vol"])
    piv.columns = [f"{a}_{b}" for a, b in piv.columns.to_flat_index()]
    piv = piv.reset_index()
    for c in ("oi_C", "oi_P", "vol_C", "vol_P"):
        if c not in piv.columns:
            piv[c] = np.nan
    # ★piv 的每一行都是「确实存在的桶」（直接来自 groupby），故此层 NaN 只表示
    #   该桶内没有 C 或没有 P 合约 → 与 03 的 sub[sub[...]=="PUT"]["oi"].sum()
    #   （空集求和 = 0.0）同义，必须填 0.0 而非留 NaN，否则 near_pcr 会算不出值、
    #   破坏与短历史 features_history 已验证的逐位相等（160/160）。
    #   而「桶整体不存在」由下一步 pivot 到 wide 时自然留 NaN（对应 03:363-364
    #   的 `if sub.empty: continue`），两种语义分层后不会混淆。
    _sum_cols = ["oi_C", "oi_P", "vol_C", "vol_P"]
    piv[_sum_cols] = piv[_sum_cols].fillna(0.0)

    # ---- 3) 桶级 PCR（03:385-390）----
    def _ratio(num: pd.Series, den: pd.Series) -> pd.Series:
        """put/call；call<=0 → NaN（03:387 逐字口径）。"""
        den = pd.to_numeric(den, errors="coerce")
        num = pd.to_numeric(num, errors="coerce")
        return np.where(den > 0, num / den.replace(0, np.nan), np.nan)

    def _col(frame: pd.DataFrame, name: str) -> pd.Series:
        """取列；缺列返回全 NaN Series（而非标量），避免静默产出错误值。"""
        if name in frame.columns:
            return frame[name]
        return pd.Series(np.nan, index=frame.index, dtype="float64")

    piv["pcr"] = _ratio(piv["oi_P"], piv["oi_C"])
    piv["pcr_vol"] = _ratio(piv["vol_P"], piv["vol_C"])

    wide = piv.pivot(index=["date", "_udl"], columns="_b",
                     values=["pcr", "pcr_vol", "oi_C", "oi_P"])
    wide.columns = [f"{a}_{b}" for a, b in wide.columns.to_flat_index()]
    wide = wide.reset_index()

    # ---- 4) 全到期汇总 all_pcr / all_pcr_vol（03:429-434，不分桶）----
    allo = (df.groupby(["date", "_udl", "_ot"], sort=True)
              .agg(oi=("_oi", "sum"), vol=("_vol", "sum")).reset_index())
    allp = allo.pivot(index=["date", "_udl"], columns="_ot", values=["oi", "vol"])
    allp.columns = [f"all_{a}_{b}" for a, b in allp.columns.to_flat_index()]
    allp = allp.reset_index()
    _all_cols = ["all_oi_C", "all_oi_P", "all_vol_C", "all_vol_P"]
    for c in _all_cols:
        if c not in allp.columns:
            allp[c] = np.nan
    # 同 piv 层理由：该 (date, code) 行存在即表示当日有该标的合约，
    # 某一侧缺失 → 03 的空集求和 = 0.0
    allp[_all_cols] = allp[_all_cols].fillna(0.0)
    allp["all_pcr"] = _ratio(allp["all_oi_P"], allp["all_oi_C"])
    allp["all_pcr_vol"] = _ratio(allp["all_vol_P"], allp["all_vol_C"])

    # ---- 5) n_expiries 与 near 桶到期日闸（03:368-372）----
    nexp = (df.groupby(["date", "_udl"], sort=True)["_expd"].nunique()
              .reset_index(name="n_expiries"))
    near_d = df[df["_b"] == "near"]
    gate = (near_d.groupby(["date", "_udl"], sort=True)["dte"].median()
                  .reset_index(name="_near_median_dte"))
    gate["near_expiry_skip"] = gate["_near_median_dte"] < DTE_GATE

    # ---- 6) 合约数（审计用）----
    ncon = (df.groupby(["date", "_udl"], sort=True).size()
              .reset_index(name="n_contracts"))

    out = nexp.merge(gate[["date", "_udl", "near_expiry_skip"]],
                     on=["date", "_udl"], how="left")
    out = out.merge(ncon, on=["date", "_udl"], how="left")
    out = out.merge(wide, on=["date", "_udl"], how="left")
    out = out.merge(allp[["date", "_udl", "all_pcr", "all_pcr_vol",
                          "all_oi_C", "all_oi_P"]], on=["date", "_udl"], how="left")
    out["near_expiry_skip"] = out["near_expiry_skip"].fillna(False).astype(bool)

    # near 桶闸外恒算值（03:444-449 pcr_oi / pcr_vol）
    # ★wide 层列名形如 pcr_near / pcr_vol_near / oi_C_near（{值}_{桶}）；
    #   桶级明细列 vol_C / vol_P 只存在于 piv，未进 wide，故不能取
    #   "vol_P_near"（会得到全 NaN）。pcr_oi / pcr_vol 与 near 桶的
    #   pcr_near / pcr_vol_near 同式（03:444-449 与 03:385-390 都是
    #   put/call 全 moneyness 汇总），这正是短历史中两者在同时非空的
    #   160 行里逐位相等的原因；差异只来自到期日闸（闸内 near_pcr 置 NaN、
    #   pcr_oi 在闸外仍算），本脚本用 near_pcr_raw / near_pcr 两列如实分离。
    out["pcr_oi"] = _col(out, "pcr_near")
    out["pcr_vol"] = _col(out, "pcr_vol_near")
    out["near_pcr_raw"] = _col(out, "pcr_near")
    out["near_pcr_vol_raw"] = _col(out, "pcr_vol_near")
    out["far_pcr"] = _col(out, "pcr_far")
    out["far_pcr_vol"] = _col(out, "pcr_vol_far")
    out["mid_pcr"] = _col(out, "pcr_mid")

    # 闸内 → near_pcr / near_pcr_vol 置 NaN（03:371-372 continue 的效果）
    skip = out["near_expiry_skip"].to_numpy()
    out["near_pcr"] = np.where(skip, np.nan, out["near_pcr_raw"])
    out["near_pcr_vol"] = np.where(skip, np.nan, out["near_pcr_vol_raw"])

    # 03:512 term_slope_pcr = near_pcr - far_pcr
    out["term_slope_pcr"] = out["near_pcr"] - out["far_pcr"]

    out = out.rename(columns={"_udl": "code"})
    out["date"] = out["date"].astype(str)
    out["code"] = out["code"].astype(str)

    keep_cols = ["date", "code", "n_expiries", "n_contracts", "near_expiry_skip"] + PCR_LEVELS
    extra = [c for c in ("near_pcr_raw", "near_pcr_vol_raw", "all_oi_C", "all_oi_P")
             if c in out.columns]
    return out[keep_cols + extra].sort_values(["code", "date"]).reset_index(drop=True)


# ---- 当前快照（与 04b 同构：长表，一行一个 (code, feature)）----

def resolve_asof(g: pd.DataFrame, feat: str, idx_ok: List[int]) -> Optional[int]:
    """到期日回退：在 <= data_date 的行里，从后往前找该特征最近一个非 NaN 行号。

    返回行号（相对 g 已排序后的位置），全缺则 None。
    ★与 04b.resolve_asof 同式：全系统只有 04b/04c 两处实现该回退，
      06r 只读快照、不自己再算一遍，避免口径复制漂移。
    """
    if feat not in g.columns or not idx_ok:
        return None
    vals = pd.to_numeric(g[feat], errors="coerce").values.astype(float)
    for i in reversed(idx_ok):
        if not np.isnan(vals[i]):
            return int(i)
    return None


def build_current(
    per_code: Dict[str, Tuple[pd.DataFrame, pd.DataFrame]],
    data_date: str,
    rules_meta: Dict,
    generated_at: str,
) -> pd.DataFrame:
    """当前快照长表：一行一个 (code, feature)，回退已应用。

    长表而非宽表的原因（与 04b 同）：每个特征的 asof_date 可能不同
    （near 桶到期日闸会造成 near_pcr 缺失而 pcr_oi 有值），宽表无法在
    单一行里诚实表达「这一格的值是哪天的」。
    """
    rows: List[Dict] = []
    for code in sorted(per_code.keys()):
        pc, g = per_code[code]
        dates = g["date"].astype(str).tolist()
        idx_ok = [i for i, d in enumerate(dates) if d <= data_date]
        lh_last = dates[idx_ok[-1]] if idx_ok else None

        # 快照自身相对 data_date 的日历滞后（冻结快照落后，须如实披露）
        snap_lag_cal = None
        if lh_last:
            try:
                d1 = datetime.strptime(lh_last, "%Y%m%d")
                d2 = datetime.strptime(str(data_date), "%Y%m%d")
                snap_lag_cal = (d2 - d1).days
            except Exception:
                snap_lag_cal = None

        for feat in PCR_LEVELS:
            i = resolve_asof(g, feat, idx_ok)
            base = {
                "code": code,
                "feature": feat,
                "data_date": str(data_date),
                "lh_last_date": lh_last,
                "snapshot_lag_cal_days": snap_lag_cal,
                "n_days_le_data_date": len(idx_ok),
                "rules_version": rules_meta.get("version"),
                "rules_file_sha256": rules_meta.get("file_sha256"),
                "rules_registered_hash": rules_meta.get("registered_hash"),
                "gate_enabled": rules_meta.get("gate_enabled"),
                "script_version": SCRIPT_VERSION,
                "generated_at": generated_at,
                "source_tag": "qqday+contract_map",
            }
            if i is None:
                base.update({
                    "asof_date": None,
                    "value": np.nan,
                    "lag_trading_days": None,
                    "lh_sample_days": len(idx_ok),
                    "lh_cold_start": bool(len(idx_ok) < LH_MIN_SAMPLE),
                    "available": False,
                    "unavailable_reason": (
                        "重建表无此列" if feat not in g.columns
                        else ("无 <= data_date 的行" if not idx_ok else "该特征在可用区间内全为 NaN")
                    ),
                })
                for w in LH_WINDOWS:
                    base[f"lpct_{w}"] = np.nan
                    base[f"n_valid_{w}"] = 0
                base["lpct_all"] = np.nan
                base["n_valid_all"] = 0
                rows.append(base)
                continue

            vals = pd.to_numeric(g[feat], errors="coerce").values.astype(float)
            base.update({
                "asof_date": dates[i],
                "value": float(vals[i]),
                # 长表内部滞后：asof 之后、仍 <= data_date 的长表交易日数
                "lag_trading_days": int((len(idx_ok) - 1) - i),
                "lh_sample_days": int(i + 1),
                "lh_cold_start": bool((i + 1) < LH_MIN_SAMPLE),
                "available": True,
                "unavailable_reason": None,
            })
            for w in LH_WINDOWS:
                base[f"lpct_{w}"] = _f(pc[f"{feat}_lpct_{w}"].iloc[i])
                base[f"n_valid_{w}"] = int(pc[f"{feat}_lvalid_{w}"].iloc[i])
            base["lpct_all"] = _f(pc[f"{feat}_lpct_all"].iloc[i])
            base["n_valid_all"] = int(pc[f"{feat}_lvalid_all"].iloc[i])
            rows.append(base)

    return pd.DataFrame(rows)


def _f(x) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return np.nan
    return v


# ---- 输入签名 / 状态（幂等跳过）----

def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _input_signature(input_files: List[Path], data_date: str) -> str:
    h = hashlib.sha256()
    h.update(f"04c|{SCRIPT_VERSION}|".encode("utf-8"))
    h.update(json.dumps(
        {"levels": PCR_LEVELS, "windows": LH_WINDOWS,
         "min_sample": LH_MIN_SAMPLE, "min_valid": LH_MIN_VALID,
         "dte_gate": DTE_GATE, "cal_days": CAL_DAYS, "dte_floor": DTE_FLOOR,
         "codes6": CODES6},
        ensure_ascii=False, sort_keys=True).encode("utf-8"))
    h.update(f"|date={data_date}|".encode("utf-8"))
    for f in input_files:
        h.update((f.name + "=").encode("utf-8"))
        h.update((_sha256_file(f) if f.is_file() else "__missing__").encode("utf-8"))
        h.update(b"|")
    return h.hexdigest()


def _read_state(p: Path) -> Dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _load_rules_meta(rules_file: Path) -> Dict:
    """只读判据文件，取版本/hash/gate 用于披露。读不到不阻断（恒 exit 0）。"""
    meta: Dict = {"version": None, "file_sha256": None,
                  "registered_hash": None, "gate_enabled": None}
    try:
        if rules_file.is_file():
            meta["file_sha256"] = _sha256_file(rules_file)
            r = json.loads(rules_file.read_text(encoding="utf-8"))
            meta["version"] = r.get("version")
            meta["registered_hash"] = r.get("registered_hash")
            g = r.get("gate")
            if isinstance(g, dict):
                meta["gate_enabled"] = g.get("enabled")
    except Exception as e:
        meta["read_error"] = f"{type(e).__name__}: {e}"
    return meta


# ---- 目录解析（发布副本运行时相对路径会落到 releases/ 下，须防御）----

def _resolve_dir(given: str, *sub: str) -> Path:
    """把可能是相对路径的目录解析到真实工作区根。

    与 04b._resolve_dir 同式。优先级：原样存在 > OPTION_PROJECT_ROOT/given
    > PROJECT_ROOT/given。★发布副本下没有 data/long_history，必须靠
    OPTION_PROJECT_ROOT 或向上探测命中真实数据目录。
    """
    p = Path(given)
    if p.is_absolute() or (p.joinpath(*sub) if sub else p).exists():
        return p
    for root in (os.environ.get("OPTION_PROJECT_ROOT", "").strip(), None):
        base = Path(root) if root else Path(__file__).resolve().parent.parent
        cand = base / given
        if cand.exists():
            return cand
    return p


def run(features_dir: str, data_date: Optional[str], force: bool = False) -> int:
    """恒返回 0：数据缺失/异常只披露，不阻断日链。"""
    try:
        return _run_inner(features_dir, data_date, force)
    except Exception as e:
        print(f"[错误] 04c 未预期异常（已按红线吞掉，不阻断日链）: {type(e).__name__}: {e}")
        traceback.print_exc()
        try:
            fd = _resolve_dir(features_dir)
            fd.mkdir(parents=True, exist_ok=True)
            st = _read_state(fd / STATE_NAME)
            st["last_error"] = f"{type(e).__name__}: {e}"
            st["last_error_at"] = datetime.now().isoformat(timespec="seconds")
            (fd / STATE_NAME).write_text(
                json.dumps(st, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        except Exception:
            pass
        return 0


def _run_inner(features_dir: str, data_date: Optional[str], force: bool) -> int:
    here = Path(__file__).resolve().parent
    if str(here) not in sys.path:
        sys.path.insert(0, str(here))
    from common.paths import get_long_history_dir
    from atomic_write import atomic_write_parquet, atomic_write_json

    lh_dir = get_long_history_dir()
    rules_file = lh_dir.joinpath(*RULES_REL)
    feat_dir = _resolve_dir(features_dir)

    print(f"[输入] 长历史目录: {lh_dir}")
    if not lh_dir.is_dir():
        print("[降级] 长历史目录不存在，本脚本跳过（只读观测层，不影响日链其余环节）")
        return 0

    qq_files = [lh_dir.joinpath(*rel) for rel in QQDAY_REL]
    cm_files = [lh_dir.joinpath(*rel) for rel in CMAP_REL]
    missing = [str(f) for f in (qq_files + cm_files) if not f.is_file()]
    if missing:
        print(f"[降级] 缺少重建输入表 {len(missing)} 个，本脚本跳过:")
        for m in missing:
            print(f"       - {m}")
        return 0

    rules_meta = _load_rules_meta(rules_file)
    print(f"[判据] rules version={rules_meta.get('version')} "
          f"gate_enabled={rules_meta.get('gate_enabled')}")
    if rules_meta.get("gate_enabled") is not True:
        print("[边界] gate 未启用：本产物只作观测层展示，不进 option_direction 判定链")

    input_files = qq_files + cm_files + [rules_file]

    # data_date 缺省：先探长表末日，避免全量 join 后才发现参数缺失
    if not data_date:
        probe = pd.read_parquet(qq_files[0], columns=["date"])
        data_date = str(int(probe["date"].max()))
        print(f"[参数] 未传 --date，取 qqday 沪表末日: {data_date}")
    data_date = str(data_date)

    # ---- 幂等：签名未变则跳过重写（保证二跑零漂移、日链秒退）----
    feat_dir.mkdir(parents=True, exist_ok=True)
    state_path = feat_dir / STATE_NAME
    sig = _input_signature(input_files, data_date)
    prev = _read_state(state_path)
    out_levels = feat_dir / OUT_LEVELS_NAME
    out_full = feat_dir / OUT_FULL_NAME
    out_cur = feat_dir / OUT_CURRENT_NAME
    if (not force) and prev.get("signature") == sig \
            and out_levels.is_file() and out_full.is_file() and out_cur.is_file():
        print(f"[跳过] 输入签名未变（{sig[:16]}…），三份产物保持原样，零漂移")
        prev["skipped_runs"] = int(prev.get("skipped_runs", 0)) + 1
        prev["last_checked_at"] = datetime.now().isoformat(timespec="seconds")
        atomic_write_json(state_path, prev)
        return 0

    # ---- 三表 join + PCR 水平值重建 ----
    df, jinfo = build_join(lh_dir)
    print(f"[源] qqday {jinfo['qq_rows']} 行 / contract_map {jinfo['cm_rows']} 行"
          f" → 6 标的 {jinfo['cm_rows_target6']} 行"
          f"（剔除非目标标的 {jinfo['cm_rows_dropped']} 行）")
    print(f"[join] 内连接 {jinfo['join_rows']} 行 = qqday 的 "
          f"{jinfo['join_coverage_of_qq_pct']:.4f}%（未匹配 "
          f"{jinfo['qq_rows_unmatched']} 行，其中 6 标的内未匹配须为 0）")
    if jinfo["date_parse_bad_rows"]:
        print(f"[披露] 到期日/估值日无法解析 {jinfo['date_parse_bad_rows']} 行，已剔除")

    # PIT：只保留 <= data_date 的行（长历史晚于 data_date 的行按红线排除）
    df["_dstr"] = df["date"].astype(str)
    n_beyond = int((df["_dstr"] > data_date).sum())
    if n_beyond:
        print(f"[披露] 明细有 {n_beyond} 行晚于 data_date={data_date}，已按 PIT 排除")
    df = df[df["_dstr"] <= data_date].copy()
    if df.empty:
        print(f"[降级] PIT 过滤后明细为空（data_date={data_date}），本脚本跳过")
        return 0

    levels = aggregate_levels(df)
    if levels.empty:
        print("[降级] PCR 重建结果为空，本脚本跳过")
        return 0

    all_dates = sorted(levels["date"].unique().tolist())
    print(f"[重建] PCR 水平值 {len(levels)} 行 / {len(all_dates)} 个交易日 "
          f"({all_dates[0]}→{all_dates[-1]}) / {levels['code'].nunique()} 标的")
    ng = int(levels["near_expiry_skip"].sum())
    print(f"[闸门] near 桶到期日闸触发 {ng}/{len(levels)} 行 "
          f"({ng / max(len(levels), 1) * 100:.1f}%)")

    # ---- 长窗分位 ----
    generated_at = datetime.now().isoformat(timespec="seconds")
    per_code: Dict[str, Tuple[pd.DataFrame, pd.DataFrame]] = {}
    parts: List[pd.DataFrame] = []
    for code, g in levels.groupby("code", sort=True):
        g = g.sort_values("date").reset_index(drop=True)
        pc = compute_for_code(g)
        per_code[str(code)] = (pc, g)
        parts.append(pc)
    full = pd.concat(parts, ignore_index=True, sort=False)

    cur = build_current(per_code, data_date, rules_meta, generated_at)

    atomic_write_parquet(levels, out_levels, index=False)
    atomic_write_parquet(full, out_full, index=False)
    atomic_write_parquet(cur, out_cur, index=False)
    print(f"[OK] PCR 水平值序列 {len(levels)} 行 × {len(levels.columns)} 列 -> {out_levels}")
    print(f"[OK] 全序列长窗分位 {len(full)} 行 × {len(full.columns)} 列 -> {out_full}")
    print(f"[OK] 当前快照长表 {len(cur)} 行 -> {out_cur}")

    # ---- 诚实披露：可得性、滞后、分位非空率 ----
    n_av = int(cur["available"].sum())
    print(f"[可得] {n_av}/{len(cur)} 格有值（不可得原因见 unavailable_reason 列）")
    for reason, cnt in cur.loc[~cur["available"], "unavailable_reason"].value_counts().items():
        print(f"       - {reason}: {cnt} 格")

    asof_set = sorted({str(x) for x in cur.loc[cur["available"], "asof_date"].dropna().unique()})
    print(f"[回退] asof_date 取值: {asof_set}（各特征独立回退，非同一天）")
    if len(asof_set) > 1:
        print("[回退] ★出现多个 asof：near 桶到期日闸所致，展示时须逐格标注日期")

    for feat in PCR_LEVELS:
        nn = int(levels[feat].notna().sum())
        print(f"[非空] {feat:<15} {nn}/{len(levels)}（{nn / max(len(levels), 1) * 100:.2f}%）")

    for w in LH_WINDOWS + ["all"]:
        col = f"lpct_{w}"
        nn = int(cur[col].notna().sum())
        print(f"[分位] {col:<10} 非空 {nn}/{len(cur)}（{nn / max(len(cur), 1) * 100:.1f}%）")

    lag = cur.loc[cur["available"], "lag_trading_days"]
    if len(lag):
        print(f"[滞后] 特征级回退滞后（长表交易日内）: 最大 {int(lag.max())} 日")
    if cur["snapshot_lag_cal_days"].notna().any():
        print(f"[滞后] 快照相对 data_date 的日历滞后: "
              f"{int(cur['snapshot_lag_cal_days'].dropna().max())} 日（冻结快照，无重建脚本在位）")
    print("[跨源] ★本产物为长历史源（qqday）自身口径，未与生产源混算；"
          "两源 oi 平均绝对相对偏差 1.12%，跨源喂入判定层会翻转 30/70 投票 2.6%")

    state = {
        "signature": sig,
        "script_version": SCRIPT_VERSION,
        "data_date": data_date,
        "generated_at": generated_at,
        "last_checked_at": generated_at,
        "skipped_runs": 0,
        "rows_levels": int(len(levels)),
        "rows_full": int(len(full)),
        "cols_full": int(len(full.columns)),
        "rows_current": int(len(cur)),
        "n_available": n_av,
        "asof_dates": asof_set,
        "n_beyond_data_date": n_beyond,
        "near_gate_triggered": ng,
        "join_info": jinfo,
        "levels_range": [all_dates[0], all_dates[-1]],
        "levels_trading_days": len(all_dates),
        "levels_codes": sorted(levels["code"].unique().tolist()),
        "cross_source_note": (
            "长历史源 oi 与生产源平均绝对相对偏差 1.12%（vol 100% 一致），"
            "跨源喂入判定层翻转 30/70 投票 2.6%(4/154)、far_pcr 0.6%(1/176)；"
            "本脚本不做跨源混算，披露责任在消费端 06r"),
        # ★contract_map 时间截断披露（取证文档第十二节）。映射表是静态快照，
        #   截断日后新上市合约「有行情无映射」被 inner merge 丢弃。不猜不补，
        #   只记账；修复须重跑映射抓取后重算本脚本。
        "cmap_truncation": jinfo.get("cmap_truncation"),
        "rules_version": rules_meta.get("version"),
        "rules_file_sha256": rules_meta.get("file_sha256"),
        "rules_registered_hash": rules_meta.get("registered_hash"),
        "gate_enabled": rules_meta.get("gate_enabled"),
        "long_history_dir": str(lh_dir),
        "outputs": [str(out_levels), str(out_full), str(out_cur)],
        "last_error": None,
    }
    atomic_write_json(state_path, state)
    print(f"[状态] 签名 {sig[:16]}… 已记账 -> {state_path}")
    print("[边界] 未写入 long_history/ 任何文件；未改判据；未接入判定链；"
          "未写 features_history.parquet")
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="长历史（11 年）PCR 水平值重建与长窗历史分位，只读观测层")
    parser.add_argument("--date", required=False, default=None,
                        help="数据日 YYYYMMDD；省略则取 qqday 末日。"
                             "run_all 会传，必须能吃下")
    parser.add_argument("--features-dir", default="data/features",
                        help="产物输出目录（与 04/04b 同目录，便于对照）")
    parser.add_argument("--force", action="store_true",
                        help="忽略幂等签名强制重算")
    args = parser.parse_args()
    sys.exit(run(args.features_dir, args.date, args.force))


if __name__ == "__main__":
    main()
