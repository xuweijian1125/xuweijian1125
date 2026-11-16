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

SCRIPT_VERSION = "0.1.4"

HORIZON = 5
VOL_LOOKBACK = 20
# ============ MODULE_INFO（update_map.py 读取，勿删）============
MODULE_INFO = {
    "name": "07_scorecard.py",
    "version": "0.1.4",
    "inputs": ["data/features/features_history.parquet"],
    "outputs": [
        "data/scorecard/scorecard_{date}.xlsx",
        "data/scorecard/scorecard_summary_{date}.md",
    ],
    "key_functions": [
        "prepare", "score_direction", "score_wall",
        "score_gex", "score_momentum", "score_share", "summarize",
    ],
    "known_pitfalls": [
        "需要至少6天数据(T+1到T+5验证)，不足只输出status占位",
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

    return df


def score_direction(df: pd.DataFrame) -> pd.DataFrame:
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
        vol20 = pd.Series(ret).rolling(VOL_LOOKBACK, min_periods=10).std().values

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

    print("\n[1/5] 评分 direction_tag ...")
    d_dir = score_direction(df)
    print(f"  完成，{len(d_dir)} 条")

    print("[2/5] 评分 wall_state ...")
    d_wall = score_wall(df)
    print(f"  完成，{len(d_wall)} 条")

    print("[3/5] 评分 gex_std 符号 ...")
    d_gex = score_gex(df)
    print(f"  完成，{len(d_gex)} 条")

    print("[4/5] 评分 momentum_decay ...")
    d_mom = score_momentum(df)
    print(f"  完成，{len(d_mom)} 条")

    print("[5/5] 评分 share_divergence ...")
    d_share = score_share(df)
    print(f"  完成，{len(d_share)} 条")

    summary_rows = [
        summarize(d_dir, "direction_tag"),
        summarize(d_wall, "wall_state"),
        summarize(d_gex, "gex_std_sign"),
        summarize(d_mom, "momentum_decay"),
        summarize(d_share, "share_divergence"),
    ]
    summary = pd.DataFrame(summary_rows)

    by_code = []
    for dim_name, d in [("direction_tag", d_dir), ("wall_state", d_wall),
                         ("gex_std_sign", d_gex), ("momentum_decay", d_mom),
                         ("share_divergence", d_share)]:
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
    cumulative_rows = []
    for dim_name, d in [("direction_tag", d_dir), ("wall_state", d_wall),
                         ("gex_std_sign", d_gex), ("momentum_decay", d_mom),
                         ("share_divergence", d_share)]:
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
