"""option_direction.py — 期权方向信号层（v0.1.0）

设计依据（用户 2026-11-29 明确定义）：
    目的：**通过期权的对冲属性判断市场近期对标的的看涨/看跌**，
    得到高确定性预测信号；波动大小只在得到信号后用于确认是否箱体震荡。

    顺序（不可颠倒）：
        ① 期权方向信号（Skew / PCR）→ 主
        ② 一致性 + 命中率过滤 → 高确定性
        ③ GEX 确认波动环境（箱体 or 突破）→ 辅助
        ④ 现货方向分降为参考（辅）

    确定性定义（乙+甲）：
        乙：多指标一致性——Skew 与 PCR 同向才采纳，背离则不出信号
        甲：历史命中率——该等级信号过去 5 日方向命中率

为什么必须先做这一步（系统原有缺陷）：
    原 `direction_score` 的 5 个投票字段全是现货指标
    （ret20/ret5/mainnet/ma5dist/updays），**没有任何期权信息**。
    而期权 GEX 只进了"机制牵制/放大"标签，那是波动属性，不是方向。
    即：系统的方向判断实质是"追涨杀跌"，期权只用来描述波动。
    本模块补上"期权判方向"这一层。

关键约束（避免重犯 Simpson 悖论）：
    **所有分位必须按标的自己算**，不能用绝对阈值。
    实测依据：near_skew 均值 510050=-0.050、510500=+0.073（**符号相反**）；
    near_pcr 均值 159915=0.490、510500=0.728（相差一倍）。
    若用统一阈值，510050 会永远看涨、510500 会永远看跌。

分位计算方式：
    优先滚动窗口（默认 20 日），不足时用扩展窗口（从首日累计）。
    不足 min_days 时判"样本不足"，不出信号——宁可空仓。
"""
from __future__ import annotations

import numpy as np
import pandas as pd

SCRIPT_VERSION = "0.1.1"

MODULE_INFO = {
    "name": "option_direction.py",
    "version": SCRIPT_VERSION,
    "purpose": "期权方向信号：Skew/PCR 一致性 + 命中率过滤 + GEX 波动确认",
    "inputs": ["features_pct_{date}.parquet 中的 near_skew/near_pcr/proxy_skew/proxy_pcr/near_gex"],
    "outputs": ["期权方向分、确定性等级、波动确认"],
    "key_functions": [
        "compute_percentile_by_code", "option_direction_score",
        "grade_signal", "confirm_regime", "evaluate_hit_rate",
        "build_signal_history", "_pct_in_series",
    ],
    "known_pitfalls": [
        "分位必须按标的算，绝对阈值会因标的量纲差异导致永久单边",
        "B区用 proxy_skew/proxy_pcr，是代理值，可信度低于A区自身值",
        "样本 < min_days 时不出信号（宁可空仓，不瞎猜）",
        "阈值 30/70 是经验起点，等命中率验证后可校准",
        "v0.1.1(E6): 回放分位与实时统一口径——严格小于+滚动20窗+min_history门槛；"
        "原回放用<=且全历史，分位系统性偏高且随样本变长钝化，回放命中率与实时信号不可比",
        "v0.1.1(E11): 回放PCR票改用PCR_DIR_LOW；原误传SKEW_DIR_LOW，两常量现同值未显错，"
        "单独校准PCR语义时会静默出错",
        "v0.1.1(E13): fwd5按全市场交易日历reindex对齐后shift(-5)；"
        "原在剔残日后的行序上位移，残日夹在中间时前移5行实际跨超过5个交易日",
    ],
}

# ============================================================
# 配置（可调，但每一项都要标明依据）
# ============================================================

# 分位阈值：低于 LOW 视为"低分位"，高于 HIGH 视为"高分位"
# ⚠ 这两个数是经验起点，当前 15 天样本不足以校准。
#    待命中率验证累积到 60 天后应按实证结果调整。
PCT_LOW = 30.0
PCT_HIGH = 70.0

# 滚动窗口（不足则回退扩展窗口）
ROLL_WINDOW = 20

# 出信号所需最小样本
MIN_DAYS = 10

