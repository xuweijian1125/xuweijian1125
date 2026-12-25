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

SCRIPT_VERSION = "0.6.2"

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
        "data/features/long_history_pct_current.parquet（04b 产出，缺失则观测节降级跳过）",
        "data/features/pcr_long_history_current.parquet（04c 产出，缺失则观测节降级跳过）",
        "data/features/pcr_long_history_state.json（04c 记账，跨源偏差/截断等披露字段来源）",
    ],
    "outputs": [
        "日报/期权观测系统/归档/interpret_{date}.md（内部归档，按日留存）",
        "日报/期权观测系统/最新/最新解读报告.md（每次覆盖）",
    ],
    "key_functions": ["run", "build_verdict_block", "build_stock_section",
                       "build_appendix", "_verdict_a", "build_long_history_section",
                       "build_long_history_pcr_section"],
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
        "系统上线初期样本少，绝大多数规则未验证，不得写成已验证结论",
        "v0.5.0(2026-12-24): 因果检验能力线整体移除，系统以解读市场情绪为方向。"
        "凡涉及机制驱动力的措辞一律标注「未经实证验证的机制假设」，"
        "禁止重新引入检验编号、样本需求、效应值等因果口径",
        "v0.6.0(2026-12-25): 新增长历史 IV 分位观测节（批3 接线）。"
        "**只读** 04b 的 long_history_pct_current.parquet，到期日回退已由 04b 单点应用，"
        "本脚本禁止重算分位或重做回退（曾有多处各存一份口径导致漂移的教训）；"
        "长历史分位后缀 _lpct_* 与短历史 _pct_* **口径已实测证伪不可互换**"
        "（iv_term_spread vs term_near_far 相关仅 −0.4679），禁止混读或相互替代；"
        "rules gate=enabled:false，本节纯观测不进任何判定/投票；"
        "产物缺失（补跑链不含 04b）时优雅降级跳过，不得让整份报告崩",
        "v0.6.1(2026-12-25): 新增长历史 PCR 分位观测节（批4-C 收口）。"
        "**只读** 04c 的 pcr_long_history_current.parquet + 同名 state.json，"
        "跨源偏差/join 覆盖度/contract_map 截断三项披露字段**必须原样转述**"
        "（04c 的 cross_source_note 末句明写「披露责任在消费端 06r」）；"
        "★长窗分位**只接观测层、不接判定层**，实测依据存于 "
        "工作区/批4C_复核补录_G5至G10_20261225.md：①PCR 侧口径兼容"
        "（重叠期相关 +0.990001、投票语义两轨一致率 100%）；"
        "②SKEW 侧不兼容（短表投票列 near_skew 与长表 iv_near_skew 相关仅 "
        "+0.1547、到期桶错位一档、长窗分位永久贴地 4/6 标的=0.0，"
        "接入即命中 common/option_direction.py:26-28 防范的「永久单边」）；"
        "③option_direction_score 要求两票同窗才给 A/B 级，单升 PCR 会让 "
        "grade 恒为 C（consistency=部分），判定层净收益为负；"
        "④gate 无机械阻断分支（只控本节披露文案），翻它不产生接入效果，"
        "且 rules.json 位于 data/long_history/config/ 下、改它触发只读红线，"
        "故 gate 维持 false。**禁止在未修复 skew 桶错位前把长窗分位接进投票链。**",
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

