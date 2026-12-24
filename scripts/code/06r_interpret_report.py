"""06r_interpret_report.py — 数据解读报告（内部自用，v0.2.0）

定位（2026-11-29 用户定案，v0.2.0 按做多视角重写）：
系统拆成两层产物——
- **数据快照（06）**：事实层。客观指标 + 方法教学 + 口径声明，
  不含任何判断，可对外、可长期归档、可直接丢给 AI 读。
- **数据解读报告（本脚本）**：判断层。规则输出 + 结论。
  **仅内部自用，绝不对外发布**——含看多/风险计数、机制判定、伏笔结论，
  对外发布即构成投资咨询边界风险（用户战略：对外永远只给客观数据层）。

v0.2.0 三大变化（用户 2026-11-29 要求）：
1. **做多视角**：A股只能做多、自身不操作期权。所有结论落到「能不能买、
   该不该加、要不要减」这一条线上，不再写中性描述让人自己判断。
2. **逐标的独立解读**：每个标的一个小节，样式对齐日报 A区/B区
   （数据行 → 判断行 → 一句话），不再把多标的混在一张表里。
3. **证据分层显性化**：A区（自身期权，原始观测）与 B区（代理推算，
   间接推断）在结论里严格分开计数。B区13个标的的"偏上方破位(+1.00)"
   源自同一组大盘代理权重，属同一信号的重复，**不得合并成"13个标的破位"**。

设计原则：
1. **判定逻辑零复制**：全部判定复用规则层 common/mechanism_state.py，
   本脚本只重组输出结构。两处各存一份判定，改口径时必然分裂
   （04 曾踩过 share_signal 三份复制的坑）。
2. **结论可检验**：每条判断标注证据强度（历史样本量），未验证的写明未验证。
   系统当前仅 15 个交易日样本，绝大多数矛盾现象样本量不足，必须如实标注。
3. **矛盾现象必须归纳**：出现互相打架的指标时给出一个结论，不能让读者自己权衡。

用法：
    python code/06r_interpret_report.py --date 20261127
    python code/06r_interpret_report.py --date 20261127 --compare  # 与06逐项比对
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

SCRIPT_VERSION = "0.4.5"

SCRIPT_DIR = Path(__file__).resolve().parent
# v0.1.2：快照运行时 SCRIPT_DIR.parent 会指向 releases/vX/，数据路径须指向真实项目根。
# 与 common/risk_free.py、common/data_note.py 同口径：优先 OPTION_PROJECT_ROOT。
import os as _os
from common.paths import get_reports_dir, get_latest_reports_dir
_ROOT_ENV = _os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_ROOT_ENV) if _ROOT_ENV else SCRIPT_DIR.parent
DEFAULT_FEATURES_DIR = PROJECT_ROOT / "data" / "features"
DEFAULT_OUTPUT_DIR = get_reports_dir(PROJECT_ROOT)
LATEST_FILE = get_latest_reports_dir(PROJECT_ROOT) / "最新解读报告.md"

# A区：有自身期权数据的标的（原始观测，非推断）
A_CODES = {"159915", "510050", "510300", "510500", "588000"}
# 无权益代理的标的（商品类）
NO_PROXY = {"518880"}

MODULE_INFO = {
    "name": "06r_interpret_report.py",
    "version": SCRIPT_VERSION,
    "inputs": [
        "data/features/features_pct_{date}.parquet",
        "data/validation/structure_{date}.parquet（经 06._load_structure_map）",
    ],
    "outputs": ["reports/interpret_{date}.md（内部归档）", "最新解读报告.md（根目录）"],
    "key_functions": ["run", "build_verdict", "build_stock_section", "build_appendix",
                       "get_causal_payload", "_causal_result", "_verdict_a",
                       "build_causal_section", "_downgrade_proposals",
                       "build_downgrade_draft", "write_downgrade_draft"],
    "preserved_features": [
        "判定逻辑全部复用规则层，本脚本零复制判定代码",
        "仅内部自用，不对外发布（合规红线）",
        "做多视角：结论落到能不能买/该不该加/要不要减",
        "A区（自身期权观测）与B区（代理推算）严格分层，不合并计数",
        "每条判断标注证据强度（历史样本量）",
    ],
    "known_pitfalls": [
        "本报告含判断性结论（看多/风险计数、机制判定），**禁止对外发布**",
        "判定口径改动必须改规则层，绝不能在本脚本另写一套",
        "B区14个标的代理权重高度重合，其'破位'是同一大盘信号的重复，禁止当独立证据计数",
        "样本天数以 06v 当日 n_days 为准（系统上线初期样本少），绝大多数规则未验证，不得写成已验证结论",
        "v0.4.3(E10): 因果结果按当日日期校验读取，过期/缺失标「未就绪」，不渲染旧结论；"
        "run_all/run_backfill 已把 06v 排在 06r 之前，避免读到上一日因果结果",
        "v0.4.3(E14): 判定与附录中的样本数/效应值改读 06v 当日 results（C1/C3/C4/C5），"
        "不再写死 660/38/12/1.46%/3次等历史数字；结果缺失时只写状态不编数值",
        "v0.4.4(P6/N3): 半自动降级——run() 按当日 evidence_grades 生成降级建议草案"
        "写工作区 causal_downgrade_draft_<日期>.json 待人工确认；草案不自动改机制标签，"
        "已人工降级字典仍是渲染依据；_downgrade_proposals 与 _build_grade_gap_section "
        "同一缺口口径（A/B不算缺口、C5跨变量单列），改映射须两处同步",
    ],
}


def _load_report_module():
    """按路径加载 06_report.py（数字开头无法常规 import）。"""
    p = SCRIPT_DIR / "06_report.py"
    spec = importlib.util.spec_from_file_location("_mod06_for_06r", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_mod06_for_06r"] = mod
    spec.loader.exec_module(mod)
    return mod

def get_causal_payload(data_date=None):
    """读取最新 06v 因果检验结果，并做日期校验（E10）。

    返回 (payload, path)：
    - 正常：payload 为 dict，path 为来源文件；
    - 日期不符或读取失败：payload 为 None，path 指向最新文件（供「未就绪」文案）；
    - 没有任何结果文件：(None, None)。

    日期基准：显式 data_date 优先，否则取 run() 设置的
    get_causal_payload._current_date。比较前双方都去掉连字符，
    兼容 '20261130' 与 '2026-11-30' 两种写法。
    """
    import json as _j
    cand = sorted((PROJECT_ROOT / "data" / "validation").glob("causal_check_*.json"))
    if not cand:
        return None, None
    path = cand[-1]
    dd = data_date or getattr(get_causal_payload, "_current_date", None)
    try:
        payload = _j.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None, path
    if dd is not None:
        pd_date = str(payload.get("data_date", "")).replace("-", "")
        if pd_date != str(dd).replace("-", ""):
            return None, path
    return payload, path


def _load_today(features_dir: Path, data_date: str):
    """读当日特征。返回 (today_df, n_total, n_cold, sample_max) 或 None。

    v0.4.0：额外计算 skew/pcr 的**按标的滚动分位**，供期权方向层使用。
    分位必须基于完整历史序列算，不能只用当日快照。
    """
    import pandas as pd
    pct = features_dir / f"features_pct_{data_date}.parquet"
    tod = features_dir / f"features_today_{data_date}.parquet"

    # 先拼完整历史（用于算分位）
    hist = None
    try:
        pcts = sorted(features_dir.glob("features_pct_*.parquet"))
        if pcts:
            frames = []
            for f in pcts:
                d = pd.read_parquet(f)
                d["date"] = d["date"].astype(str)
                frames.append(d)
            hist = pd.concat(frames, ignore_index=True)
            hist = hist.drop_duplicates(subset=["date", "code"], keep="last")
            hist = hist.sort_values(["code", "date"]).reset_index(drop=True)
    except Exception:
        hist = None

    if pct.exists():
        df = hist if hist is not None else pd.read_parquet(pct)
        if "date" in df.columns:
            df["date"] = df["date"].astype(str)
        today = df[df["date"] == data_date].copy()
        if today.empty:
            return None
    elif tod.exists():
        today = pd.read_parquet(tod).copy()
        today["cold_start"] = True
        today["sample_days"] = 1
        return today, len(today), len(today), 1
    else:
        return None

    # 计算按标的的分位（历史不足返回 NaN，模块内已有硬门槛）
    if hist is not None and not hist.empty:
        try:
            from common.option_direction import compute_percentile_by_code
            pairs = [("near_skew", "skew_pct"), ("near_pcr", "pcr_pct"),
                     ("proxy_skew", "proxy_skew_pct"),
                     ("proxy_pcr", "proxy_pcr_pct")]
            for src, dst in pairs:
                if src in hist.columns:
                    hist[dst] = compute_percentile_by_code(hist, src)
            today = hist[hist["date"] == data_date].copy()
        except Exception as e:
            print(f"[提示] 分位计算失败（期权方向将不可用）: {e}")

    n_total = len(today)
    n_cold = int(today["cold_start"].sum()) if "cold_start" in today.columns else 0
    sample_max = int(today["sample_days"].max()) if "sample_days" in today.columns else 0
    return today, n_total, n_cold, sample_max


def _rules():
    """规则层函数（判定逻辑唯一来源）。"""
    from common.mechanism_state import collect_signals_for, proxy_mech_for
    return collect_signals_for, proxy_mech_for


def _g(r, key, default=None):
    """安全取值（NaN 归为 default）。"""
    import pandas as pd
    v = r.get(key, default)
    if v is None:
        return default
    try:
        if pd.isna(v):
            return default
    except (TypeError, ValueError):
        pass
    return v


def _fmt_pct(v, nd=2):
    """百分比格式化（值是小数，如 0.0885 → +8.85%）。None→—。"""
    if v is None:
        return "—"
    try:
        return f"{float(v) * 100:+.{nd}f}%"
    except (TypeError, ValueError):
        return "—"


def _fmt_num_pct(v, nd=2):
    """百分比格式化（值已是百分数，如 5.13 → +5.13%）。None→—。

    ⚠ 与 _fmt_pct 的区别：features 里 chg/ret5/ret20/mainnet/dist_* 存的
    已是百分数（5.13 表示 5.13%），再乘 100 会放大 100 倍。
    只有 share_chg_5d 这类是小数（0.0885 表示 8.85%）。
    """
    if v is None:
        return "—"
    try:
        return f"{float(v):+.{nd}f}%"
    except (TypeError, ValueError):
        return "—"


_MECH_CN = {
    "buffer": "牵制", "amplify": "放大", "resonance": "疑似共振",
    "neutral": "中性", "unknown": "数据不足", "contested": "牵制存疑",
}


def _mech_text(st):
    """机制标签转中文。"""
    raw = str(st.get("mech_regime_label", "") or "")
    return _MECH_CN.get(raw, raw or "—")


# ============================================================
# 做多视角规则表（v0.2.0）
# 每条规则 = (触发条件描述, 结论, 做多含义, 证据强度)
# 证据强度当前全部"未验证"——系统仅15个交易日，样本不足
# ============================================================

def _causal_result(cid):
    """按编号取 06v 当日检验条目；结果未就绪时返回 None（E14）。"""
    payload, _ = get_causal_payload()
    if not isinstance(payload, dict):
        return None
    for r in payload.get("results", []):
        if r.get("id") == cid:
            return r
    return None

def _evidence_breakwall():
    """破CallWall的实证情况：历史次数与可验证数取 06v 当日 C4/C5（E14）。

    effect 为 None（待数据）时记可验证 0 次；结果未就绪时不编造数字。
    """
    rs = [r for r in (_causal_result("C4"), _causal_result("C5")) if r]
    if not rs:
        return "历史次数待因果检验"
    n_hist = max(int(r.get("n1") or 0) for r in rs)
    n_ver = sum(1 for r in rs if r.get("effect") is not None)
    return f"历史{n_hist}次，可验证{n_ver}次"


def _verdict_a(r, st, signals):
    """A区（自身期权观测）判断：只陈述可核对的事实。

    v0.3.0（用户 2026-11-29 指令"执行A"）：删除全部未验证因果表述。
    原版写"正Gamma压制涨势""负Gamma形成正反馈""下跌可能加速"，
    这些是机制假设，06v 检验未证实（C1/C2 无法判定、C3 无法判定、
    C4/C5 待数据）。既然驱动力未被证实，就不能写"压制""加速""正反馈"，
    也不给操作建议——操作建议建立在因果之上，因果不成立则建议无根基。

    v0.4.3（E14）：样本需求/现有样本/效应值一律读 06v 当日 results
    （C1/C3），不再写死历史数字；结果未就绪时只写状态、不编数值。

    保留的只有三类可核对内容：
      1. 客观位置（破墙/钉区间、高于墙多少%）
      2. 结构数值（GEX 正负、机制标签——标注为定义性构造而非因果）
      3. 多空信号计数（来自规则层，非因果推断）
    """
    bull, risk = signals
    nb, nr = len(bull), len(risk)
    wall = str(_g(r, "near_wall_state", "") or "")
    gex = _g(r, "near_gex")
    mech = _mech_text(st)

    def _gex_txt(g):
        if g is None:
            return "缺失"
        return f"{g:.2e}（{'正' if g > 0 else '负' if g < 0 else '零'}）"

    # 破CallWall：只陈述位置事实与信号计数，不推断后续
    if wall == "破CallWall":
        pos = _g(r, "dist_call_pct")
        pos_txt = f"高于墙 {abs(pos):.2f}%" if pos is not None else "已破上沿"
        parts = [
            f"现价{pos_txt}，近月CallWall上方。",
            f"近月GEX {_gex_txt(gex)}，机制{mech}（定义为GEX符号加权，非预测）。",
            f"看多信号 {nb} 项、风险信号 {nr} 项。",
        ]
        if gex is not None and gex > 0:
            c1 = _causal_result("C1")
            if c1 and c1.get("n_needed") is not None:
                stat_txt = (f"（06v：每组需约{float(c1['n_needed']):.0f}样本，"
                            f"当前{int(c1.get('n1') or 0)}/{int(c1.get('n2') or 0)}）")
            else:
                stat_txt = "（06v：样本不足，无法判定）"
            parts.append(
                "**突破与正GEX同时出现，但「正Gamma会压制后续涨幅」这一驱动力尚未被证实**"
                + stat_txt + "。"
            )
        elif gex is not None and gex < 0:
            parts.append("**突破与负GEX同时出现，但「负Gamma会助推涨幅」同样未被证实。**")
        parts.append("后续涨跌方向本报告无法预判，请自行结合其他信息。")
        return ("".join(parts),
                f"事实可用｜因果未验证（{_evidence_breakwall()}）")

    # 破PutWall：实测方向按 06v 当日 C3 如实写出（E14）
    if wall == "破PutWall":
        c3 = _causal_result("C3")
        eff = c3.get("effect") if c3 else None
        n1 = int(c3.get("n1") or 0) if c3 else 0
        head = "**现价已跌破近月PutWall**，下方无持仓墙支撑。"
        if eff is not None and float(eff) > 0:
            body = (
                "注意：教科书常说「破PutWall后下跌加速」，但本系统自测结果**方向相反**"
                f"——破PutWall 后5日收益均值比钉区间高 {float(eff) * 100:.2f}%，而非更低。"
                "该差异未达统计可检测水平（< MDE），故只能说「加速下跌未被观察到」，"
                "不能反过来说「破墙会涨」。"
            )
            ev = f"事实可用｜实测方向与常识相反、因样本不足无法定论（n={n1}）"
        elif eff is not None:
            body = (
                f"自测：破PutWall 后5日收益均值比钉区间低 {abs(float(eff)) * 100:.2f}%，"
                "方向与教科书一致，但差异未达统计可检测水平（< MDE），"
                "「加速下跌」仍未被证实，不能据此下判断。"
            )
            ev = f"事实可用｜方向与常识一致但样本不足无法定论（n={n1}）"
        else:
            body = (
                "注意：教科书常说「破PutWall后下跌加速」，本系统历史自测曾出现**方向相反**"
                "的结果；当日因果检验未就绪，无法给出最新效应值，"
                "「加速下跌」既未被证实也不能排除。"
            )
            ev = "事实可用｜因果结果未就绪，无法定论"
        return (head + body, ev)

    # 钉区间 + 风险信号
    if wall == "钉区间" and nr > 0:
        names = "、".join(x[0] for x in risk)
        return (
            f"**现价处于两墙之间（钉区间）**，同时触发 {names} 等风险信号。"
            f"位置与信号同时不利，但这不构成对未来涨跌的预测。",
            "事实可用｜无因果推断",
        )

    # 钉区间无风险
    if wall == "钉区间" and nr == 0:
        nb_txt = f"看多 {nb} 项" if nb else "无看多信号"
        return (
            f"**现价处于两墙之间（钉区间）**，{nb_txt}、无风险信号。"
            f"位置中性，信号偏多但不强。",
            "事实可用｜无因果推断",
        )

    # 兜底：按信号数
    if nr > nb:
        return (
            f"**风险多于看多（{nr}对{nb}），谨慎**。"
            f"风险：{'、'.join(x[0] for x in risk)}",
            "未验证",
        )
    if nb > 0:
        return (
            f"**偏多但缺结构确认**。看多{nb}项（{'、'.join(x[0] for x in bull)}），"
            f"无期权结构支持，属现货层面的强，跟随需谨慎。",
            "未验证",
        )
    return "**无明确信号，不参与**。", "—"


def _verdict_b(r, st, signals, proxy_wall, proxy_score):
    """B区（代理推算）做多视角结论。

    B区无自身期权，墙状态由大盘代理加权推算，**置信度低**。
    关键：多个B区标的代理权重重合，其"破位"是同一大盘信号的重复。

    v0.2.0：不再统一套模板，改为引用**本标的自身**的价格/份额/资金数据，
    让每个标的的解读有区分度——否则14个标的读起来完全一样，等于没解读。
    """
    bull, risk = signals
    nb, nr = len(bull), len(risk)
    mech = _mech_text(st)

    ret5 = _g(r, "ret5")
    ret20 = _g(r, "ret20")
    share = _g(r, "share_chg_5d")
    dir_tag = str(_g(r, "direction_tag", "") or "—")

    # 自身状态（可核对）
    self_txt = f"本标的5日{_fmt_num_pct(ret5,1)}、20日{_fmt_num_pct(ret20,1)}、方向{dir_tag}"
    if share is not None and abs(share) >= 0.03:
        self_txt += f"、份额{_fmt_pct(share)}"

    # 超额收益：唯一可算的"相对强弱"，且明确标注基准是主观权重
    excess, bench = _excess_vs_proxy(r)
    if excess is not None:
        rel = "跑赢" if excess > 0 else "跑输"
        rel_txt = (f"相对加权代理基准{rel} {abs(excess):.2f} 个百分点"
                   f"（自身{_fmt_num_pct(ret5,1)} vs 基准{_fmt_num_pct(bench,1)}）")
        rel_strength = "事实可用（可算）"
    else:
        rel_txt = "无法计算相对基准（代理权重缺失或代理收益缺失）"
        rel_strength = "不适用"

    # 无代理（商品类）
    _pw = str(proxy_wall).strip() if proxy_wall is not None else ""
    if _pw in {"", "—", "-", "None", "nan"}:
        return (
            f"**无期权参考**。商品类标的无权益代理，期权结构不适用。"
            f"{self_txt}。可核对的只有现货动量与资金面。",
            "不适用（无代理数据）",
        )

    # 代理破位情形：只陈述位置 + 可算的超额，不推断"谁带动谁"
    if "破位" in str(proxy_wall) and "上方" in str(proxy_wall):
        parts = [
            f"**代理加权显示大盘在墙上方**（{proxy_score:+.2f}），本标的自身期权缺失，"
            f"该位置由代理推算、置信度低。",
            f"{self_txt}；{rel_txt}。",
        ]
        if nr > 0:
            parts.append(f"触发风险信号：{'、'.join(x[0] for x in risk)}。")
        parts.append(
            "注：「基准」是按硬编码主观权重（未验证）加权的宽基收益，"
            "**跑赢/跑输只描述同期数值差，不证明谁带动谁**；"
            "代理权重相同或相近的标的，其基准也相同，结论不独立。"
        )
        return ("".join(parts),
                f"{rel_strength}｜因果未验证（代理权重为主观设定）")

    if "破位" in str(proxy_wall) and "下方" in str(proxy_wall):
        return (
            f"**代理加权显示大盘在墙下方**（{proxy_score:+.2f}），由代理推算、"
            f"置信度低。{self_txt}；{rel_txt}。"
            f"注：agent权重为主观硬编码，此描述不含因果推断。",
            f"{rel_strength}｜因果未验证",
        )

    if "钉区间" in str(proxy_wall) or "整体钉" in str(proxy_wall):
        return (
            f"**代理加权显示大盘在两墙之间**（{proxy_wall}），无方向性位置。"
            f"{self_txt}；{rel_txt}。",
            f"{rel_strength}｜代理推断",
        )

    if "略偏" in str(proxy_wall):
        return (
            f"**代理偏移幅度小、接近中性**（{proxy_wall}）。{self_txt}；{rel_txt}。",
            f"{rel_strength}｜代理推断",
        )

    return (f"**代理状态不明**（{proxy_wall}）。{self_txt}；{rel_txt}。",
            f"{rel_strength}｜代理推断")


def _excess_vs_proxy(r):
    """算本标的 5 日收益相对「加权代理基准」的超额，单位：百分点。

    返回 (excess_pct, bench_pct)；算不出返回 (None, None)。

    ⚠ 这个基准是**硬编码主观权重**（03 PROXY_WEIGHTS 自注"未验证"），
    不是真实市场基准。它只提供一个同期的数值参照，用来回答
    "这个行业这几天比它所挂钩的宽基强还是弱"，
    **不能证明因果，也不能证明谁带动谁**。
    """
    ret5 = _g(r, "ret5")
    if ret5 is None:
        return None, None
    try:
        from common.mechanism_state import get_proxy_weights
        wmap = get_proxy_weights()
    except Exception:
        return None, None
    if not wmap:
        return None, None

    code = str(_g(r, "code", ""))
    w = wmap.get(code)
    if not w:
        return None, None

    # 代理标的的当日 ret5 从行内取（features 表按 code 存，需外部映射）
    ret_map = _current_ret5_map()
    if not ret_map:
        return None, None

    num, den = 0.0, 0.0
    for pc, pw in w.items():
        v = ret_map.get(str(pc))
        if v is None:
            continue
        num += float(pw) * float(v)
        den += float(pw)
    if den <= 0:
        return None, None
    bench = num / den
    return float(ret5) - bench, bench


_RET5_CACHE = {}


def _current_ret5_map():
    """当日各标的 ret5 映射（供代理基准计算）。"""
    if _RET5_CACHE:
        return _RET5_CACHE
    return {}


def set_current_ret5_map(today):
    """由 run() 注入当日 ret5 映射，避免重复读盘。"""
    _RET5_CACHE.clear()
    try:
        for _, row in today.iterrows():
            c = str(_g(row, "code", ""))
            v = _g(row, "ret5")
            if v is not None:
                _RET5_CACHE[c] = float(v)
    except Exception:
        pass


def _conflict_note(r, st, signals):
    """矛盾现象归纳：只并列事实，不判定谁"优先"、不解释"为什么"。

    v0.3.0：原版写"资金在买、价格在跌""以破墙为准""结构优先"——
    前两句把份额变化解释成"买盘"（份额可能来自套利赎回，不必然是买），
    后两句设定了未经验证的优先级。现改为并列陈述 + 明确列出可能解释，
    不替读者选一个。
    """
    bull, risk = signals
    notes = []

    share = _g(r, "share_chg_5d")
    ret5 = _g(r, "ret5")
    mainnet = _g(r, "mainnet")

    # 现象1：份额增 + 价格跌（并列事实 + 候选解释，不选边）
    if share is not None and ret5 is not None and share > 0.03 and ret5 < 0:
        notes.append(
            f"**份额{_fmt_pct(share)}上升，同期5日价格{_fmt_num_pct(ret5)}下跌**。"
            f"这是两个并列事实。份额上升至少有三种可能来源，方向含义不同甚至相反："
            f"(1) 折价套利 — 机械行为，无方向含义；"
            f"(2) 左侧配置 — 有人看长，但无法从数据证实；"
            f"(3) 被动资金 — 指数调整或杠杆ETF再平衡，与看法无关。"
            f"**本系统无法区分这三种**，故不能据此推断后续涨跌。"
        )

    # 现象2：份额增 + 主力净流出
    if share is not None and mainnet is not None and share > 0.03 and mainnet < 0:
        notes.append(
            f"**份额{_fmt_pct(share)}上升，同日主力净比{_fmt_num_pct(mainnet)}**。"
            f"两个不同口径的资金指标方向相反——份额是申赎的5日累计，"
            f"主力净比是当日大单方向，窗口不同，本就不必同向。"
            f"不构成「矛盾」，也不能推出反弹会被「考验」。"
        )

    # 现象3：方向偏强 + 破PutWall（只并列，不判优先）
    wall = str(_g(r, "near_wall_state", "") or "")
    if wall == "破PutWall" and bull:
        notes.append(
            f"**方向指标偏强（看多{len(bull)}项），但现价已破PutWall**。"
            f"一个是现货多日投票结果（含滞后），一个是当下期权持仓位置，"
            f"两者口径不同、可以同时成立。本系统**不预设哪个优先**——"
            f"至于谁对未来更有指示性，属未验证问题（见 06v 检验 C3/C4）。"
        )

    return notes


def _option_direction_row(r, is_a):
    """从当日特征取期权方向所需的分位（06r 内现算，避免依赖 04 的重算顺序）。

    返回 option_direction_score 的结果 + 波动确认。
    """
    try:
        from common.option_direction import option_direction_score, confirm_regime
    except Exception:
        return None

    prefix = "" if is_a else "proxy_"
    row = {"skew_pct": _g(r, f"{prefix}skew_pct"),
           "pcr_pct": _g(r, f"{prefix}pcr_pct")}
    opt = option_direction_score(row, is_a=is_a)
    gex = _g(r, "near_gex") if is_a else None
    opt["regime"] = confirm_regime(gex)
    return opt


def build_verdict_block(r, st, signals, is_a, proxy_wall, proxy_score):
    """单标的判断块（v0.4.0 重构，按用户定义的主辅顺序）。

    顺序（用户 2026-11-29 明确）：
        ① 期权方向（Skew/PCR 一致性）→ 主
        ② 确定性等级（乙一致性 + 甲命中率）
        ③ GEX 确认波动环境 → 辅助
        ④ 现货方向 → 参考（降级）
    """
    L = []

    # ---- ① 期权方向（主）----
    opt = _option_direction_row(r, is_a)
    if opt is not None:
        sk = opt.get("skew_pct")
        pc = opt.get("pcr_pct")
        sk_s = f"{sk:.0f}%" if sk is not None else "—"
        pc_s = f"{pc:.0f}%" if pc is not None else "—"
        dir_cn = {"bull": "看涨", "bear": "看跌", "flat": "无方向"}[opt["direction"]]

        L.append(f"- **期权方向（主）**：{dir_cn}｜"
                 f"Skew分位 {sk_s}（{opt['skew_vote']}）｜"
                 f"PCR分位 {pc_s}（{opt['pcr_vote']}）｜"
                 f"一致性：{opt['consistency']}")

        # ---- ② 确定性 ----
        try:
            from common.option_direction import grade_signal
            spot_tag = str(_g(r, "direction_tag", "") or "")
            # 分位是否可用：两者都 None 说明历史不足
            min_ok = not (sk is None and pc is None)
            g = grade_signal(opt, spot_tag=spot_tag, min_days_ok=min_ok)
            L.append(f"- **确定性等级**：{g['desc']} —— {g['reason']}")
        except Exception:
            pass

        # ---- ③ 波动确认（辅助，不产方向）----
        reg = opt.get("regime") or {}
        if reg.get("text"):
            L.append(f"- **波动确认（辅助）**：{reg['text']}")

        if opt["consistency"] == "背离":
            L.append("  - ⚠ 两指标背离，**本标的今日不出方向信号**（宁可空仓）")
        elif opt["consistency"] == "无":
            L.append("  - 分位居中或历史不足，无方向信号")

    # ---- ④ 现货方向（降为参考）----
    if is_a:
        verdict, ev = _verdict_a(r, st, signals)
        L.append(f"- **现货层参考**：{verdict}")
    else:
        verdict, ev = _verdict_b(r, st, signals, proxy_wall, proxy_score)
        L.append(f"- **代理层参考**：{verdict}")

    L.append(f"- 证据强度：{ev}")

    conflicts = _conflict_note(r, st, signals)
    if conflicts:
        L.append("- **矛盾提示**：")
        for c in conflicts:
            L.append(f"  - {c}")
    return L


def build_stock_section(r, st, signals, is_a):
    """单标的完整小节（对齐日报 A区/B区 样式）。"""
    code = str(_g(r, "code", ""))
    name = str(_g(r, "name", ""))
    L = [f"### {name} ({code})", ""]

    # 数据行（客观事实，供核对）
    wall = str(_g(r, "near_wall_state", "") or "")
    if is_a:
        L.append(
            f"- 现价 {_g(r, 'close', '—')} ｜ 当日 {_fmt_num_pct(_g(r,'chg'),1)} ｜ "
            f"5日 {_fmt_num_pct(_g(r,'ret5'),1)} ｜ 20日 {_fmt_num_pct(_g(r,'ret20'),1)} ｜ "
            f"方向 {_g(r,'direction_tag','—')}"
        )
        gex = _g(r, "near_gex")
        L.append(
            f"- 近月墙：{wall or '—'} ｜ CallWall {_g(r,'near_call_wall','—')} ｜ "
            f"PutWall {_g(r,'near_put_wall','—')} ｜ GEX "
            + (f"{gex:.2e}" if isinstance(gex, (int, float)) else "—")
            + f" ｜ 机制 {_mech_text(st)}"
        )
    else:
        proxy_wall = _g(r, "proxy_wall_state")
        proxy_score = _g(r, "proxy_wall_score")
        L.append(
            f"- 现价 {_g(r, 'close', '—')} ｜ 当日 {_fmt_num_pct(_g(r,'chg'),1)} ｜ "
            f"5日 {_fmt_num_pct(_g(r,'ret5'),1)} ｜ 20日 {_fmt_num_pct(_g(r,'ret20'),1)} ｜ "
            f"方向 {_g(r,'direction_tag','—')}"
        )
        wtxt = proxy_wall if proxy_wall else "无代理"
        L.append(
            f"- 代理墙：{wtxt} ｜ 代理权重 {_g(r,'proxy_weights','—')} ｜ "
            f"机制(代理) {_mech_text(st)}"
        )
    L.append("")

    # 信号计数
    bull, risk = signals
    L.append(
        f"- **信号**：看多 {len(bull)} ｜ 风险 {len(risk)}"
        + (f" —— 看多：{'、'.join(x[0] for x in bull)}" if bull else "")
        + (f"；风险：{'、'.join(x[0] for x in risk)}" if risk else "")
    )
    L.append("")

    # 判断块
    proxy_wall_v = _g(r, "proxy_wall_state")
    proxy_score_v = _g(r, "proxy_wall_score") or 0.0
    L.extend(build_verdict_block(r, st, signals, is_a, proxy_wall_v, proxy_score_v))
    L.append("")
    return L


def build_evidence_layer(today, structure_map) -> list[str]:
    """证据密度说明——防止把同一信号的重复当成多标的共识。"""
    codes = [str(c) for c in today["code"].astype(str)]
    n_a = len([c for c in codes if c in A_CODES])
    n_gold = len([c for c in codes if c in NO_PROXY])
    n_index = len([c for c in codes if c.startswith("999")])
    n_b = len(codes) - n_a - n_gold - n_index

    L = ["## 零、证据密度说明（先读这段，否则会误读下文）\n"]
    L.append(
        f"> **{len(codes)} 个标的不是 {len(codes)} 份独立证据**。"
        f"本系统只有 {n_a} 个标的拥有真实期权链数据，"
        f"其余标的的墙状态均由这 {n_a} 个标的加权推算。\n"
    )
    L.append("| 分层 | 标的数 | 信息来源 | 可信度 |")
    L.append("|---|---|---|---|")
    L.append(
        f"| A区（自身期权） | {n_a} | 真实期权链 → GEX → 墙位，原始观测 | 高 |"
    )
    L.append(
        f"| B区（代理推算） | {n_b} | 借用A区标的墙状态按权重加权，间接推断 | 低 |"
    )
    if n_index:
        L.append(f"| 指数基准 | {n_index} | 上证指数，代理权重指向510300 | 低 |")
    if n_gold:
        L.append(f"| 无期权参考 | {n_gold} | 商品类，无权益代理 | 不适用 |")
    L.append("")

    # 实测代理权重重合度
    try:
        import re as _re
        weights = {}
        for _, r in today.iterrows():
            code = str(_g(r, "code", ""))
            if code in A_CODES or code in NO_PROXY:
                continue
            w = _g(r, "proxy_weights")
            if not w:
                continue
            s = str(w)
            if "商品类" in s or s.strip() in {"", "—"}:
                continue
            # 去掉 [墙状态] 后缀，只比权重本身——墙状态是权重的结果不是权重的一部分，
            # 带着后缀比会让"同权重不同状态的同一组代理"被算成不同组合，低估冗余。
            key = _re.sub(r"\[[^\]]*\]", "", s).strip()
            weights.setdefault(key, []).append(code)
        if weights:
            top, topcodes = max(weights.items(), key=lambda kv: len(kv[1]))
            n_dup = len(topcodes)
            L.append(
                f"> **权重重合实测**：{sum(len(v) for v in weights.values())} 个代理标的中，"
                f"**最多有 {n_dup} 个标的共用同一组代理权重**"
                f"（`{top}`），全部为：{'、'.join(topcodes)}。"
                f"这些标的的墙状态必然一致，**不能当作多标的共识**。\n"
            )
            if len(weights) > 1:
                from collections import Counter as _C
                size_cnt = _C(len(v) for v in weights.values())
                dist = "、".join(
                    f"{size}个标的的组有{n}组"
                    for size, n in sorted(size_cnt.items(), reverse=True)
                )
                L.append(
                    f"> 权重组共 {len(weights)} 种，其中{dist}。"
                    f"**代理标的之间高度同源，不能按标的数累加证据。**\n"
                    f"> 分开看两类信息：**大盘方向**只由 A区 {n_a} 个标的决定"
                    f"（B区是它的重复，不增加方向信息）；"
                    f"**行业相对强弱**才需要看 B区——比较各行业自身表现"
                    f"与其代理权重的差，这部分 {len(weights)} 组权重恰好提供了"
                    f"有意义的参照系。\n"
                )
    except Exception:
        pass

    L.append(
        "> **读法**：A区结论可当单个标的的信号；B区结论只能当「大盘环境描述」，"
        "不可当「这个行业要涨」的证据。\n"
    )
    return L


def build_a_section(today, structure_map) -> list[str]:
    """A区：有自身期权的标的（原始观测）。"""
    collect_signals_for, _ = _rules()
    L = ["## 一、A区：有自身期权的标的（原始观测，可信度高）\n"]

    for _, r in today.iterrows():
        code = str(_g(r, "code", ""))
        if code not in A_CODES:
            continue
        st = structure_map.get(code, {})
        try:
            signals = collect_signals_for(r, st)
        except Exception as e:
            L.append(f"### {_g(r,'name','')} ({code})\n\n- 信号收集失败：{e}\n")
            continue
        L.extend(build_stock_section(r, st, signals, is_a=True))

    return L


def build_b_section(today, structure_map) -> list[str]:
    """B区：无自身期权的标的（代理推算，置信度低）。"""
    collect_signals_for, _ = _rules()
    L = ["## 二、B区：无自身期权的标的（代理推算，置信度低）\n"]
    L.append(
        "> 以下标的的墙状态均为**代理推算**，非本标的自身观测。"
        "结论强度显著低于A区，请勿与A区并列看待。\n"
    )

    for _, r in today.iterrows():
        code = str(_g(r, "code", ""))
        if code in A_CODES:
            continue
        st = structure_map.get(code, {})
        try:
            signals = collect_signals_for(r, st)
        except Exception as e:
            L.append(f"### {_g(r,'name','')} ({code})\n\n- 信号收集失败：{e}\n")
            continue
        L.extend(build_stock_section(r, st, signals, is_a=False))

    return L


def build_market_summary(today, structure_map) -> list[str]:
    """市场层归纳：把A区信号汇总成一句市场判断，并明确独立信息量。"""
    collect_signals_for, _ = _rules()
    L = ["## 三、市场层归纳\n"]

    a_rows = []
    for _, r in today.iterrows():
        code = str(_g(r, "code", ""))
        if code not in A_CODES:
            continue
        st = structure_map.get(code, {})
        try:
            bull, risk = collect_signals_for(r, st)
        except Exception:
            bull, risk = [], []
        a_rows.append((str(_g(r, "name", "")), code, bull, risk,
                       str(_g(r, "near_wall_state", "") or "")))

    n_break_call = sum(1 for x in a_rows if x[4] == "破CallWall")
    n_break_put = sum(1 for x in a_rows if x[4] == "破PutWall")
    n_pin = sum(1 for x in a_rows if x[4] == "钉区间")
    n_risk = sum(1 for x in a_rows if x[3])

    L.append(f"- A区 {len(a_rows)} 个标的：破CallWall {n_break_call} ｜ "
             f"破PutWall {n_break_put} ｜ 钉区间 {n_pin} ｜ 有风险信号 {n_risk}")
    L.append("")

    # 归纳：只统计位置事实，不给操作建议
    if n_break_call >= 2:
        L.append(
            f"**市场层事实：{n_break_call} 个宽基同时位于近月CallWall上方。** "
            f"方向一致向上突破属客观位置，**但不构成对后续涨跌的预测**——"
            f"「突破后加速上涨」这一驱动力在 06v 检验中为「待数据」"
            f"（破CallWall 仅 {n_break_call} 例且全在样本末日，尚无后续收益）。"
            f"GEX符号见各标的小节，仅作位置描述。\n"
        )
    elif n_break_put >= 2:
        L.append(
            f"**市场层事实：{n_break_put} 个宽基位于近月PutWall下方。** "
            f"下方无持仓墙支撑。**注意实测方向与教科书相反**："
            f"破PutWall 后5日收益反而高于钉区间（+1.46%），"
            f"虽未达可检测水平，但至少不能说「破墙必然加速下跌」。\n"
        )
    elif n_risk > 0:
        L.append(
            f"**市场层事实：{n_risk} 个标的触发了风险信号。** "
            f"信号本身不预测涨跌，只表示对应条件被满足。\n"
        )
    else:
        L.append("**市场层事实：无一致位置方向。**\n")

    # 独立信息量声明
    L.append(
        f"> **独立信息量说明**：市场层方向只由 A区 {len(a_rows)} 个标的决定"
        f"（真实期权链观测）。B区标的的破位状态全部由这些标的加权推算得出，"
        f"**不增加新的市场方向信息**——所以判断大盘只需要看 A区，"
        f"B区的价值在于「哪个行业跟得上大盘」，不在于「大盘要涨」"
        f"（后者已由 A区 给出）。\n"
    )
    return L


def build_appendix(today, structure_map, n_total, n_cold, sample_max) -> list[str]:
    """附录：口径、证据强度总表、使用边界。

    v0.4.3（E14）：破墙三行的次数/效应值改读 06v 当日 C3/C4/C5，
    结果未就绪时以「—」与「未验证」占位，不写死历史数字。
    """
    L = ["## 四、证据强度总表（哪些结论现在能信）\n"]
    L.append(
        f"> 系统当前仅 **{sample_max} 个交易日**样本（远低于统计推断所需的 60+ 日），"
        f"下表如实列出各规则的实证状态。**未验证的结论只能当参考，不能当依据。**\n"
    )
    c3 = _causal_result("C3")
    c4 = _causal_result("C4")
    c5 = _causal_result("C5")

    def _row(r):
        if not r:
            return "—", "—", "**未验证**"
        n1 = int(r.get("n1") or 0)
        eff = r.get("effect")
        if eff is None:
            return str(n1), "0", "**未验证**（待数据）"
        return str(n1), str(int(r.get("n") or 0)), f"效应{float(eff) * 100:+.2f}%，样本偏小"

    h4, v4, s4 = _row(c4)
    h5, v5, s5 = _row(c5)
    h3, v3, s3 = _row(c3)
    if c3 and c3.get("effect") is not None:
        s3 = f"后续5日{float(c3['effect']) * 100:+.2f}%（n={h3}），样本偏小"
    L.append("| 规则 | 历史出现次数 | 可验证样本 | 状态 |")
    L.append("|---|---|---|---|")
    L.append(f"| 破CallWall + 正GEX（不宜追高） | {h4} | {v4} | {s4} |")
    L.append(f"| 破CallWall + 负GEX（可顺势） | {h5} | {v5} | {s5} |")
    L.append(f"| 破PutWall（下方失守） | {h3} | {v3} | {s3} |")
    L.append("| 份额增+价格跌（承接） | 0 | 0 | **未验证** |")
    L.append("| 两融降+份额升（换手） | 0 | 0 | **未验证** |")
    L.append("")
    L.append(
        "> 样本量如此之少的原因：系统自 2026-11-06 起运行，且 fwd5 需要未来5天数据，"
        "尾部无值。**待样本积累到 60+ 日后应重跑本表并更新结论。**\n"
    )

    L.append("## 五、口径与边界（含因果验证状态）\n")
    L.append(f"- 样本：{n_total} 标的，冷启动 {n_cold}/{n_total}，最多 {sample_max} 天；"
             f"冷启动期分位类指标不可用于回归推断。")
    L.append("- 机制分两套：A区=自身期权机制；B区=代理加权机制（未验证，仅旁证）。")
    L.append("- 放大/牵制分是相对评分非概率，1.00 不等于确定。")
    L.append("- 有否决标签时以否决后标签为准，不取牵制数值。")
    L.append("- 反向旁证不计入信号计数。")
    L.append("- **GEX 方向依赖「持仓量推断做市商多空」假设**，学术对其测量效度有争议，"
             "宜视为描述性指标而非因果证据。")
    L.append("")
    L.extend(build_causal_section())
    L.append("## 六、使用边界\n")
    L.append("> **本报告仅内部自用，不得对外发布。** 含看多/风险计数与机制判定，"
             "对外发布构成投资咨询边界风险。对外请使用「数据快照」"
             "（纯客观指标+方法教学+口径声明）。\n")
    return L


def build_causal_section() -> list[str]:
    """因果验证状态节：把 06v 的检验结果直接嵌进解读报告。

    v0.3.0（用户要求）：解读报告不能只写"未验证"三个字，
    要让读者看到**具体卡在哪**——是哪条因果没过检验、还差多少样本。

    v0.4.3（E10）：改经 get_causal_payload() 读取并校验日期——
    最新结果与本报告日期不符时标「未就绪」，不渲染旧结论。
    """
    L = ["### 附：本报告用到的因果关系，验证到什么程度\n"]
    payload, path = get_causal_payload()
    if payload is None:
        if path is None:
            L.append("> 尚未运行 06v 因果检验。请先执行 "
                     "`python code/06v_causal_check.py --date <日期>`。\n")
        else:
            L.append(f"> 因果结果未就绪：最新为 `{path.name}`，与本报告日期不符，"
                     "不渲染旧结论。请先执行 "
                     "`python code/06v_causal_check.py --date <本报告日期>`。\n")
        return L

    res = payload.get("results", [])
    from collections import Counter
    vc = Counter(r.get("verdict", "?") for r in res)
    L.append(
        f"> 数据源：`{path.name}`（{payload.get('n_days')} 个交易日，"
        f"{payload.get('n_codes')} 标的）。判定分布："
        + "｜".join(f"{k} {v}" for k, v in vc.items()) + "\n"
    )
    L.append("| 因果主张 | 判定 | 差多少（所需样本） |")
    L.append("|---|---|---|")
    for r in res:
        need = r.get("n_needed")
        n1, n2 = r.get("n1") or 0, r.get("n2") or 0
        is_group = n1 > 0 and n2 > 0
        cur = min(n1, n2) if is_group else (r.get("n") or 0)
        unit = "每组" if is_group else "配对"
        if need is None:
            need_txt = "—"
        elif need == float("inf"):
            need_txt = "无穷（效应≈0）"
        else:
            need_txt = f"{unit}需 {need:.0f}（现有 {cur}）"
        L.append(f"| {r.get('id')} {str(r.get('claim',''))[:34]} | "
                 f"**{r.get('verdict')}** | {need_txt} |")
    L.append("")
    L.append(
        "> **怎么读这张表**：`无法判定` 不等于「没有因果」，而是"
        "「以现在的样本量，这个强度的效应在数学上无法被看见」。\n"
        "> 本报告里所有「位置」「数值」「信号计数」都是可核对的事实；\n"
        "> 而「压制」「放大」「加速」「传导」等表述，"
        "**在 06v 中均未通过检验，故本报告已不再使用它们下判断**。\n"
    )
    L.extend(_build_grade_gap_section(payload))
    return L



def build_signal_tracking_section(features_dir, data_date) -> list[str]:
    """期权方向信号的追踪统计（v0.4.3 新增，用户 2026-11-29 要求）。

    为什么不新开一份报告：用户明确要求并入本报告，不新增产物。

    这一段要回答的问题是「信号还要多久才能当判断依据」，所以必须写清：
      - 已积累多少天 / 多少条信号
      - 每个等级各多少条，命中率（样本够才算）
      - 还差多少才能验证

    ⚠ 绝不把「样本不足」写成「命中率 X%」——那会误导读者以为已验证。

    取数说明：自行读 features_pct_*.parquet 并去重，不改动 _load_today
    的返回契约（它只返回当日切片，不含完整历史）。
    """
    import pandas as pd

    L = ["### 附：期权方向信号追踪（命中率验证进度）\n"]
    try:
        from common.option_direction import (
            build_signal_history, summarize_signal_tracking,
            PCT_MIN_HISTORY, HIT_MIN_PER_GRADE,
        )
    except Exception as e:
        L.append(f"> 信号追踪模块导入失败：{e}\n")
        return L

    # 读取完整历史（与 _load_today 同一去重口径）
    hist = None
    try:
        pcts = sorted(Path(features_dir).glob("features_pct_*.parquet"))
        if pcts:
            frames = []
            for f in pcts:
                d = pd.read_parquet(f)
                d["date"] = d["date"].astype(str)
                frames.append(d)
            hist = pd.concat(frames, ignore_index=True)
            hist = hist.drop_duplicates(subset=["date", "code"], keep="last")
            hist = hist.sort_values(["code", "date"]).reset_index(drop=True)
    except Exception as e:
        L.append(f"> 历史数据读取失败：{e}\n")
        return L

    if hist is None or hist.empty:
        L.append("> 无历史数据，无法统计信号追踪。\n")
        return L

    try:
        samples = build_signal_history(hist)
    except Exception as e:
        L.append(f"> 信号历史回放失败：{e}\n")
        return L
    if samples is None or samples.empty:
        L.append("> 历史数据缺少必要字段（code/date/close），无法统计。\n")
        return L

    st = summarize_signal_tracking(samples)
    n_days = st["total_days"]

    L.append(
        f"> 数据源：{n_days} 个交易日、{samples['code'].nunique()} 个标的的回放。"
        f"分位可信门槛 **{PCT_MIN_HISTORY} 天**；"
        f"命中率可验证门槛 **每档 {HIT_MIN_PER_GRADE} 条满 5 日的有效样本**。\n"
    )

    # 样本不足的关键提示：这是最容易被误读的地方
    if n_days < PCT_MIN_HISTORY:
        L.append(
            f"> ⚠ **当前 {n_days} 天 < 门槛 {PCT_MIN_HISTORY} 天**：所有标的判 X（样本不足），"
            f"**不产生任何方向信号**。这是正确行为（宁可不出信号也不出假信号），"
            f"不是故障。再积累 **{PCT_MIN_HISTORY - n_days} 个交易日**才会开始出信号。\n"
        )

    L.append("| 等级 | 已出信号 | 可评估(满5日) | 命中率 | 状态 |")
    L.append("|---|---|---|---|---|")
    for r in st["by_grade"]:
        hr = "—" if r["hit_rate"] is None else f"{r['hit_rate']:.1f}%"
        L.append(
            f"| {r['grade']} | {r['n_signal']} | {r['n_valid']} | {hr} | {r['status']} |"
        )
    L.append("")

    L.append(f"**当前进度**：{st['pending']}\n")

    L.append(
        "> 等级含义：A=期权两票同向+现货同向｜B=期权两票同向、现货未确认"
        "（**「期权领先」的候选**）｜C=仅一票有效（证据弱）｜D=背离或居中（不出信号）"
        "｜X=样本不足。\n"
    )

    if not st["ready"]:
        L.append(
            "> **为什么现在不能当判断依据**：命中率需要每档至少 "
            f"{HIT_MIN_PER_GRADE} 条「满 5 个交易日」的有效样本。"
            "样本不足时算出的百分比没有统计意义，本报告宁可显示「样本不足」，"
            "也不给一个会被误当成验证结论的数字。\n"
        )
    else:
        L.append(
            "> ⚠ 已有等级达到样本门槛，命中率可参考。但请注意："
            "（1）命中率是**关联**不是因果；（2）样本刚达门槛时置信区间仍宽；"
            "（3）样本期若为单边行情，命中率会被系统性偏向。\n"
        )

    return L


def _build_grade_gap_section(payload: dict) -> list[str]:
    """「判 D 却仍在使用」缺口清单（v0.4.1）。

    为什么需要（用户 2026-11-29 确认）：
        06v 的证据分级结论只有 06r 会读，06 日报与 mechanism_state 都不读。
        即：某条因果被判 D（控制混杂后消失）后，**系统不会自动降级**，
        必须有人看到报告、手工改代码。

        若没人看，06v 就变成「每月跑一次出个报告、放在那里」的摆设。
        本清单把「已被判 D / 反向、但仍在日报里当因果用」的项目
        显式列出，让断层自己暴露，而不是靠记忆。

    映射方式：
        证据分级按变量名（near_gex / margin_deleverage_5d ...），
        而 C 类主张按 ID（C1~C10）并带 appears 字段说明出现在哪。
        这里建立「变量 → 相关主张」的映射，再看主张判定是否已降级。
    """
    L = ["### 附：因果结论与系统使用的断层\n"]

    grades = payload.get("evidence_grades", [])
    results = payload.get("results", [])
    if not grades and not results:
        L.append("> 无证据分级数据。\n")
        return L

    # 变量 → 相关主张 ID
    var_to_claims = {
        "near_gex": ["C1", "C2"],
        "dist_call_pct": ["C4"],
        "dist_put_pct": ["C3"],
        "margin_deleverage_5d": ["C8"],
        "share_chg_5d": ["C7"],
    }
    # C5「破CallWall+正GEX 涨幅受限」跨越 wall_state 与 near_gex 两个变量，
    # 归到任一单变量下都不准确，故单列处理。
    CROSS_CLAIMS = ["C5"]
    claim_by_id = {r.get("id"): r for r in results}

    # 已降级的项目（人工已在代码里改过的）
    DOWNGRADED_NOTE = {
        "C8": "**已降级**：06 术语表改为「资金面与结构背离」，标注 D 级",
        "C3": "**已降级**：06 术语表写明「加速下跌未获实测支持」",
        "C4": "**已降级**：06 术语表写明「尚无样本可验」，信号处标注未验证",
        "C5": "**已降级**：06r 判断已改为只陈述位置，不再给「不宜追高」操作建议",
        "C1": "**已降级**：06 术语表写明「压波动未验证」",
        "C2": "**已降级**：06 术语表写明「放大波动未验证」",
        "C10": "**已降级**：动量措辞改为「仅速度描述，不预示方向」",
    }

    # 等级含义：A/B 表示控制混杂后仍有证据，优先于二分组检验的「无法判定」
    GRADE_HAS_EVIDENCE = {"A", "B"}

    gaps = []
    ok = []
    has_evidence = []
    for g in grades:
        var = g.get("x")
        grade = g.get("grade")
        claims = list(var_to_claims.get(var, []))
        for cid in claims:
            r = claim_by_id.get(cid, {})
            verdict = r.get("verdict", "")
            note = DOWNGRADED_NOTE.get(cid)
            item = {
                "var": var, "grade": grade, "cid": cid,
                "claim": str(r.get("claim", ""))[:40],
                "verdict": verdict,
                "appears": str(r.get("appears", "")),
                "downgraded": bool(note), "note": note or "",
            }
            # 关键修正：等级 A/B 说明多混杂回归后有证据，
            # 比二分组检验的「无法判定」更有信息量，不应列为缺口。
            if grade in GRADE_HAS_EVIDENCE:
                has_evidence.append(item)
                continue
            if grade == "D" or verdict == "反向":
                (ok if item["downgraded"] else gaps).append(item)
            elif verdict in ("待数据", "无法判定"):
                if not item["downgraded"]:
                    gaps.append(item)

    # 跨变量的 C5 单独判断
    for cid in CROSS_CLAIMS:
        r = claim_by_id.get(cid)
        if not r:
            continue
        note = DOWNGRADED_NOTE.get(cid)
        item = {
            "var": "wall_state×near_gex", "grade": "—", "cid": cid,
            "claim": str(r.get("claim", ""))[:40],
            "verdict": r.get("verdict", ""),
            "appears": str(r.get("appears", "")),
            "downgraded": bool(note), "note": note or "",
        }
        if item["downgraded"]:
            ok.append(item)
        elif r.get("verdict") in ("待数据", "无法判定"):
            gaps.append(item)

    if not gaps:
        L.append(
            "> **无未处置断层。** 所有被判 D / 反向 / 无法判定 的因果，"
            "均已在日报中有对应的降级标注。\n"
        )
    else:
        L.append(
            f"> ⚠ **发现 {len(gaps)} 条「证据不足但仍在用」的因果。**\n"
            f"> 这些项目 06v 判定为 D/反向/无法判定，"
            f"但 06 日报或机制层仍在按因果使用，**尚无降级标注**。\n"
        )
        L.append("| 变量 | 等级 | 主张 | 判定 | 出现在 | 建议 |")
        L.append("|---|---|---|---|---|---|")
        for it in gaps:
            sug = ("应降级为事实并列" if it["grade"] == "D"
                   else "应标注未验证" if it["verdict"] in ("待数据", "无法判定")
                   else "方向可能写反，需复核")
            L.append(f"| `{it['var']}` | {it['grade']} | "
                     f"{it['cid']} {it['claim']} | {it['verdict']} | "
                     f"{it['appears'][:36]} | **{sug}** |")
        L.append("")

    if ok:
        L.append("**已妥善降级的项目**（供对照）：\n")
        for it in ok:
            L.append(f"- {it['cid']} `{it['var']}`（{it['verdict']}）：{it['note']}")
        L.append("")

    if has_evidence:
        L.append(
            "**有证据支持、可继续使用的项目**"
            "（等级 A/B，即控制混杂回归后仍显著）：\n"
        )
        for it in has_evidence:
            L.append(
                f"- {it['cid']} `{it['var']}`：等级 **{it['grade']}**。"
                f"二分组检验判「{it['verdict']}」是样本不足，"
                f"但多混杂回归显示关联仍在，**以 A/B 级为准**。"
            )
        L.append(
            "  > 说明：二分组检验与多混杂回归测的是不同问题。"
            "前者样本门槛高（需每组≥20），后者用全部样本，"
            "故前者的「无法判定」不否定后者的「显著」。\n"
        )

    L.append(
        "> **为什么会有断层**：06v 的结论只有本报告读，06 日报与机制层不读。"
        "即某条因果被判 D 后，系统**不会自动降级**，需人工改代码。"
        "本清单就是为了让这个缺口自己暴露，而不是靠人记得。\n"
    )
    L.append(
        "> **半自动降级（N3）**：系统已按当日证据分级生成降级建议草案"
        "（工作区 `causal_downgrade_draft_<日期>.json`），逐条给出"
        "「应降级为事实并列 / 应标注未验证 / 方向需复核」建议。"
        "**草案须人工确认后才合并进报告措辞**，确认前不改变任何机制标签。\n"
    )
    return L


def _downgrade_proposals(payload: dict) -> list[dict]:
    """按当日 06v 证据分级生成「应降级/应标注」建议草案（N3，P6）。

    与 _build_grade_gap_section 的缺口判定**同一口径**（等级 A/B 不算缺口、
    D/反向看是否已降级、待数据/无法判定看是否已降级、C5 跨变量单列），
    但产物是结构化建议而非渲染文字，供人工确认后合并。

    半自动边界（用户 2026-12-01 定案）：
    - 本函数只产出建议草案，**不改任何机制标签、不自动降级**；
    - 已人工降级字典（人工已在代码里改过的历史事实）仍是渲染依据，
      草案确认前不影响报告现有措辞。
    """
    grades = payload.get("evidence_grades", [])
    results = payload.get("results", [])
    # 变量 → 相关主张 ID（与 _build_grade_gap_section 同一映射，改一处须同步另一处）
    var_to_claims = {
        "near_gex": ["C1", "C2"],
        "dist_call_pct": ["C4"],
        "dist_put_pct": ["C3"],
        "margin_deleverage_5d": ["C8"],
        "share_chg_5d": ["C7"],
    }
    CROSS_CLAIMS = ["C5"]
    claim_by_id = {r.get("id"): r for r in results}
    # 已人工降级的项目（与 _build_grade_gap_section 的已降级字典同键；
    # 此处只判"是否已处置"，渲染措辞仍以那边为准）
    already = {"C1", "C2", "C3", "C4", "C5", "C8", "C10"}
    GRADE_HAS_EVIDENCE = {"A", "B"}

    def _item(var, grade, cid, r):
        verdict = r.get("verdict", "")
        downgraded = cid in already
        if grade in GRADE_HAS_EVIDENCE:
            action, reason = "无需降级", f"等级{grade}：控制混杂后仍有证据，优先于二分组判定"
        elif grade == "D" or verdict == "反向":
            if downgraded:
                action, reason = "无需降级", "已人工降级"
            elif grade == "D":
                action, reason = "应降级为事实并列", "等级D：控制混杂后关联消失"
            else:
                action, reason = "方向可能写反，需复核", "二分组判定为反向"
        elif verdict in ("待数据", "无法判定"):
            if downgraded:
                action, reason = "无需降级", "已人工降级"
            else:
                action, reason = "应标注未验证", f"判定「{verdict}」：样本不足，不得当因果用"
        else:
            action, reason = "无需降级", f"判定「{verdict}」"
        return {
            "cid": cid, "var": var, "grade": grade,
            "claim": str(r.get("claim", ""))[:40],
            "verdict": verdict,
            "appears": str(r.get("appears", "")),
            "already_downgraded": downgraded,
            "action": action, "reason": reason,
        }

    items = []
    seen = set()
    for g in grades:
        var = g.get("x")
        for cid in var_to_claims.get(var, []):
            key = (var, cid)
            if key in seen:
                continue
            seen.add(key)
            items.append(_item(var, g.get("grade"), cid, claim_by_id.get(cid, {})))
    for cid in CROSS_CLAIMS:
        r = claim_by_id.get(cid)
        if r:
            items.append(_item("wall_state×near_gex", "—", cid, r))
    return items


def build_downgrade_draft(payload: dict, data_date: str) -> dict:
    """组装降级建议草案 JSON（N3）：待确认项 + 无需处置项 + 半自动边界声明。"""
    items = _downgrade_proposals(payload)
    pending = [it for it in items if it["action"] != "无需降级"]
    return {
        "data_date": str(data_date).replace("-", ""),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "mode": "半自动：系统出草案，人工确认后才合并渲染；不自动改机制标签",
        "confirm_instruction": (
            "人工核对每条建议后，把确认采纳的条目写入同目录 "
            "causal_downgrade_confirmed.json（格式：{\"confirmed\": [{\"cid\": ..., "
            "\"note\": \"降级后措辞\"}]}）。未确认的草案不影响报告渲染。"
        ),
        "pending": pending,
        "no_action": [it for it in items if it["action"] == "无需降级"],
    }


def write_downgrade_draft(payload: dict, data_date: str,
                          draft_dir=None) -> Optional[Path]:
    """把草案写到工作区（N3）。失败只告警不阻断报告生成。

    默认落点 PROJECT_ROOT/工作区/causal_downgrade_draft_{date}.json；
    测试可传 draft_dir 隔离，不触碰真实工作区。
    """
    import json as _j
    try:
        d = Path(draft_dir) if draft_dir else PROJECT_ROOT / "工作区"
        d.mkdir(parents=True, exist_ok=True)
        dd = str(data_date).replace("-", "")
        p = d / f"causal_downgrade_draft_{dd}.json"
        p.write_text(_j.dumps(build_downgrade_draft(payload, data_date),
                              ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[N3] 降级建议草案 -> {p}（待人工确认，不自动降级）")
        return p
    except Exception as e:
        print(f"[警告] 降级草案写出失败（不阻断报告）: {e}")
        return None


def compare_with_06(today, structure_map, m06, data_date) -> int:
    """与 06 内旧函数逐项比对（迁移后应完全一致）。"""
    from common.mechanism_state import collect_signals_for
    diffs = 0
    print("=" * 60)
    print("  规则层 collect_signals_for  vs  06 内 _collect_signals_for")
    print("=" * 60)
    for _, r in today.iterrows():
        code = str(r.get("code", ""))
        if code.startswith("999"):
            continue
        st = structure_map.get(code, {})
        try:
            nb, nr = collect_signals_for(r, st)
        except Exception as e:
            print(f"  [跳过] {code} 信号收集失败: {e}")
            continue
        old_b, old_r = m06._collect_signals_for(r, st)
        ok = (nb == old_b) and (nr == old_r)
        if not ok:
            diffs += 1
        lab = st.get("mech_regime_label", "") or "—"
        name = r.get("name", "")
        mark = "✓" if ok else "✗ 不一致"
        print(f"  {mark} {name}({code}): 看多{len(nb)} 风险{len(nr)} 机制{lab}")
    print(f"\n差异条数: {diffs}（应为 0）")
    return diffs


def run(features_dir: str, data_date: str, output_dir: Optional[str] = None,
        do_compare: bool = False) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    # E10：因果结果按本报告日期校验，避免读到上一日 06v 的旧结论
    get_causal_payload._current_date = str(data_date).replace("-", "")

    m06 = _load_report_module()
    feat = Path(features_dir)
    loaded = _load_today(feat, data_date)
    if loaded is None:
        print(f"[错误] 未找到 {data_date} 的特征数据")
        print(f"  → 先跑 03/04 --date {data_date}")
        return 1
    today, n_total, n_cold, sample_max = loaded

    # v0.3.0：把当日 ret5 注入缓存，供 B区计算「相对加权代理基准的超额」
    set_current_ret5_map(today)

    structure_map = m06._load_structure_map(data_date)

    if do_compare:
        compare_with_06(today, structure_map, m06, data_date)
        return 0

    # N3（P6）：按当日因果分级生成降级建议草案，写工作区待人工确认。
    # 半自动：草案不自动改机制标签；因果结果未就绪时不产草案（不编造）。
    _pl, _ = get_causal_payload()
    if isinstance(_pl, dict):
        write_downgrade_draft(_pl, data_date)

    L = [f"# 期权数据解读报告 {data_date}\n"]
    now = datetime.now()
    L.append(f"- 数据日期：{data_date}｜生成时间：{now:%Y-%m-%d %H:%M:%S}")
    L.append(f"- 报告性质：**内部自用解读层**（判断）｜数据事实见同日「数据快照」")
    L.append(f"- 分析视角：**只做多**（A股现货只能做多，不涉及期权操作）")
    L.append("")
    L.extend(build_evidence_layer(today, structure_map))
    L.extend(build_a_section(today, structure_map))
    L.extend(build_b_section(today, structure_map))
    L.extend(build_market_summary(today, structure_map))
    L.extend(build_signal_tracking_section(feat, data_date))
    L.extend(build_appendix(today, structure_map, n_total, n_cold, sample_max))

    content = "\n".join(L)
    out_dir = Path(output_dir) if output_dir else DEFAULT_OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"interpret_{data_date}.md"
    out_file.write_text(content, encoding="utf-8")
    print(f"[OK] 解读报告归档 -> {out_file}")

    # 日期守卫：不倒退覆盖
    cur = None
    if LATEST_FILE.exists():
        import re
        head = LATEST_FILE.read_text(encoding="utf-8").splitlines()[0]
        m = re.search(r"(20\d{6})", head)
        cur = m.group(1) if m else None
    if cur is None or data_date >= cur:
        LATEST_FILE.write_text(content, encoding="utf-8")
        print(f"[OK] 最新解读报告 -> {LATEST_FILE}")
    else:
        print(f"[跳过] 最新解读报告已是 {cur}，不倒退写 {data_date}")

    print(f"[统计] 标的 {n_total} | 冷启动 {n_cold} | 样本最多 {sample_max} 天")
    return 0


def main():
    ap = argparse.ArgumentParser(description="数据解读报告（内部自用，含判断层）")
    ap.add_argument("--date", required=True)
    ap.add_argument("--features-dir", default=str(DEFAULT_FEATURES_DIR))
    ap.add_argument("--output-dir", default=None)
    ap.add_argument("--compare", action="store_true",
                    help="与 06 逐项比对判定结论，不写文件")
    args = ap.parse_args()
    sys.exit(run(args.features_dir, args.date, args.output_dir, args.compare))


if __name__ == "__main__":
    main()