# 分位可信所需的最小历史点数（v0.1.1 新增，关键）
#
# 实测教训：仅 13 个历史点时，pcr_pct 频繁出现 0.0 / 93.8，
# 那是"13 天里最小/最大"，不是真正的极端位置。
# 结果 510300 在 11-23、11-24 连报"两票一致看涨"，属虚假信号。
#
# 统计上，要让"分位≤30%"有意义的判定，至少需要能容纳
# 阈值两侧若干观测点。取 20 作为可信下限：
#   - 少于 20 个点：不算分位，直接标"分位不可信"
#   - 20~60 个点：分位可算，但报告标注"样本偏少"
#   - 60 个点以上：分位可信
PCT_MIN_HISTORY = 20

# 方向语义：
#   Skew = 防跌险相对防涨险的贵贱。Skew 低 = 防跌便宜 = 市场不怕跌 = 看涨
#   PCR  = 看跌持仓 ÷ 看涨持仓。PCR 低 = 看跌少 = 看涨
# 故两者都是"分位低 → 看涨"，方向一致可直接相加。
SKEW_DIR_LOW = "bull"     # 低分位 → 看涨
PCR_DIR_LOW = "bull"      # 低分位 → 看涨

# 确定性等级
GRADE_CN = {
    "A": "★★★ 高确定性",
    "B": "★★  中等（期权领先候选）",
    "C": "★   弱（单指标）",
    "D": "—   无信号（指标背离或分位居中）",
    "X": "?   样本不足",
}


# ============================================================
# 分位计算（按标的，避免跨标量纲污染）
# ============================================================

def compute_percentile_by_code(df: pd.DataFrame, col: str,
                               window: int = ROLL_WINDOW,
                               min_history: int = PCT_MIN_HISTORY) -> pd.Series:
    """按标的计算滚动分位（0~100）。历史不足 min_history 时返回 NaN。

    为什么按标的：实测 near_skew 在不同标的上符号相反
    （510050 均值为负、510500 为正），用全局阈值会永久单边。

    为什么设 min_history 硬门槛（v0.1.1）：
    仅 13 个点时，分位频繁出现 0.0 / 93.8——那是"13 天里最小/最大"，
    不是真正的极端位置，会产生大量虚假"一致看涨/看跌"信号。
    **宁可不出信号，也不出假信号。**
    """
    out = pd.Series(np.nan, index=df.index, dtype=float)
    if col not in df.columns or "code" not in df.columns:
        return out
    d = df.copy()
    d["date"] = d["date"].astype(str)
    d["_v"] = pd.to_numeric(d[col], errors="coerce")

    for code, g in d.groupby("code"):
        g = g.sort_values("date")
        v = g["_v"]
        res = []
        for i in range(len(v)):
            cur = v.iloc[i]
            if pd.isna(cur):
                res.append(np.nan)
                continue
            hist = v.iloc[:i + 1].dropna()
            # 硬门槛：历史点数不足，不给分位（不瞎算）
            if len(hist) < min_history:
                res.append(np.nan)
                continue
            if len(hist) > window:
                hist = hist.iloc[-window:]
            pct = (hist < cur).sum() / len(hist) * 100.0
            res.append(float(pct))
        out.loc[g.index] = res
    return out


def _vote_from_pct(pct, low_dir: str) -> str:
    """把分位转成票：bull / bear / abstain（弃权）。"""
    if pct is None or not np.isfinite(pct):
        return "abstain"
    if pct <= PCT_LOW:
        return low_dir
    if pct >= PCT_HIGH:
        return "bear" if low_dir == "bull" else "bull"
    return "abstain"


# ============================================================
# 期权方向分（主）
# ============================================================