def _verdict_a(r, st, signals):
    """A区（自身期权观测）判断：只陈述可核对的事实。

    v0.3.0（用户 2026-11-29 指令"执行A"）：删除全部未验证因果表述。
    原版写"正Gamma压制涨势""负Gamma形成正反馈""下跌可能加速"，
    这些是机制假设，从未获得实证支持。既然驱动力未被证实，就不能写
    "压制""加速""正反馈"，也不给操作建议——操作建议建立在因果之上，
    因果不成立则建议无根基。

    v0.5.0（2026-12-24）：因果检验能力线整体移除，系统以解读市场情绪为方向。
    涉及机制驱动力的措辞一律标注为「未经实证验证的机制假设」，不再引用
    任何检验编号、样本需求或效应值。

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
            parts.append(
                "**突破与正GEX同时出现，但「正Gamma会压制后续涨幅」尚未被证实**"
                "——属未经实证验证的机制假设，本报告不据此下判断。"
            )
        elif gex is not None and gex < 0:
            parts.append(
                "**突破与负GEX同时出现，「负Gamma会助推涨幅」同样尚未被证实**"
                "——属未经实证验证的机制假设。"
            )
        parts.append("后续涨跌方向本报告无法预判，请自行结合其他信息。")
        return ("".join(parts), "事实可用｜机制假设未验证")

    # 破PutWall：只陈述位置事实与历史实测方向，不给方向性推断
    if wall == "破PutWall":
        head = "**现价已跌破近月PutWall**，下方无持仓墙支撑。"
        body = (
            "注意：教科书常说「破PutWall后下跌加速」，但本系统历史自测**方向相反**"
            "（破墙后5日收益未更低）；该机制假设未经实证验证，本报告不据此预判方向。"
        )
        return (head + body, "事实可用｜机制假设未验证")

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
            f"至于谁对未来更有指示性，属未验证问题。"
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
            f"「突破后加速上涨」这一驱动力尚未获得实证支持"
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

    v0.5.0（2026-12-24）：因果检验能力线整体移除。破墙三行原读当日检验的
    次数/效应值，现无数据来源，一律以「—」占位并标「未验证」。
    表格保留 4 列表头与全部 5 行，列数与表头严格对齐，避免 markdown 渲染错乱。
    """
    L = ["## 四、证据强度总表（哪些结论现在能信）\n"]
    L.append(
        f"> 系统当前仅 **{sample_max} 个交易日**样本（远低于统计推断所需的 60+ 日），"
        f"下表如实列出各规则的实证状态。**未验证的结论只能当参考，不能当依据。**\n"
    )

    # v0.5.0：实证数据来源已随因果能力线移除，破墙三行无当日次数/效应值可填，
    # 一律占位。原 _row(r) 的非 None 分支已无调用方，一并删除避免死代码。
    _PH = ("—", "—", "**未验证**")
    h4, v4, s4 = _PH
    h5, v5, s5 = _PH
    h3, v3, s3 = _PH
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

    L.append("## 五、口径与边界\n")
    L.append(f"- 样本：{n_total} 标的，冷启动 {n_cold}/{n_total}，最多 {sample_max} 天；"
             f"冷启动期分位类指标不可用于回归推断。")
    L.append("- 机制分两套：A区=自身期权机制；B区=代理加权机制（未验证，仅旁证）。")
    L.append("- 放大/牵制分是相对评分非概率，1.00 不等于确定。")
    L.append("- 有否决标签时以否决后标签为准，不取牵制数值。")
    L.append("- 反向旁证不计入信号计数。")
    L.append("- **GEX 方向依赖「持仓量推断做市商多空」假设**，学术对其测量效度有争议，"
             "宜视为描述性指标而非因果证据。")
    L.append("")
    L.append("## 六、使用边界\n")
    L.append("> **本报告仅内部自用，不得对外发布。** 含看多/风险计数与机制判定，"
             "对外发布构成投资咨询边界风险。对外请使用「数据快照」"
             "（纯客观指标+方法教学+口径声明）。\n")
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


# ---- 长历史（11 年）IV 分位观测节（v0.6.0 新增，批3 接线）----

# 列名照抄 04b 的 LH_LEVELS，中文标签仅用于展示，不参与任何计算
LH_FEATURE_CN = {
    "iv_near_atm": "近月 ATM 隐波",
    "iv_far_atm": "远月 ATM 隐波",
    "iv_mid_atm": "中月 ATM 隐波",
    "iv_term_spread": "期限利差（远−近）",
    "iv_hv_ratio_near": "近月 IV/HV 比",
    "iv_near_skew": "近月偏度",
    "iv_far_skew": "远月偏度",
    "rr25_near": "近月 25Δ 风险逆转",
    "rr25_far": "远月 25Δ 风险逆转",
    "rr_term": "风险逆转期限差",
}
LH_FEATURE_ORDER = list(LH_FEATURE_CN.keys())


def _lh_num(v, nd=4):
    """数值格式化：NaN 一律显示「—」，绝不用 0 占位（缺失不冒充）。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "—"
    if f != f:  # NaN
        return "—"
    return f"{f:.{nd}f}"


def _lh_pct(v, nd=1):
    """分位格式化：0~100，NaN 显示「—」。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "—"
    if f != f:
        return "—"
    return f"{f:.{nd}f}"


