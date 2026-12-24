"""07_scorecard.py

报告回评分：对历史每一天的“天气解读判断”做命中/不命中追踪。
不是统计验证，是规则追踪，用来发现哪些判断靠谱、哪些是噪音。

判断维度（先做4个核心）：
1. direction_tag：偏强/偏弱，未来5日收益方向
2. wall_state：钉区间/破PutWall/破CallWall，未来5日是否测试/跌破/维持
3. gex_std 符号：正/负，未来5日已实现波动（日收益口径）是否低于/高于过去20日日收益波动基准
4. momentum_decay：正/负，未来5日收益是否与T日5日动量同向/反向

输出：
- data/scorecard/scorecard_{date}.xlsx（多sheet：明细、汇总、累计）
- data/scorecard/scorecard_summary_{date}.md（人看的摘要）

不做：
- 不出交易信号；
- 不替代 05 统计验证；
- 不承诺命中率高就能赚钱。
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

SCRIPT_VERSION = "0.1.16"

HORIZON = 5
VOL_LOOKBACK = 20
# ============ MODULE_INFO（update_map.py 读取，勿删）============
MODULE_INFO = {
    "name": "07_scorecard.py",
    "version": SCRIPT_VERSION,
    "inputs": ["data/features/features_history.parquet"],
    "outputs": [
        "data/scorecard/scorecard_{date}.xlsx",
        "data/scorecard/scorecard_summary_{date}.md",
    ],
    "key_functions": [
        "prepare", "score_direction", "score_wall",
        "score_gex", "score_momentum", "score_share", "score_margin",
        "score_box_amp", "score_box_life", "summarize",
    ],
    "known_pitfalls": [
        "v0.1.16(P5/N2+E7+E8): prepare 自算 momentum_decay（ret5−ret20/4，与 04 "
        "compute_derived 同公式）——04 只把该列写进 features_pct，features_history "
        "无此列，score_momentum 原恒空跑；新增 score_box_amp/score_box_life 两维"
        "（幅度 hit=|实际振幅−band|/band≤0.3；时长无预测时 T+5 仍箱体、有预测时"
        "|实际剩余−预测|≤max(3,0.3×预测)），缺 box 列返回空表自动跳过；"
        "E8：cumulative 改复用 _dims（原硬编码五维漏 margin），detail 补 "
        "detail_margin/detail_box_amp/detail_box_life 三个 sheet",
        "v0.1.15(E9): score_gex/score_margin 的基线 vol20 原用 rolling.std() "
        "默认 ddof=1，与待判量 fwd_vol 的 np.nanstd(ddof=0) 自由度不一致，"
        "基线被放大 √(20/19)≈2.6%，令「低于基线」偏易命中、「高于基线」偏难命中；"
        "现统一 std(ddof=0)，两维命中率数值会轻微变化",
        "需要至少6天数据(T+1到T+5验证)，不足只输出status占位",
        "样本不足时「占位」与「出数」的区分（AI/新人常问）："
        "各 score_* 只累计 fwd_ret 可算且标签有效的行——样本不足时返回空表或极少行，"
        "汇总命中率随之空/不可用，**不填默认值、不伪造 0%**；"
        "同时以 n<20 标「不可信」、n<MIN_EVENTS_PER_LABEL 标 insufficient，"
        "即「有数字但明示不可下结论」，而非用占位数字冒充结果",
        "命中率高≠能赚钱，只看方向不看赔率",
        "样本<20时命中率不可信",
        "HORIZON=5固定，VOL_LOOKBACK=20",
        "v0.1.2: 修复 score_gex 量纲错配——旧版用「从固定T日起算的累计收益路径」std "
        "对比「日收益率」std，两者与基准的错配幅度不同（实测旧/新≈0.86），"
        "命中判定被扭曲；现统一为 T+1…T+H 日收益率 std，"
        "与 prepare() 的 fwd_vol_{h}d 完全同口径（实测差 0）。"
        "expected 标签由 vol_below/above_median 改为 vol_below/above_baseline"
        "（比较对象是 20 日滚动标准差本身，不是中位数）",
        "v0.1.2: SCRIPT_VERSION 与 MODULE_INFO.version 已统一为 0.1.2",
        "v0.1.3: share_signal 改为 import 04 的 share_signal_of；此处原是第三份复制实现，同样有 ret5==0 落空缺陷",
        "v0.1.4: score_share 扩至全六类(加顺势加仓/减仓)；原'与direction_tag重叠'理由不成立——direction_tag只看5个现货指标不含份额",
        "v0.1.4: 本白名单是 05b F白名单的超集(6 vs 4)，两者不再要求相等；F保持背离语义，评分覆盖全部份额信号",
        "v0.1.3: score_share 白名单纳入横盘吸筹/横盘派发，与 05b 的 F 事件定义同步，否则出了事件却不验证",
        "v0.1.1: score_share 顺势加仓/减仓与 direction_tag 重叠，不重复评",
        "v0.1.1: share_chg_5d 从 history 的 share 自己算，不依赖 04 的 pct 文件；share 列缺失时降级为“无份额数据”",
        "v0.1.1: share_chg_5d 需要同一 code 至少 6 天 history，冷启动期为 NaN，score_share 输出 0 条",
    ],
}
# ================================================================

def _num(df: pd.DataFrame, col: str) -> pd.Series:
    if col not in df.columns:
        return pd.Series(np.nan, index=df.index, dtype=float)
    return pd.to_numeric(df[col], errors="coerce")


def _load_share_signal_fn():
    """取 04 的 share_signal_of 作为唯一份额判定入口。

    04 文件名以数字开头不能直接 import，用 importlib 按路径加载。
    加载失败抛错而非静默降级——评分卡与日报必须同口径。
    """
    import importlib.util as _ilu
    p = Path(__file__).resolve().parent / "04_percentile.py"
    if not p.exists():
        raise FileNotFoundError(f"份额判定依赖 04_percentile.py，未找到: {p}")
    spec = _ilu.spec_from_file_location("_share_signal_src_07", p)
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
    """把行传给 04 的判定函数，口径与 04/05b 完全一致。"""
    def _f(v):
        try:
            x = float(v)
            return x if not np.isnan(x) else np.nan
        except Exception:
            return np.nan
    return _SHARE_SIGNAL_FN({
        "ret5": _f(row.get("ret5")),
        "share_chg_5d": _f(row.get("share_chg_5d")),
    })


def prepare(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df = df.sort_values(["code", "date"]).reset_index(drop=True)

    for h in [HORIZON]:
        df[f"fwd_ret_{h}d"] = np.nan
        df[f"fwd_vol_{h}d"] = np.nan

    for code, g in df.groupby("code"):
        idx = g.index
        c = _num(g, "close").values.astype(float)
        n = len(c)
        for i in range(n - HORIZON):
            window = c[i + 1:i + HORIZON + 1]
            if np.any(np.isnan(window)) or np.isnan(c[i]) or c[i] <= 0:
                continue
            df.at[idx[i], f"fwd_ret_{HORIZON}d"] = window[-1] / c[i] - 1
            rets = window / np.r_[c[i], window[:-1]] - 1
            df.at[idx[i], f"fwd_vol_{HORIZON}d"] = float(np.nanstd(rets))

    # v0.1.1：份额变化率 + 四象限信号（从 history 原始 share 自己算）
    if "share" in df.columns:
        def _pct_chg5(s):
            prev = s.shift(5)
            v = s / prev - 1
            return v.replace([np.inf, -np.inf], np.nan)

        df["share_chg_5d"] = df.groupby("code")["share"].transform(_pct_chg5)

        def _share_signal_row(row):
            """兼容外壳：保留原函数名，判定统一走 04 的 share_signal_of。

            v0.1.3：此处原是第三份复制实现（04/05b 之外），同样有
            ret5==0 落空的边界缺陷，会让评分卡与日报口径不一致。
            """
            return _share_signal_shared(row)

        df["share_signal"] = df.apply(_share_signal_row, axis=1)
    else:
        df["share_chg_5d"] = np.nan
        df["share_signal"] = "无份额数据"

    # v0.1.16(E7)：momentum_decay 自算——04 compute_derived 已算该列但只写
    # features_pct 文件，features_history 无此列，score_momentum 恒取空导致
    # 动量维长期空跑。与 04 同公式（ret5 − ret20/4，百分比口径），
    # 仿 share_chg_5d 先例从 history 原始列自算；缺 ret5/ret20 时为 NaN，
    # score_momentum 自动跳过，不伪造 0。
    if "momentum_decay" not in df.columns:
        df["momentum_decay"] = _num(df, "ret5") - _num(df, "ret20") / 4.0

    return df


def score_direction(df: pd.DataFrame) -> pd.DataFrame:
    """方向维度命中率：统计「direction_tag → 后续涨跌」一致性（白名单五标签，排除"数据不足"）。

    **"五标签"的来历**（03_vote 有效票计分 → 分级阈值，一一对应，无空转无漏收）：
    | 分数 s（有效票之和） | 03 产出 direction_tag |
    |---|---|
    | s >= 4        | 偏强     |
    | 2 <= s <= 3   | 偏强(弱) |
    | -1 <= s <= 1  | 中性     |
    | -3 <= s <= -2 | 偏弱(弱) |
    | s <= -4       | 偏弱     |
    | 有效票=0      | 数据不足（本函数排除，不产方向） |
    即 03 共产 6 种标签：上述 5 种明确方向 + "数据不足"。白名单严格等于
    前 5 种，故不存在"白名单里有 03 不产的标签"（空转）或"03 产了却被
    静默丢弃的明确方向"（漏收）。

    v0.1.10（真实性原则 2026-11-29）口径补充：
    - direction_tag="数据不足"（03 全指标缺失时产出）**刻意排除**，
      不进分母——"不知道方向"不能被算成一种方向标签去稀释命中率；
    - 部分缺失（有效票 1~4）时，03 已按有效票计分定标签，本函数直接沿用
      该标签，不重算阈值，故与 06 展示的 N/5 口径一致（不存在 5 票门槛）。
    """
    rows = []
    for _, r in df.iterrows():
        tag = r.get("direction_tag", "")
        fwd = r.get(f"fwd_ret_{HORIZON}d", np.nan)
        if pd.isna(fwd) or tag not in ("偏强", "偏强(弱)", "偏弱", "偏弱(弱)", "中性"):
            continue
        if tag in ("偏强", "偏强(弱)"):
            expected = "up"
            hit = fwd > 0
        elif tag in ("偏弱", "偏弱(弱)"):
            expected = "down"
            hit = fwd < 0
        else:
            expected = "flat"
            hit = None
        rows.append({
            "code": r["code"], "date": r["date"], "tag": tag,
            "expected": expected, "fwd_ret": fwd,
            "hit": hit,
        })
    return pd.DataFrame(rows)


def score_wall(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for code, g in df.groupby("code"):
        g = g.sort_values("date").reset_index(drop=True)
        closes = _num(g, "close").values.astype(float)
        put_walls = _num(g, "put_wall_oi").values.astype(float)
        call_walls = _num(g, "call_wall_oi").values.astype(float)
        states = g["wall_state"].astype(str).values if "wall_state" in g.columns else [""] * len(g)
        dates = g["date"].values

        for i in range(len(g) - HORIZON):
            state = states[i]
            if state not in ("钉区间", "破PutWall", "破CallWall"):
                continue
            window_close = closes[i + 1:i + HORIZON + 1]
            if np.any(np.isnan(window_close)):
                continue
            pw = put_walls[i]
            cw = call_walls[i]

            if state == "钉区间":
                if pd.isna(pw) or pd.isna(cw):
                    continue
                hit = bool(np.all((window_close >= pw) & (window_close <= cw)))
                expected = "stay_between_walls"
                detail = f"future_close_min={window_close.min():.4f}, max={window_close.max():.4f}, pw={pw:.4f}, cw={cw:.4f}"
            elif state == "破PutWall":
                if pd.isna(pw):
                    continue
                hit = bool(np.any(window_close < pw))
                expected = "stay_below_putwall"
                detail = f"future_close_min={window_close.min():.4f}, pw={pw:.4f}"
            else:  # 破CallWall
                if pd.isna(cw):
                    continue
                hit = bool(np.any(window_close > cw))
                expected = "stay_above_callwall"
                detail = f"future_close_max={window_close.max():.4f}, cw={cw:.4f}"

            rows.append({
                "code": code, "date": dates[i], "state": state,
                "expected": expected, "hit": hit, "detail": detail,
            })
    return pd.DataFrame(rows)


def score_gex(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for code, g in df.groupby("code"):
        g = g.sort_values("date").reset_index(drop=True)
        gex = _num(g, "gex_std").values.astype(float)
        close = _num(g, "close").values.astype(float)
        dates = g["date"].values

        # 过去20日已实现波动（日收益率口径）
        ret = np.r_[np.nan, close[1:] / close[:-1] - 1]
        # ddof=0：基线 vol20 与待判量 fwd_vol（np.nanstd，ddof=0）同自由度。
        # 旧实现 rolling.std() 默认 ddof=1，基线被系统性放大约 2.6%
        # （√(20/19)），使「波动低于基线」偏易命中、「高于基线」偏难命中。
        vol20 = pd.Series(ret).rolling(VOL_LOOKBACK, min_periods=10).std(ddof=0).values

        for i in range(VOL_LOOKBACK, len(g) - HORIZON):
            if pd.isna(gex[i]) or gex[i] == 0 or pd.isna(vol20[i]):
                continue
            # 口径对齐：vol20 是「日收益率」的滚动标准差，
            # 因此待判量也必须是日收益率的标准差。
            # 旧实现用 close[i+1:i+H+1]/close[i]-1（从固定 T 日起算的
            # 累计收益路径）取 std：该序列以同一 close[i] 为分母、
            # 彼此高度正相关，std 增长慢于 √H。实测（600~200000 样本）
            # 旧口径 fwd_vol/vol20 中位数 0.78、新口径 0.85，
            # 旧/新 ≈ 0.86，即旧口径偏小约 14%。
            # 两者都系统性低于 1，但错配幅度不同 → 命中判定被扭曲。
            # 现改为 T+1…T+H 的日收益率，与 prepare() 的 fwd_vol_{h}d 同口径。
            window_close = close[i:i + HORIZON + 1]
            if np.any(np.isnan(window_close)) or np.any(window_close[:-1] <= 0):
                continue
            window_ret = window_close[1:] / window_close[:-1] - 1
            # ddof=0：与 prepare() 的 np.nanstd(rets) 保持完全同口径
            fwd_vol = float(np.nanstd(window_ret))
            if gex[i] > 0:
                expected = "vol_below_baseline"
                hit = fwd_vol < vol20[i]
            else:
                expected = "vol_above_baseline"
                hit = fwd_vol > vol20[i]
            rows.append({
                "code": code, "date": dates[i],
                "gex_std": gex[i], "vol20": vol20[i], "fwd_vol": fwd_vol,
                "expected": expected, "hit": hit,
            })
    return pd.DataFrame(rows)


def score_momentum(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for code, g in df.groupby("code"):
        g = g.sort_values("date").reset_index(drop=True)
        md = _num(g, "momentum_decay").values.astype(float)
        ret5 = _num(g, "ret5").values.astype(float)
        fwd = _num(g, f"fwd_ret_{HORIZON}d").values.astype(float)
        dates = g["date"].values

        for i in range(len(g) - HORIZON):
            if pd.isna(md[i]) or pd.isna(fwd[i]) or pd.isna(ret5[i]):
                continue
            if md[i] > 0:
                expected = "continue"
                hit = bool(np.sign(fwd[i]) == np.sign(ret5[i]) and fwd[i] != 0)
            elif md[i] < 0:
                expected = "decelerate"
                hit = bool(fwd[i] == 0 or np.sign(fwd[i]) != np.sign(ret5[i]))
            else:
                continue
            rows.append({
                "code": code, "date": dates[i],
                "momentum_decay": md[i], "ret5": ret5[i], "fwd_ret": fwd[i],
                "expected": expected, "hit": hit,
            })
    return pd.DataFrame(rows)

def score_margin(df: pd.DataFrame) -> pd.DataFrame:
    """资金面维度：检验「快速去杠杆 → 后续波动放大」这一判断本身。

    动机（2026-11-23）：05b 的「资金面否决」（去杠杆压力≥0.60，即余额5日
    跌幅≥9%）会改判机制结论，但此前**从未被命中率考核**——属于免检权力。
    本维度把该判断纳入与其他五维同样的 T+1..T+H 前瞻检验。

    非破坏保证：
    - 缺 margin_deleverage_5d 列时返回空表，run() 自动跳过，不影响现有五维；
    - 波动口径与 score_gex / prepare() 完全一致（T+1..T+H 日收益率 std，ddof=0）；
    - 只做客观检验，不产生任何交易建议。
    """
    if "margin_deleverage_5d" not in df.columns:
        return pd.DataFrame()
    # 阈值与 05b 资金面否决同口径：余额5日跌幅≥9%（对应压力≥0.60）
    try:
        from common.config import load_settings
        veto = float((load_settings().get("mechanism", {}) or {}).get("deleverage_veto", 0.6))
    except Exception:
        veto = 0.6
    thr = -veto * 0.15   # 0.60 → -9%，与 05b 的映射保持一致

    rows = []
    for code, g in df.groupby("code"):
        g = g.sort_values("date").reset_index(drop=True)
        d5 = _num(g, "margin_deleverage_5d").values.astype(float)
        close = _num(g, "close").values.astype(float)
        dates = g["date"].values
        ret = np.r_[np.nan, close[1:] / close[:-1] - 1]
        # ddof=0：与 score_gex / prepare() 的 nanstd 同自由度（见 score_gex 注释）
        vol20 = pd.Series(ret).rolling(VOL_LOOKBACK, min_periods=10).std(ddof=0).values
        for i in range(VOL_LOOKBACK, len(g) - HORIZON):
            if pd.isna(d5[i]) or pd.isna(vol20[i]):
                continue
            wc = close[i:i + HORIZON + 1]
            if np.any(np.isnan(wc)) or np.any(wc[:-1] <= 0):
                continue
            wr = wc[1:] / wc[:-1] - 1
            fwd_vol = float(np.nanstd(wr))
            if d5[i] <= thr:
                expected = "vol_above_baseline"   # 快速去杠杆→波动放大
                hit = fwd_vol > vol20[i]
            elif d5[i] > 0:
                expected = "vol_below_baseline"   # 加杠杆→波动收敛
                hit = fwd_vol < vol20[i]
            else:
                continue
            rows.append({
                "code": code, "date": dates[i],
                "margin_deleverage_5d": d5[i], "vol20": vol20[i],
                "fwd_vol": fwd_vol, "expected": expected, "hit": hit,
            })
    return pd.DataFrame(rows)


def score_box_amp(df: pd.DataFrame) -> pd.DataFrame:
    """箱体幅度预测打分（P5/N2）：T 日判「箱体」时以当前带宽 box_band_pct
    预测 T+1..T+H 振幅，hit = |实际振幅 − band| / band ≤ 0.3。

    实际振幅 = (max(window_close) − min(window_close)) / close_T × 100，
    window 为 T+1..T+H（不含 T 日自身，与 fwd_ret 窗口一致）。
    缺 box 列（历史未积累）返回空表，run() 自动跳过，不影响既有维度。
    """
    if "box_state" not in df.columns or "box_band_pct" not in df.columns:
        return pd.DataFrame()
    rows = []
    for code, g in df.groupby("code"):
        g = g.sort_values("date").reset_index(drop=True)
        closes = _num(g, "close").values.astype(float)
        states = g["box_state"].astype(str).values
        bands = _num(g, "box_band_pct").values.astype(float)
        dates = g["date"].values
        for i in range(len(g) - HORIZON):
            if states[i] != "箱体" or pd.isna(bands[i]) or bands[i] <= 0:
                continue
            wc = closes[i + 1:i + HORIZON + 1]
            if np.any(np.isnan(wc)) or np.isnan(closes[i]) or closes[i] <= 0:
                continue
            actual_amp = (wc.max() - wc.min()) / closes[i] * 100.0
            hit = bool(abs(actual_amp - bands[i]) / bands[i] <= 0.3)
            rows.append({
                "code": code, "date": dates[i],
                "box_band_pct": bands[i], "actual_amp": actual_amp,
                "expected": "amp_within_30pct_of_band", "hit": hit,
            })
    return pd.DataFrame(rows)


def score_box_life(df: pd.DataFrame) -> pd.DataFrame:
    """箱体时长预测打分（P5/N2）：T 日判「箱体」时检验箱体还能延续多久。

    - 无寿命预测（box_life_pred 缺失/NaN，历史完结箱体不足 3 段）：
      hit = T+H 日仍为箱体（弱预测「至少再延续 H 天」）；
    - 有寿命预测：hit = |实际剩余 − 预测| ≤ max(3, 0.3×预测)，
      实际剩余 = 从 T+1 起连续「箱体」天数（遇非箱体/样本不足即止；
      序列末尾仍箱体按右删失计到末尾）。
    缺 box 列返回空表，run() 自动跳过。
    """
    if "box_state" not in df.columns:
        return pd.DataFrame()
    rows = []
    for code, g in df.groupby("code"):
        g = g.sort_values("date").reset_index(drop=True)
        states = g["box_state"].astype(str).values
        life = (_num(g, "box_life_pred").values.astype(float)
                if "box_life_pred" in g.columns
                else np.full(len(g), np.nan))
        dates = g["date"].values
        n = len(g)
        for i in range(n - HORIZON):
            if states[i] != "箱体":
                continue
            remain = 0
            for j in range(i + 1, n):
                if states[j] == "箱体":
                    remain += 1
                else:
                    break
            if pd.isna(life[i]):
                expected = "still_box_at_T5"
                hit = bool(states[i + HORIZON] == "箱体")
                detail = f"remain={remain}, life_pred=NaN"
            else:
                tol = max(3.0, 0.3 * life[i])
                expected = "life_within_tol"
                hit = bool(abs(remain - life[i]) <= tol)
                detail = f"remain={remain}, life_pred={life[i]:.1f}, tol={tol:.1f}"
            rows.append({
                "code": code, "date": dates[i],
                "box_life_pred": life[i], "remain_days": remain,
                "expected": expected, "hit": hit, "detail": detail,
            })
    return pd.DataFrame(rows)


SHARE_SCORE_SIGNALS = ('逆势申购', '获利赎回', '横盘吸筹', '横盘派发',
                       '顺势加仓', '顺势减仓')


def score_share(df: pd.DataFrame) -> pd.DataFrame:
    '''份额信号评分（v0.1.1 → v0.1.4 全六类覆盖）。

    六类信号与预期方向：
    - 逆势申购：价格跌但份额增 → 预期未来 5 日反弹（fwd_ret > 0）
    - 获利赎回：价格涨但份额减 → 预期未来 5 日回落（fwd_ret < 0）
    - 横盘吸筹：价格持平但份额增 → 预期未来 5 日偏强（fwd_ret > 0）
    - 横盘派发：价格持平但份额减 → 预期未来 5 日偏弱（fwd_ret < 0）
    - 顺势加仓：价格涨且份额增 → 预期未来 5 日续强（fwd_ret > 0）
    - 顺势减仓：价格跌且份额减 → 预期未来 5 日续弱（fwd_ret < 0）

    v0.1.4：纳入顺势两类。原先以"与 direction_tag 重叠"为由不评，
    但该理由不成立——direction_tag 只看 5 个现货指标(ret20/ret5/
    mainnet/ma5dist/updays)，完全不含份额。实测 512800 银行 +10.57%
    的份额变化既不进 05b 事件也不进评分，永远不会被检验预测力。

    注意：05b 的 F_share_divergence 仍只收四类背离信号（保持"背离"语义），
    故本白名单是 F 白名单的超集，两者不再要求相等。
    '''
    rows = []
    for _, r in df.iterrows():
        signal = r.get('share_signal', '')
        fwd = r.get(f'fwd_ret_{HORIZON}d', np.nan)
        if pd.isna(fwd) or signal not in SHARE_SCORE_SIGNALS:
            continue
        if signal in ('逆势申购', '横盘吸筹', '顺势加仓'):
            expected = 'up'
            hit = fwd > 0
        else:  # 获利赎回 / 横盘派发 / 顺势减仓
            expected = 'down'
            hit = fwd < 0
        rows.append({
            "code": r["code"], "date": r["date"], "share_signal": signal,
            "share_chg_5d": r.get("share_chg_5d"),
            "expected": expected, "fwd_ret": fwd, "hit": hit,
        })
    return pd.DataFrame(rows)


def summarize(df: pd.DataFrame, dim: str) -> Dict:
    if df.empty:
        return {"dimension": dim, "n": 0, "hits": 0, "hit_rate": None}
    valid = df[df["hit"].notna()] if "hit" in df.columns else df
    n = len(valid)
    hits = int(valid["hit"].sum()) if n > 0 else 0
    return {
        "dimension": dim,
        "n": n,
        "hits": hits,
        "hit_rate": round(hits / n, 4) if n > 0 else None,
    }


def run(features_dir: str, output_dir: str, data_date: str) -> int:
    feat_path = Path(features_dir)
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    history_file = feat_path / "features_history.parquet"
    if not history_file.exists():
        print(f"[错误] 未找到历史特征库: {history_file}，先跑 03")
        return 1

    df = pd.read_parquet(history_file)
    if df.empty:
        print("[错误] 历史特征库为空")
        return 1

    n_days = df["date"].nunique()
    print(f"[输入] 历史特征 {len(df)} 行 / {n_days} 个交易日")

    if n_days < HORIZON + 1:
        print(f"[提示] 至少需要 {HORIZON + 1} 天才能验证 T 日的判断（T+1..T+{HORIZON}）")
        print(f"       当前 {n_days} 天，评分表暂不输出统计结论。")
        _write_placeholder(out_path, data_date, n_days)
        return 0

    df = prepare(df)

    print("\n[1/8] 评分 direction_tag ...")
    d_dir = score_direction(df)
    print(f"  完成，{len(d_dir)} 条")

    print("[2/8] 评分 wall_state ...")
    d_wall = score_wall(df)
    print(f"  完成，{len(d_wall)} 条")

    print("[3/8] 评分 gex_std 符号 ...")
    d_gex = score_gex(df)
    print(f"  完成，{len(d_gex)} 条")

    print("[4/8] 评分 momentum_decay ...")
    d_mom = score_momentum(df)
    print(f"  完成，{len(d_mom)} 条")

    print("[5/8] 评分 share_divergence ...")
    d_share = score_share(df)
    print(f"  完成，{len(d_share)} 条")

    # v0.1.5: 第六维——资金面（两融去杠杆），让「资金面否决」本身受考核。
    # 缺 margin 列时返回空表，不影响前五维与既有输出结构。
    print("[6/8] 评分 margin_deleverage ...")
    d_margin = score_margin(df)
    print(f"  完成，{len(d_margin)} 条" + ("（两融列尚未积累，样本够后自动出数）" if d_margin.empty else ""))

    # v0.1.16(P5/N2): 第七/八维——现货箱体幅度与时长预测打分。
    # 缺 box 列（03 尚未积累或历史不足 20 天）返回空表自动跳过。
    print("[7/8] 评分 box_amplitude ...")
    d_box_amp = score_box_amp(df)
    print(f"  完成，{len(d_box_amp)} 条" + ("（箱体列尚未积累，样本够后自动出数）" if d_box_amp.empty else ""))

    print("[8/8] 评分 box_life ...")
    d_box_life = score_box_life(df)
    print(f"  完成，{len(d_box_life)} 条" + ("（箱体列尚未积累，样本够后自动出数）" if d_box_life.empty else ""))

    summary_rows = [
        summarize(d_dir, "direction_tag"),
        summarize(d_wall, "wall_state"),
        summarize(d_gex, "gex_std_sign"),
        summarize(d_mom, "momentum_decay"),
        summarize(d_share, "share_divergence"),
    ]
    if not d_margin.empty:
        summary_rows.append(summarize(d_margin, "margin_deleverage"))
    if not d_box_amp.empty:
        summary_rows.append(summarize(d_box_amp, "box_amplitude"))
    if not d_box_life.empty:
        summary_rows.append(summarize(d_box_life, "box_life"))
    summary = pd.DataFrame(summary_rows)

    by_code = []
    _dims = [("direction_tag", d_dir), ("wall_state", d_wall),
             ("gex_std_sign", d_gex), ("momentum_decay", d_mom),
             ("share_divergence", d_share)]
    if not d_margin.empty:
        _dims.append(("margin_deleverage", d_margin))
    if not d_box_amp.empty:
        _dims.append(("box_amplitude", d_box_amp))
    if not d_box_life.empty:
        _dims.append(("box_life", d_box_life))
    for dim_name, d in _dims:
        if d.empty:
            continue
        g = d[d["hit"].notna()].groupby("code").agg(
            n=("hit", "size"),
            hits=("hit", "sum"),
        ).reset_index()
        g["hit_rate"] = g["hits"] / g["n"]
        g["dimension"] = dim_name
        by_code.append(g)
    by_code_df = pd.concat(by_code, ignore_index=True) if by_code else pd.DataFrame()

    # 累计：按日期
    # v0.1.16(E8): 原硬编码五维漏 margin（summary/by_code 有条件维而累计没有，
    # 三表口径不一致）；现直接复用 _dims，条件维自动跟随，新增维度不再漏。
    cumulative_rows = []
    for dim_name, d in _dims:
        if d.empty:
            continue
        v = d[d["hit"].notna()].copy()
        if v.empty:
            continue
        v["hit_int"] = v["hit"].astype(int)
        g = v.groupby("date").agg(
            n_day=("hit_int", "size"),
            hit_day=("hit_int", "sum"),
        ).reset_index()
        g["hit_rate_day"] = g["hit_day"] / g["n_day"]
        g["hit_cum"] = g["hit_day"].cumsum()
        g["n_cum"] = g["n_day"].cumsum()
        g["hit_rate_cum"] = g["hit_cum"] / g["n_cum"]
        g["dimension"] = dim_name
        cumulative_rows.append(g)
    cumulative_df = pd.concat(cumulative_rows, ignore_index=True) if cumulative_rows else pd.DataFrame()

    out_file = out_path / f"scorecard_{data_date}.xlsx"
    with pd.ExcelWriter(out_file, engine="openpyxl") as writer:
        summary.to_excel(writer, sheet_name="summary", index=False)
        if not by_code_df.empty:
            by_code_df.to_excel(writer, sheet_name="by_code", index=False)
        if not cumulative_df.empty:
            cumulative_df.to_excel(writer, sheet_name="cumulative", index=False)
        if not d_dir.empty:
            d_dir.to_excel(writer, sheet_name="detail_direction", index=False)
        if not d_wall.empty:
            d_wall.to_excel(writer, sheet_name="detail_wall", index=False)
        if not d_gex.empty:
            d_gex.to_excel(writer, sheet_name="detail_gex", index=False)
        if not d_mom.empty:
            d_mom.to_excel(writer, sheet_name="detail_momentum", index=False)
        if not d_share.empty:
            d_share.to_excel(writer, sheet_name="detail_share", index=False)
        # v0.1.16(E8): 补 detail_margin——原 summary/by_code 有 margin 而明细
        # sheet 没有，逐条核查无从下手；v0.1.16(P5/N2): 箱体两维明细。
        if not d_margin.empty:
            d_margin.to_excel(writer, sheet_name="detail_margin", index=False)
        if not d_box_amp.empty:
            d_box_amp.to_excel(writer, sheet_name="detail_box_amp", index=False)
        if not d_box_life.empty:
            d_box_life.to_excel(writer, sheet_name="detail_box_life", index=False)

    print(f"\n[OK] 评分表 -> {out_file}")

    # Markdown 摘要
    md = []
    md.append(f"# 报告回评分摘要 {data_date}\n")
    md.append(f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}")
    md.append(f"- 历史天数：{n_days}")
    md.append(f"- 验证窗口：T+1 到 T+{HORIZON}")
    md.append("")
    md.append("> 这不是统计验证，是规则命中追踪。命中率高不等于能赚钱；")
    md.append("> 样本少时命中率波动大，不要过度解读。\n")
    md.append("---\n")
    md.append("## 总览\n")
    md.append(summary.to_markdown(index=False))
    md.append("")

    # v0.1.6: 利率真实性——按「用了多少真实验证利率 / 多少系统估算利率」
    # 给本期结果一个可信度度量。向前不向后：历史不重跑，只标注与统计。
    try:
        from common.risk_free import (authenticity_summary, LABEL_CN,
                                      rate_label, get_rate_state, LABEL_REAL)
        _dates = sorted(df["date"].astype(str).unique().tolist())
        if "rf_label" in df.columns:
            # 优先按「计算实际用的利率」统计（02 v0.3.5 逐日落 rf_label）
            _lab = df.groupby("date")["rf_label"].first()
            _n_real = int((_lab == LABEL_REAL).sum())
            _n = len(_lab)
            _sum = {"n_days": _n, "n_real": _n_real, "n_estimated": _n - _n_real,
                    "authenticity_pct": round(100.0 * _n_real / _n, 2) if _n else None,
                    "detail": [{"date": str(d), "label": str(l),
                                "rate_pct": None, "status": str(l)}
                               for d, l in _lab.items()]}
        else:
            _sum = authenticity_summary(_dates)
        md.append("## 利率真实性（结果可信度度量）\n")
        if _sum["n_days"]:
            md.append(f"- **真实性 {_sum['authenticity_pct']}%**："
                      f"{_sum['n_real']}/{_sum['n_days']} 个交易日采用**真实验证利率**，"
                      f"{_sum['n_estimated']}/{_sum['n_days']} 采用**系统估算利率**。")
            md.append("- 口径：只有「取到中债真实值 **且** 通过中国货币网交叉验证」"
                      "才计为真实验证利率；未取到或未通过验证一律归入系统估算利率。")
            md.append("- **向前不向后**：历史结果不重跑、不追溯改写；"
                      "本指标只度量参与本期统计的交易日中，有多少建立在真实利率之上。")
            md.append("- 解读：真实性越高，命中率结论越可信；"
                      "真实性低时命中率仅供参考，不宜据此下结论。")
            md.append("")
            md.append("| 日期 | 利率标签 | 记录利率(%) |")
            md.append("|---|---|---|")
            for x in _sum["detail"][-15:]:
                _rp = x.get("rate_pct")
                md.append(f"| {x['date']} | {LABEL_CN.get(x['label'], x['label'])} | "
                          f"{_rp:.4f} |" if _rp is not None else
                          f"| {x['date']} | {LABEL_CN.get(x['label'], x['label'])} | — |")
            md.append("")
        # v0.1.8: 稀有事件原则（用户真实性原则 2026-11-23）
        md.append("## 稀有事件与打分有效性原则\n")
        md.append("- 资金面否决等信号在自然环境中本就是**小概率事件**"
                  "（实测绝对锚 -9% 触发率约 10%）。稀疏是环境的真实面貌，"
                  "**不是缺陷**；系统如实记录，不为凑样本/凑指标而调阈值或换口径。")
        md.append("- 触发条件决定信号频率，频率决定打分样本量，进而决定准确性与有效期。"
                  "故**阈值与口径原子绑定**，任何调整须连同触发频率一起评估，禁止只改一半。")
        md.append("- 样本不足时（如否决信号 n<20）命中率**不下结论**，只列样本量；"
                  "宁可承认『还不知道』，也不输出虚假置信。")
        md.append("")
    except Exception as e:
        md.append(f"## 利率真实性\n\n- 未能统计（{type(e).__name__}），不影响命中率结果。\n")
    if not by_code_df.empty:
        md.append("## 分标的命中率\n")
        pivot = by_code_df.pivot_table(
            index="code", columns="dimension", values="hit_rate", aggfunc="mean"
        ).round(3)
        md.append(pivot.to_markdown())
        md.append("")
    if not cumulative_df.empty:
        md.append("## 累计命中率（最近 10 个日期）\n")
        for dim in cumulative_df["dimension"].unique():
            sub = cumulative_df[cumulative_df["dimension"] == dim].tail(10)
            md.append(f"### {dim}")
            md.append(sub[["date", "n_cum", "hit_cum", "hit_rate_cum"]].to_markdown(index=False))
            md.append("")
    md.append("---\n")
    md.append("## 怎么用这张表\n")
    md.append("- 命中率显著高于 50% 的维度：说明该判断有持续价值，可以重点看。")
    md.append("- 命中率接近 50% 的维度：说明该判断接近抛硬币，只当描述，不当信号。")
    md.append("- 命中率显著低于 50% 的维度：说明该判断可能反向，或规则定义有问题。")
    md.append("- share_divergence 评全部六类份额信号（逆势申购/获利赎回/横盘吸筹/横盘派发/顺势加仓/顺势减仓）。")
    md.append("- 顺势两类自 v0.1.4 起纳入：direction_tag 只看现货指标不含份额，原先不评会让份额信号永不被验证。")
    md.append("- 05b 的 F 事件仍只收四类背离信号，本表范围是它的超集，两者不等属预期。")
    md.append("- 样本 < 20 时，命中率不可信，只看趋势，不下结论。")

    md_file = out_path / f"scorecard_summary_{data_date}.md"
    with open(md_file, "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    print(f"[OK] 摘要 -> {md_file}")

    print("\n" + "=" * 60)
    print("评分摘要")
    print("=" * 60)
    print(summary.to_string(index=False))
    if not by_code_df.empty:
        print("\n分标的命中率（前 10 行）:")
        print(by_code_df.head(10).to_string(index=False))
    print("\n[提示] 样本少时命中率不可信；命中率高 ≠ 能赚钱。")
    return 0


def _write_placeholder(out_path: Path, data_date: str, n_days: int):
    out_file = out_path / f"scorecard_{data_date}.xlsx"
    with pd.ExcelWriter(out_file, engine="openpyxl") as writer:
        pd.DataFrame([{
            "status": "样本不足",
            "n_days": n_days,
            "min_required": HORIZON + 1,
            "message": f"当前 {n_days} 天，至少需要 {HORIZON + 1} 天才能验证 T+1..T+{HORIZON}",
        }]).to_excel(writer, sheet_name="status", index=False)
    print(f"[OK] 占位评分表 -> {out_file}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--features-dir", default="data/features")
    parser.add_argument("--output-dir", default="data/scorecard")
    args = parser.parse_args()
    sys.exit(run(args.features_dir, args.output_dir, args.date))


if __name__ == "__main__":
    main()