def option_direction_score(row: dict, is_a: bool) -> dict:
    """对单行算期权方向分。

    参数：
        row : 含分位列的字典/Series
              A区需要 skew_pct / pcr_pct（near_skew / near_pcr 的分位）
              B区用 proxy_skew_pct / proxy_pcr_pct
        is_a: 是否 A 区（自带期权）

    返回 dict：
        skew_pct / pcr_pct：两个分位
        skew_vote / pcr_vote：各自的票
        direction：bull / bear / flat
        consistency：一致 / 背离 / 部分 / 无
        n_valid：有效票数
        note：说明
    """
    prefix = "" if is_a else "proxy_"
    sk = row.get(f"{prefix}skew_pct")
    pc = row.get(f"{prefix}pcr_pct")

    sk = float(sk) if sk is not None and pd.notna(sk) else None
    pc = float(pc) if pc is not None and pd.notna(pc) else None

    sv = _vote_from_pct(sk, SKEW_DIR_LOW)
    pv = _vote_from_pct(pc, PCR_DIR_LOW)

    votes = [v for v in (sv, pv) if v != "abstain"]
    n_valid = len(votes)

    if n_valid == 0:
        direction, consist = "flat", "无"
        note = "两个指标分位均居中或缺失，不构成方向"
    elif n_valid == 1:
        direction = votes[0]
        consist = "部分"
        note = f"仅 {1} 票有效（另一指标弃权）"
    else:
        if votes[0] == votes[1]:
            direction, consist = votes[0], "一致"
            note = "Skew 与 PCR 同向"
        else:
            direction, consist = "flat", "背离"
            note = "Skew 与 PCR 背离，**宁可不出信号**"

    return {
        "skew_pct": sk, "pcr_pct": pc,
        "skew_vote": sv, "pcr_vote": pv,
        "direction": direction,
        "consistency": consist,
        "n_valid": n_valid,
        "note": note,
    }


def grade_signal(opt: dict, spot_tag: str = "", gex=None,
                 min_days_ok: bool = True) -> dict:
    """确定性分级（乙：一致性为主；甲由 evaluate_hit_rate 另行给出）。

    等级：
        A ★★★  期权两票同向 + 现货方向同向
        B ★★    期权两票同向，现货不同向（**这是"期权领先"的候选**）
        C ★     仅一票有效
        D —     背离或居中，不出信号
        X ?     样本不足
    """
    if not min_days_ok:
        return {"grade": "X", "desc": GRADE_CN["X"], "reason": "历史样本不足，无法算分位"}

    consist = opt.get("consistency")
    direction = opt.get("direction")

    if consist == "背离":
        return {"grade": "D", "desc": GRADE_CN["D"],
                "reason": "Skew 与 PCR 背离，不采纳"}
    if consist == "无" or direction == "flat":
        return {"grade": "D", "desc": GRADE_CN["D"],
                "reason": "两指标分位居中，无明确方向"}

    # 现货方向是否同向
    spot_dir = ""
    if spot_tag:
        if "偏强" in str(spot_tag):
            spot_dir = "bull"
        elif "偏弱" in str(spot_tag):
            spot_dir = "bear"

    if consist == "一致":
        if spot_dir and spot_dir == direction:
            return {"grade": "A", "desc": GRADE_CN["A"],
                    "reason": "期权两票同向，且现货方向一致"}
        return {"grade": "B", "desc": GRADE_CN["B"],
                "reason": ("期权两票同向，现货未确认"
                           if not spot_dir or spot_dir != direction
                           else "期权两票同向")}

    # 部分
    return {"grade": "C", "desc": GRADE_CN["C"],
            "reason": "仅一个期权指标有效，证据弱"}


# ============================================================
# 波动确认（第③步，辅助，不主导方向）
# ============================================================

def confirm_regime(gex) -> dict:
    """用 GEX 确认波动环境——只在**已有方向信号之后**使用。

    用户原意：「波动大小只是在得到信号以后确认价格是不是进入箱体震荡」。
    故本函数不产出方向，只描述环境。
    """
    try:
        g = float(gex) if gex is not None and pd.notna(gex) else None
    except Exception:
        g = None
    if g is None:
        return {"regime": "unknown", "text": "GEX 缺失，无法确认波动环境"}
    if g > 0:
        return {"regime": "range",
                "text": "正GEX=对冲盘压波动，倾向箱体（高抛低吸环境，不宜追趋势）"}
    if g < 0:
        return {"regime": "trend",
                "text": "负GEX=对冲盘放大波动，倾向突破（顺势但需防急反转）"}
    return {"regime": "neutral", "text": "GEX 为零，环境中性"}


# ============================================================
# 命中率验证（甲）
# ============================================================