def _short_pct_stats(features_dir, data_date):
    """实时统计短历史分位的可得性，用于与长历史对照。

    ★刻意现场计算而非写死数字：cold_start 比例与 sample_days 会随日链
    推进逐日变化，写死会让报告在某天开始说谎。取不到就返回 None，
    调用方据此省略对照行，不猜。
    """
    import pandas as pd
    try:
        p = Path(features_dir) / f"features_pct_{data_date}.parquet"
        if not p.is_file():
            return None
        df = pd.read_parquet(p)
        if df.empty:
            return None
        main_cols = [c for c in df.columns
                     if c.endswith("_pct") and not c.endswith(tuple(f"_pct_{w}" for w in (60, 120, 252)))]
        n_cell = len(df) * len(main_cols) if main_cols else 0
        n_ok = int(df[main_cols].notna().sum().sum()) if main_cols else 0
        return {
            "n_rows": int(len(df)),
            "n_cold": int(df["cold_start"].sum()) if "cold_start" in df.columns else None,
            "sample_max": int(df["sample_days"].max()) if "sample_days" in df.columns else None,
            "pct_cells": n_cell,
            "pct_ok": n_ok,
            "pct_rate": (n_ok / n_cell * 100.0) if n_cell else None,
        }
    except Exception:
        return None