def evaluate_hit_rate(df: pd.DataFrame, min_per_grade: int = 20) -> pd.DataFrame:
    """按确定性等级统计历史命中率（甲）。

    命中定义：信号方向与未来 5 日收益方向一致。
        看涨且 fwd5 > 0 → 命中
        看跌且 fwd5 < 0 → 命中

    ⚠ 样本不足时如实标注，不给"命中率"数字误导。
    """
    if df.empty:
        return pd.DataFrame()
    d = df.copy()
    need = {"grade", "direction", "fwd5"}
    if not need.issubset(d.columns):
        return pd.DataFrame()

    rows = []
    for grade, g in d.groupby("grade"):
        sub = g[g["direction"].isin(["bull", "bear"])].dropna(subset=["fwd5"])
        n = len(sub)
        if n == 0:
            rows.append({"grade": grade, "n": 0, "hit_rate": None,
                         "status": "无样本"})
            continue
        hits = ((sub["direction"] == "bull") & (sub["fwd5"] > 0)) | \
               ((sub["direction"] == "bear") & (sub["fwd5"] < 0))
        hr = float(hits.sum() / n * 100)
        if n < min_per_grade:
            status = f"样本不足（{n}<{min_per_grade}）"
        else:
            status = "可用"
        rows.append({"grade": grade, "n": n, "hit_rate": round(hr, 1),
                     "status": status})
    return pd.DataFrame(rows).sort_values("grade")


# ============================================================
# 历史信号追踪（v0.2.0 新增，2026-11-29）
#
# 目的：evaluate_hit_rate 需要 grade/direction/fwd5 三列，但 features 表
#       从来没存过这三列——该函数此前等于从未被真正调用过。
#       本段负责把历史逐日"回放"，现场算出这三列，再交给 evaluate_hit_rate。
#
# 关键约束：
#   - 分位必须**逐日向前看**，只用当日及之前的历史，绝不能用到未来数据。
#     否则命中率会被未来信息污染，得到虚高的假结果。
#   - fwd5 用 close 推算未来 5 个交易日收益，末尾 5 天无 fwd5 属正常。
# ============================================================

# 命中率验证所需的最小样本（每档）
HIT_MIN_PER_GRADE = 20


def _spot_tag_from_row(row) -> str:
    """从行内取现货方向标签（用于 A/B 级判定）。"""
    v = row.get("direction_tag")
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    return str(v)