def build_long_history_section(features_dir, data_date) -> list[str]:
    """长历史 IV 分位观测节（只读消费 04b 产物，零判定、零重算）。

    这一节回答的问题是：「当前隐波水平在该标的 11 年历史上算高还是低」。
    短历史只有 34 个交易日，04 的 252 日主窗**结构性算不出来**，
    这个问题在批3 接线前无法回答。

    边界（与 04b 同一套，逐条对应 long_history/README §四）：
      - 只读 data/features/long_history_pct_current.parquet；
      - **不在本脚本重算分位、不重做到期日回退**——回退已由 04b 单点应用，
        这里再算一遍就会出现两套口径，是本项目反复踩过的漂移源；
      - 不进任何判定/投票，rules gate=enabled:false 期间纯观测；
      - 产物缺失（补跑链不含 04b）时优雅降级，绝不让整份报告崩。
    """
    import pandas as pd

    L = ["### 附：长历史 IV 分位（11 年参照）\n"]
    src = Path(features_dir) / "long_history_pct_current.parquet"
    if not src.is_file():
        L.append(
            f"> 未找到长历史分位产物（`{src.name}`）。长历史是**冻结快照**且不在补跑链内，"
            "需单独运行 `04b_long_history_percentile.py` 生成。本节跳过，不影响其余章节。\n"
        )
        return L

    try:
        cur = pd.read_parquet(src)
    except Exception as e:
        L.append(f"> 长历史分位产物读取失败：{type(e).__name__}: {e}。本节跳过。\n")
        return L
    if cur.empty:
        L.append("> 长历史分位产物为空表，本节跳过。\n")
        return L

    cur["code"] = cur["code"].astype(str)
    cur["feature"] = cur["feature"].astype(str)

    # ---- 元信息与诚实披露 ----
    r0 = cur.iloc[0]
    gate = r0.get("gate_enabled")
    L.append(
        f"> 数据源：`long_history/features/iv_term_long_by_code.parquet`"
        f"（11 年逐日聚合，6 个 ETF 期权标的）｜"
        f"判据 rules v{r0.get('rules_version') or '—'}"
        f"｜生成于 {r0.get('generated_at', '—')}\n"
    )
    if gate is not True:
        L.append(
            "> ⚠ **判据 gate 未启用（enabled=false）**：本节是**只读观测层**，"
            "不参与任何方向判定、不进期权方向投票链。把它当决策依据属于越界使用。\n"
        )

    asofs = sorted({str(x) for x in cur["asof_date"].dropna().unique()})
    lags_cal = sorted({int(x) for x in pd.to_numeric(cur["snapshot_lag_cal_days"], errors="coerce").dropna().unique()})
    L.append(
        f"> **数据日 = {data_date}，但长历史是冻结快照**：快照内最新交易日 "
        f"{r0.get('lh_last_date', '—')}，相对数据日滞后 "
        f"{('、'.join(str(x) for x in lags_cal) + ' 个日历日') if lags_cal else '—'}"
        f"（长历史无重建脚本在位，不会随日链自动更新）。\n"
    )
    L.append(
        f"> **到期日回退已应用**：各指标取 ≤ 数据日的最近一个非空值，实际数据日 "
        f"{('、'.join(asofs)) if asofs else '—'}。"
        "近月合约在到期日附近会缺失或失真（临期隐波飙升），故必须回退——"
        "**下表的「当前值」不是数据日当天的值，读的时候请连带 asof 日期一起看。**\n"
    )

    # ---- 与短历史对照（实时计算，不写死）----
    ss = _short_pct_stats(features_dir, data_date)
    if ss:
        L.append(
            f"> **为什么需要这一节**：短历史分位表当日 {ss['n_rows']} 行，"
            f"冷启动 {('—' if ss['n_cold'] is None else str(ss['n_cold']))}/{ss['n_rows']}，"
            f"样本最多 **{('—' if ss['sample_max'] is None else str(ss['sample_max']))} 个交易日**"
            f"——而 04 的主分位窗口是 **252 日**，样本不足导致主分位列仅 "
            f"{('—' if ss['pct_rate'] is None else format(ss['pct_rate'], '.1f') + '%')} "
            f"非空（{ss['pct_ok']}/{ss['pct_cells']} 格）。"
            "长历史提供 863~2883 个交易日的真实窗口，"
            "使「当前隐波在该标的历史上处于什么位置」第一次可算。\n"
        )

    # ---- 口径不可互换警告（实测证伪数据）----
    L.append(
        "> ★ **长历史分位（`_lpct_*`）与短历史分位（`_pct_*`）口径不可互换。**"
        "两者曾尝试拼接，实测证伪：长表 `iv_term_spread`（定义＝远月−近月）与短表 "
        "`term_near_far` 相关系数仅 **−0.4679**；`iv_near_atm` 与短表 `atm_iv` 存在系统偏 "
        "**+0.02095**（最大差 0.15670）；`iv_near_skew` 与 `skew_near` 最大差 **1.21267**。"
        "根因是近月桶定义与临期处理不同。**本节数值只能与本节自己的历史比，"
        "不能与正文 A/B 区的短历史分位混读或相互替代。**\n"
    )

    # ---- 覆盖标的披露 ----
    codes = sorted(cur["code"].unique().tolist())
    outside = [c for c in codes if c not in A_CODES]
    L.append(f"> 覆盖标的 {len(codes)} 个：{'、'.join(codes)}。")
    if outside:
        L.append(
            f"> 其中 {'、'.join(outside)} 不在本报告 A 区清单（A_CODES，{len(A_CODES)} 个）内，"
            "长历史有数据但正文 A/B 区未覆盖，此处如实列出、不并入任何计数。\n"
        )
    else:
        L.append("")

    # ---- 逐标的具体表 ----
    n_unavail = int((~cur["available"].astype(bool)).sum())
    for code in codes:
        sub = cur[cur["code"] == code]
        if sub.empty:
            continue
        sr = sub.iloc[0]
        n_days = sr.get("n_days_le_data_date")
        L.append(f"#### {code}\n")
        L.append(
            f"- 长历史可用交易日（≤ 数据日）：**{_lh_num(n_days, 0)}** 天"
            f"｜冷启动门槛 60 天：{'未过' if bool(sr.get('lh_cold_start')) else '已过'}"
        )
        L.append("| 指标 | 值（asof） | 数据日 | 252日分位 | 504日分位 | 全历史分位 | 窗口有效样本 | 回退滞后 |")
        L.append("|---|---|---|---|---|---|---|---|")
        for feat in LH_FEATURE_ORDER:
            row = sub[sub["feature"] == feat]
            cn = LH_FEATURE_CN.get(feat, feat)
            if row.empty:
                L.append(f"| {cn} | — | — | — | — | — | — | — |")
                continue
            r = row.iloc[0]
            if not bool(r.get("available")):
                why = r.get("unavailable_reason") or "无可用值"
                L.append(f"| {cn} | — | — | — | — | — | — | 缺（{why}） |")
                continue
            valid = f"{_lh_num(r.get('n_valid_252'), 0)}/{_lh_num(r.get('n_valid_504'), 0)}/{_lh_num(r.get('n_valid_all'), 0)}"
            L.append(
                f"| {cn} | {_lh_num(r.get('value'))} | {r.get('asof_date', '—')} "
                f"| {_lh_pct(r.get('lpct_252'))} | {_lh_pct(r.get('lpct_504'))} "
                f"| {_lh_pct(r.get('lpct_all'))} | {valid} "
                f"| {_lh_num(r.get('lag_trading_days'), 0)} 日 |"
            )
        L.append("")

    # ---- 读法说明 ----
    L.append(
        "> **怎么读这张表**：分位 = 该标的自身历史上**低于**当前值的交易日占比 ×100。"
        "80 表示比历史上 80% 的日子都高，20 表示比 80% 的日子都低。"
        "三档窗口含义：252 日≈一年（与短历史主窗同长度但样本充足）、504 日≈两年、"
        "全历史＝该标的自上市以来（各标的起点不同：510050 自 2015-02、588000 自 2023-06）。\n"
    )
    L.append(
        "> **可信度看「窗口有效样本」不看天数**：格式为 252窗/504窗/全历史窗内的非空值个数。"
        "算法硬门槛是**至少 10 个有效值**，不足则该格分位为空（显示「—」）而非记 0。"
        "长历史里近月桶有 4.9~5.6% 的天然缺失（到期日附近），"
        "所以有效样本数会略小于窗口长度，这是正常的。\n"
    )
    if n_unavail:
        reasons = cur.loc[~cur["available"].astype(bool), "unavailable_reason"].value_counts().to_dict()
        detail = "；".join(f"{k} {v} 格" for k, v in reasons.items())
        L.append(f"> 本次有 **{n_unavail}** 格无值（{detail}）。已如实留空，未做任何填充或插值。\n")
    L.append(
        "> **边界**：本节数值**未经任何方向性验证**，不构成买卖依据。"
        "长历史判据（`iv_history_rules.json`）已 sealed，gate 未启用；"
        "若要让它参与判定，须先完成有效性检验并经用户单独批准。\n"
    )

    return L