def _pct_in_series(series: pd.Series, value,
                   window: int = ROLL_WINDOW,
                   min_history: int = PCT_MIN_HISTORY) -> float:
    """value 在 series 中的百分位（0-100）。value 为 NaN 时返 NaN。

    v0.1.1(E6)：与实时路径 compute_percentile_by_code 统一口径——
      1. 严格小于（<）：原 <= 把当日自身计入分子，分位系统性偏高
         100/n，临界值 30/70 两侧的票会与实时路径不一致；
      2. 滚动 window 窗：原用全历史，样本越长分位越钝化，
         与实时"近 20 日相对位置"的语义不符；
      3. min_history 硬门槛：有效点不足时返回 NaN，不瞎算。
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return float("nan")
    s = pd.to_numeric(series, errors="coerce").dropna()
    if len(s) < min_history:
        return float("nan")
    if len(s) > window:
        s = s.iloc[-window:]
    return float((s < float(value)).sum() / len(s) * 100.0)


def build_signal_history(hist: pd.DataFrame,
                         min_points: int = None) -> pd.DataFrame:
    """回放历史，逐日重新计算期权方向信号，产出可评估的样本表。

    参数：
        hist: 需含 code / date / close / near_skew / near_pcr /
              proxy_skew / proxy_pcr / has_option / direction_tag
        min_points: 分位可信所需历史点数，默认取 PCT_MIN_HISTORY

    返回列：
        code, date, is_a, direction, consistency, grade, close, fwd5, hit
        （fwd5/hit 在末尾 5 个交易日为空，属正常）

    设计要点（防止前视偏差）：
        对每一天 D、每个标的 C，只用 date <= D 的数据算 C 在 D 的分位。
        逐行切片 past = g.iloc[:pos+1]，天然不含未来数据。

    v0.1.1 口径统一（E6/E11/E13）：
        - 分位与实时路径同口径：严格小于 + 滚动 20 窗 + min_history 门槛；
        - PCR 票用 PCR_DIR_LOW（原误用 SKEW_DIR_LOW）；
        - fwd5 按全市场交易日历 reindex 对齐后再 shift(-5)，
          剔除残日不再导致跨期错位。
    """
    if hist is None or hist.empty:
        return pd.DataFrame()

    need = {"code", "date", "close"}
    if not need.issubset(hist.columns):
        return pd.DataFrame()

    mp = PCT_MIN_HISTORY if min_points is None else min_points
    d = hist.copy()
    d["date"] = d["date"].astype(str)

    # ⚠ 必须先去重（2026-11-29 实测教训）：
    # features_pct_{date}.parquet 是**累积快照**——每个文件都含全部历史，
    # 而不是只含当日。若调用方把多个文件 concat 起来，同一 (code,date)
    # 会重复 7~16 次，导致"历史 20 个点"其实只有 2~3 个不同日期，
    # PCT_MIN_HISTORY 门槛形同虚设，分位与命中率全部失真
    # （实测曾算出 bull 命中率 19% 这种假结果）。
    # 06r 的 _load_today 已有 drop_duplicates，此处自行再做一次，
    # 保证无论调用方怎么拼接都得到同一份数据。
    d = d.drop_duplicates(subset=["date", "code"], keep="last")
    d = d.sort_values(["code", "date"]).reset_index(drop=True)

    # ⚠ 剔除"残日"（2026-11-30 实测教训，用户指出）：
    # raw 里已删除的不完整日期，其下游产物可能仍残留在 features 目录
    # （实测 20261106 的 near_skew 全空、near_atm_iv 全空，只有 close 完整）。
    # 若把它计入历史序列，会出现两个后果：
    #   1) 天数虚增——显示 16 天，实际有效只有 15 天；
    #   2) 更严重：分位门槛按 len(past) 计数，残日不贡献任何有效观测，
    #      等于**用空数据提前放行**，让 PCT_MIN_HISTORY 比看起来更早被满足，
    #      最终产出假信号。
    #
    # 判定口径：该标的方向指标列（A区 near_skew / B区 proxy_skew）为空，
    # 即视为无效日，直接从该标的的历史序列中剔除——不是记为 NaN 占位。
    # 因为占位会让"第 N 个观测"与"第 N 行"错位，分位分母仍然失真。
    # E13（v0.1.1）：剔残日**之前**先留一份全量副本，供 fwd5 按真实
    # 交易日历对齐——残日只是期权指标缺失，close 仍完整，且它本身
    # 是真实交易日，必须留在收益日历里。
    d_all = d

    keep = []
    for code, g in d.groupby("code", sort=False):
        is_a = bool(int(g["has_option"].iloc[0])) if "has_option" in g.columns \
            else False
        col = "near_skew" if is_a else "proxy_skew"
        if col in g.columns:
            keep.append(g[g[col].notna()])
        else:
            keep.append(g)
    d = pd.concat(keep, ignore_index=True) if keep else d.iloc[0:0]
    d = d.sort_values(["code", "date"]).reset_index(drop=True)
    if d.empty:
        return pd.DataFrame()

    # 未来 5 日收益：E13 修复（v0.1.1）——按交易日历对齐再位移。
    # 原实现在剔除残日后的行序上 shift(-5)：残日夹在中间时，
    # "前移 5 行"实际跨过超过 5 个交易日，命中率被跨期收益污染。
    # 现以去重后（剔残日前）全体日期并集为日历，用各标的全量 close
    # reindex 到完整日历，shift(-5) 后再取回有效日：
    #   - 跨残日仍按真实交易日数计 5 日；
    #   - 日历末尾不足 5 日 → fwd5 为 NaN，宁缺毋错。
    calendar = sorted(d_all["date"].unique())
    d["fwd5"] = np.nan
    for _code, g in d.groupby("code", sort=False):
        idx = g.index
        g_all = d_all[d_all["code"] == _code]
        c_full = pd.Series(
            pd.to_numeric(g_all["close"], errors="coerce").values,
            index=g_all["date"].values).reindex(calendar)
        fwd_full = (c_full.shift(-5) - c_full) / c_full * 100.0
        d.loc[idx, "fwd5"] = fwd_full.reindex(g["date"].values).values

    rows = []
    for code, g in d.groupby("code", sort=False):
        g = g.sort_values("date")
        is_a = bool(int(g["has_option"].iloc[0])) if "has_option" in g.columns \
            else False
        skew_col = "near_skew" if is_a else "proxy_skew"
        pcr_col = "near_pcr" if is_a else "proxy_pcr"

        for pos in range(len(g)):
            row = g.iloc[pos]
            # 只用当日及之前的历史（pos+1 条）算分位，杜绝前视偏差
            past = g.iloc[: pos + 1]
            if len(past) < mp:
                rows.append({
                    "code": code, "date": row["date"], "is_a": is_a,
                    "direction": "flat", "consistency": "无",
                    "grade": "X", "close": row.get("close"),
                    "fwd5": row.get("fwd5"), "hit": np.nan,
                })
                continue

            skew_pct = _pct_in_series(
                past[skew_col] if skew_col in past.columns else pd.Series(dtype=float),
                row.get(skew_col))
            pcr_pct = _pct_in_series(
                past[pcr_col] if pcr_col in past.columns else pd.Series(dtype=float),
                row.get(pcr_col))
            sk_v = _vote_from_pct(skew_pct, SKEW_DIR_LOW)
            # E11 修复（v0.1.1）：PCR 票必须用 PCR_DIR_LOW。
            # 原误传 SKEW_DIR_LOW，当前两常量恰好同值("bull")未显错，
            # 但一旦单独校准 PCR 语义就会静默出错方向。
            pc_v = _vote_from_pct(pcr_pct, PCR_DIR_LOW)

            n_valid = sum(1 for v in (sk_v, pc_v) if v != "abstain")
            if n_valid == 2 and sk_v == pc_v:
                direction, consist = sk_v, "一致"
            elif n_valid == 2:
                direction, consist = "flat", "背离"
            elif n_valid == 1:
                direction = sk_v if sk_v != "abstain" else pc_v
                consist = "部分"
            else:
                direction, consist = "flat", "无"

            gd = grade_signal(
                {"direction": direction, "consistency": consist},
                spot_tag=_spot_tag_from_row(row),
                min_days_ok=True,
            )
            fwd5 = row.get("fwd5")
            hit = np.nan
            if direction in ("bull", "bear") and pd.notna(fwd5):
                hit = 1 if ((direction == "bull" and fwd5 > 0) or
                            (direction == "bear" and fwd5 < 0)) else 0
            rows.append({
                "code": code, "date": row["date"], "is_a": is_a,
                "direction": direction, "consistency": consist,
                "grade": gd.get("grade", "X"), "close": row.get("close"),
                "fwd5": fwd5, "hit": hit,
            })

    return pd.DataFrame(rows)


def summarize_signal_tracking(samples: pd.DataFrame,
                              min_per_grade: int = None) -> dict:
    """把历史样本汇总成"追踪统计"，供解读报告呈现。

    返回 dict：
        total_days   历史交易日数
        n_rows       样本总行数
        by_grade     [{grade, n_signal, n_valid, hit_rate, status}]
        pending      还差多少才能验证
        ready        是否已有等级达到可验证样本量
    """
    mp = HIT_MIN_PER_GRADE if min_per_grade is None else min_per_grade
    out = {"total_days": 0, "n_rows": 0, "by_grade": [],
           "pending": "", "ready": False}
    if samples is None or samples.empty:
        out["pending"] = "无历史样本"
        return out

    out["total_days"] = int(samples["date"].nunique())
    out["n_rows"] = int(len(samples))

    sig = samples[samples["direction"].isin(["bull", "bear"])]
    rows = []
    any_ready = False
    for grade in ["A", "B", "C"]:          # D/X 本就不产信号，不列入追踪
        g = sig[sig["grade"] == grade]
        n_signal = int(len(g))
        v = g.dropna(subset=["hit"])
        n_valid = int(len(v))
        if n_valid == 0:
            hr, status = None, ("无样本" if n_signal == 0 else "待满5日出结果")
        else:
            hr = round(float(v["hit"].sum()) / n_valid * 100.0, 1)
            if n_valid < mp:
                status = f"样本不足（{n_valid}/{mp}）"
            else:
                status = "可验证"
                any_ready = True
        rows.append({"grade": grade, "n_signal": n_signal,
                     "n_valid": n_valid, "hit_rate": hr, "status": status})
    out["by_grade"] = rows
    out["ready"] = any_ready

    if any_ready:
        out["pending"] = "已有等级达到可验证样本量"
    else:
        gaps = [mp - r["n_valid"] for r in rows]
        need = min(gaps) if gaps else mp
        out["pending"] = f"距最少等级可验证还差 {need} 条有效样本"
    return out