def build_long_history_pcr_section(features_dir, data_date) -> list[str]:
    """长历史 PCR 分位观测节（只读消费 04c 产物，零判定、零重算）。

    v0.6.1 新增（批4-C 收口）。这一节回答的问题是：「当前 put/call 比
    在该标的 11 年历史上算高还是低」——市场情绪的分位参照。

    ★为什么只接观测层、不接判定层（实测依据见
    工作区/批4C_复核补录_G5至G10_20261225.md 的 G1~G9）：
      - PCR 侧口径与短历史**兼容**：重叠期相关 +0.990001、符号一致 100%，
        生产投票语义下两轨一致率 100.0%（24 行双侧均出票）；
      - SKEW 侧**不兼容**：短表投票列 near_skew 与长表 iv_near_skew 相关仅
        +0.1547、5/6 标的均值符号相反（到期桶整体错位一档）；且长窗 skew
        分位永久贴地（4/6 标的 = 0.0，交叉表中从不投 bear），接入即命中
        common/option_direction.py:26-28 明令防范的「永久单边」；
      - option_direction_score 要求两票同窗才给 A/B 级（背离 → grade D），
        单升 PCR 会让 skew 留在 20 日短窗（A 区能出票仅 18.7%）而 PCR 用
        252 日长窗 ⇒ 多数交易日 consistency="部分" ⇒ grade 恒为 C，
        判定层净收益为负。
      ⇒ 长窗分位只作观测参照，不进投票链；rules gate 维持 enabled=false
        在「不接判定」的前提下才是正确状态，故本次**不翻 gate**。

    边界（与 04c 同一套）：
      - 只读 data/features/pcr_long_history_current.parquet 与同名 state.json
        （披露字段取自 04c 记账，本脚本不重算、不猜）；
      - 不重算分位、不重做到期日回退（回退已由 04c 单点应用，
        这里再算一遍就会出现两套口径，是本项目反复踩过的漂移源）；
      - 不进任何判定/投票；
      - 产物缺失（补跑链不含 04c）时优雅降级跳过，绝不让整份报告崩。
    """
    import json
    import pandas as pd

    # 列名照抄 04c 的 PCR_LEVELS，中文标签仅用于展示，不参与任何计算。
    # 「闸」= near 桶到期日闸（median(dte) < 0.005 → 置 NaN，临期失真）
    cn = {
        "near_pcr": "近月 PCR 持仓量（闸内）",
        "near_pcr_vol": "近月 PCR 成交量（闸内）",
        "far_pcr": "远月 PCR 持仓量",
        "far_pcr_vol": "远月 PCR 成交量",
        "mid_pcr": "中月 PCR 持仓量",
        "all_pcr": "全到期 PCR 持仓量",
        "all_pcr_vol": "全到期 PCR 成交量",
        "pcr_oi": "近月 PCR 持仓量（闸外恒算）",
        "pcr_vol": "近月 PCR 成交量（闸外恒算）",
        "term_slope_pcr": "PCR 期限差（近−远）",
    }
    order = list(cn.keys())
    near_feats = ("near_pcr", "near_pcr_vol", "term_slope_pcr")

    L = ["### 附：长历史 PCR 分位（11 年参照）\n"]
    src = Path(features_dir) / "pcr_long_history_current.parquet"
    if not src.is_file():
        L.append(
            f"> 未找到长历史 PCR 分位产物（`{src.name}`）。长历史是**冻结快照**且不在补跑链内，"
            "需单独运行 `04c_long_history_pcr.py` 生成。本节跳过，不影响其余章节。\n"
        )
        return L

    try:
        cur = pd.read_parquet(src)
    except Exception as e:
        L.append(f"> 长历史 PCR 分位产物读取失败：{type(e).__name__}: {e}。本节跳过。\n")
        return L
    if cur.empty:
        L.append("> 长历史 PCR 分位产物为空表，本节跳过。\n")
        return L

    cur["code"] = cur["code"].astype(str)
    cur["feature"] = cur["feature"].astype(str)

    # ---- 04c 记账（★披露义务在消费端，见 state.cross_source_note 末句）----
    st = {}
    sp = Path(features_dir) / "pcr_long_history_state.json"
    if sp.is_file():
        try:
            st = json.loads(sp.read_text(encoding="utf-8")) or {}
        except Exception:
            st = {}
    ji = st.get("join_info") or {}
    ct = st.get("cmap_truncation") or {}

    r0 = cur.iloc[0]
    lr = st.get("levels_range") or []
    lr_txt = f"{lr[0]}~{lr[1]}" if len(lr) == 2 else "—"
    L.append(
        f"> 数据源：qqday 日行情 × contract_map 合约映射（04c 重建，"
        f"source_tag=`{r0.get('source_tag', '—')}`）｜11 年日度序列 {lr_txt}、"
        f"{_lh_num(st.get('levels_trading_days'), 0)} 个交易日、"
        f"{len(st.get('levels_codes') or [])} 个标的｜"
        f"判据 rules v{r0.get('rules_version') or '—'}｜生成于 {r0.get('generated_at', '—')}\n"
    )
    if r0.get("gate_enabled") is not True:
        L.append(
            "> ⚠ **判据 gate 未启用（enabled=false）**：本节是**只读观测层**，"
            "不参与任何方向判定、不进期权方向投票链。把它当决策依据属于越界使用。\n"
        )

    # ---- 快照数据日 vs 报告数据日（两者可能不同，必须分开写）----
    snap_date = str(r0.get("data_date", "—"))
    if snap_date == str(data_date):
        tail = "（一致）"
    else:
        tail = (f"（**不一致**：长历史 PCR 是冻结快照、不随日链更新，"
                f"下表数值对应 {snap_date} 而非 {data_date}）")
    L.append(
        f"> **快照数据日 = {snap_date}，本报告数据日 = {data_date}**{tail}"
        f"｜快照内最新交易日 {r0.get('lh_last_date', '—')}\n"
    )

    # ---- 到期日回退（near 桶与其他桶 asof 不同，必须分列）----
    asofs = sorted({str(x) for x in cur["asof_date"].dropna().unique()})
    near_asof = sorted({str(x) for x in
                        cur.loc[cur["feature"].isin(near_feats), "asof_date"].dropna().unique()})
    other_asof = sorted({str(x) for x in
                         cur.loc[~cur["feature"].isin(near_feats), "asof_date"].dropna().unique()})
    L.append(
        f"> **到期日回退已应用**：各指标取 ≤ 快照数据日的最近一个非空值。"
        f"近月桶（含期限差）实际数据日 {('、'.join(near_asof)) or '—'}，"
        f"其余桶 {('、'.join(other_asof)) or '—'}（全部 asof：{('、'.join(asofs)) or '—'}）。"
        f"近月合约临期时 PCR 会失真，故 04c 施加到期日闸"
        f"（median(dte) < 0.005 → 置 NaN），11 年序列内共触发 "
        f"**{_lh_num(st.get('near_gate_triggered'), 0)}** 次。"
        "**下表的「当前值」不是数据日当天的值，读的时候请连带 asof 日期一起看。**\n"
    )

    # ---- ★跨源偏差（04c 记账原文，明确要求由 06r 披露）----
    csn = st.get("cross_source_note")
    if csn:
        L.append(f"> ★ **跨源偏差（04c 记账原文）**：{csn}\n")

    # ---- ★三表 join 覆盖度 ----
    cov = ji.get("join_coverage_of_qq_pct")
    if cov is not None:
        L.append(
            f"> ★ **重建覆盖度**：三表 join 命中 qqday 全市场行情行的 "
            f"**{_lh_num(cov, 2)}%**（{_lh_num(ji.get('join_rows'), 0)} / "
            f"{_lh_num(ji.get('qq_rows'), 0)} 行）。未匹配的 "
            f"{_lh_num(ji.get('qq_rows_unmatched'), 0)} 行主体是**非目标标的**合约"
            f"（本次只重建 6 个 ETF 期权标的，映射表内另有 "
            f"{_lh_num(ji.get('cm_rows_dropped'), 0)} 个非目标合约被排除），"
            "**不是数据丢失**。\n"
        )

    # ---- ★contract_map 时间截断（已知缺口，未修复）----
    if ct.get("truncated"):
        aff = ct.get("affected_dates") or []
        uc = [str(x) for x in (ct.get("unmatched_contracts") or [])[:8]]
        span = f"（{aff[0]}~{aff[-1]}）" if aff else ""
        L.append(
            f"> ⚠ **contract_map 存在时间截断（已知缺口，尚未修复）**：映射表停在 "
            f"`{ct.get('cm_last_seen_max', '—')}`，而 qqday 行情到 "
            f"`{ct.get('qq_date_max', '—')}`。截断日后有 "
            f"**{_lh_num(ct.get('n_unmatched_contracts'), 0)}** 个新上市合约有行情无映射"
            f"（{'、'.join(uc)}），inner merge 已丢弃 "
            f"**{_lh_num(ct.get('qq_rows_unmatched_after_cutoff'), 0)}** 行（不猜不补），"
            f"影响末端 {len(aff)} 个交易日{span}。"
            "**故近月末端的 PCR 可能系统性偏低（少了新合约的贡献）**，"
            "修复须重跑映射抓取后重算 04c。\n"
        )

    # ---- 与短历史 / 与上一节 IV 的口径关系 ----
    L.append(
        "> ★ **本节与短历史 PCR 口径兼容，但长窗 skew 不可用，故本节只有 PCR。**"
        "实测（重叠期 33 个交易日）：长窗 `near_pcr` 与短表 `near_pcr` 相关 "
        "**+0.990001**、符号一致 100%、平均绝对相对偏差 1.17%；生产投票语义下"
        "两轨一致率 **100.0%**（24 行双侧均出票）。"
        "但长窗 skew 与短表投票列 `near_skew` 相关仅 **+0.1547**（到期桶错位一档）、"
        "且分位永久贴地 ⇒ **skew 的长窗版本在口径修复前不得进任何判定**。"
        "分位后缀 `_lpct_*` 与短历史 `_pct_*` 仍不可互换（窗口长度不同：252/504/全历史 vs 20 日）。\n"
    )

    # ---- 覆盖标的披露 ----
    codes = sorted(cur["code"].unique().tolist())
    outside = [c for c in codes if c not in A_CODES]
    L.append(f"> 覆盖标的 {len(codes)} 个：{'、'.join(codes)}。")
    if outside:
        L.append(
            f"> 其中 {'、'.join(outside)} 不在本报告 A 区清单（A_CODES，{len(A_CODES)} 个）内，"
            "长历史有数据但正文 A/B 区未覆盖，此处如实列出、不并入任何计数。\n"
        )
    else:
        L.append("")

    # ---- 逐标的具体表 ----
    n_unavail = int((~cur["available"].astype(bool)).sum())
    for code in codes:
        sub = cur[cur["code"] == code]
        if sub.empty:
            continue
        sr = sub.iloc[0]
        L.append(f"#### {code}\n")
        L.append(
            f"- 长历史可用交易日（≤ 快照数据日）：**{_lh_num(sr.get('n_days_le_data_date'), 0)}** 天"
            f"｜长历史样本 **{_lh_num(sr.get('lh_sample_days'), 0)}** 天"
            f"｜冷启动门槛 60 天：{'未过' if bool(sr.get('lh_cold_start')) else '已过'}"
        )
        L.append("| 指标 | 值（asof） | 数据日 | 252日分位 | 504日分位 | 全历史分位 | 窗口有效样本 | 回退滞后 |")
        L.append("|---|---|---|---|---|---|---|---|")
        for feat in order:
            row = sub[sub["feature"] == feat]
            label = cn.get(feat, feat)
            if row.empty:
                L.append(f"| {label} | — | — | — | — | — | — | — |")
                continue
            r = row.iloc[0]
            if not bool(r.get("available")):
                why = r.get("unavailable_reason") or "无可用值"
                L.append(f"| {label} | — | — | — | — | — | — | 缺（{why}） |")
                continue
            valid = (f"{_lh_num(r.get('n_valid_252'), 0)}/"
                     f"{_lh_num(r.get('n_valid_504'), 0)}/{_lh_num(r.get('n_valid_all'), 0)}")
            L.append(
                f"| {label} | {_lh_num(r.get('value'))} | {r.get('asof_date', '—')} "
                f"| {_lh_pct(r.get('lpct_252'))} | {_lh_pct(r.get('lpct_504'))} "
                f"| {_lh_pct(r.get('lpct_all'))} | {valid} "
                f"| {_lh_num(r.get('lag_trading_days'), 0)} 日 |"
            )
        L.append("")

    # ---- 读法说明 ----
    L.append(
        "> **怎么读这张表**：PCR = put 数 ÷ call 数（持仓量口径用 oi、成交量口径用 vol）。"
        "分位 = 该标的自身历史上**低于**当前值的交易日占比 ×100："
        "80 表示比历史上 80% 的日子都高，20 表示比 80% 的日子都低。"
        "三档窗口：252 日≈一年、504 日≈两年、全历史＝该标的自上市以来"
        "（起点不同：510050 自 2015-02、588000 自 2023-06，故样本 861~2884 天不等）。\n"
    )
    L.append(
        "> **「闸内」与「闸外」的区别**：`near_pcr`/`near_pcr_vol` 施加了到期日闸"
        "（近月合约 median(dte) < 0.005 时置 NaN，避免临期失真）；"
        "`pcr_oi`/`pcr_vol` 是同一公式的**闸外恒算**版本，临期日仍有值。"
        "两者在闸未触发时数值相同、触发时只有闸外版本有数——"
        "对照这两行即可判断当前近月值是否受临期效应影响。\n"
    )
    L.append(
        "> **可信度看「窗口有效样本」不看天数**：格式为 252窗/504窗/全历史窗内的非空值个数。"
        "算法硬门槛是**至少 10 个有效值**，不足则该格分位为空（显示「—」）而非记 0。\n"
    )
    if n_unavail:
        reasons = cur.loc[~cur["available"].astype(bool), "unavailable_reason"].value_counts().to_dict()
        detail = "；".join(f"{k} {v} 格" for k, v in reasons.items())
        L.append(f"> 本次有 **{n_unavail}** 格无值（{detail}）。已如实留空，未做任何填充或插值。\n")
    L.append(
        "> **边界**：本节数值**未经任何方向性验证**，不构成买卖依据。"
        "「PCR 高低 ↔ 市场情绪」是市场通行的解读惯例，本系统**未做实证检验**；"
        "长历史判据（`iv_history_rules.json`）已 sealed、gate 未启用，"
        "若要让它参与判定，须先完成有效性检验并经用户单独批准。\n"
    )

    return L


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
    L.extend(build_long_history_section(feat, data_date))
    L.extend(build_long_history_pcr_section(feat, data_date))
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
