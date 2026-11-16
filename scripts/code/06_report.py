"""06_report.py (v0.4.10)

日报输出：
  reports/daily_report_{date}.md   ← 完整版归档
  最新日报.md                       ← 完整版（根目录，每次覆盖，有日期守卫）

v0.4.10 变更（结构微调）：
- 最新日报.md 直接写完整版，不再写速览版；
- 一句话结论从每个标的标题下移到末尾（天气解读之后）；
- 去掉 build_brief_section 调用（函数保留不再使用，A区开头不再重复速览）；
- 其余与 v0.4.9 一致：interpret_row 每个状态词后是“含义/该关注”。

v0.4.9 变更：interpret_row 每个状态词后加“含义/该关注”，不是定义。
v0.4.8 变更：速览版（最新日报.md）+ 完整版（reports/）；interpret_row 组合含义。
v0.4.7 变更：正文术语后加短括号解释，末尾加术语速查。
v0.4.6 变更：display.term_style 可选 weather / plain / both。
v0.4.4 变更：_get_direction_tag；display.use_direction_v2 控制旧列/v2 列。
v0.4.3 变更：today.empty 时报错；最新日报.md 加日期守卫。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional
import numpy as np
import pandas as pd

from common.config import load_settings

SCRIPT_VERSION = "0.4.20"

SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT_ENV = os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_PROJECT_ROOT_ENV) if _PROJECT_ROOT_ENV else SCRIPT_DIR.parent
DEFAULT_FEATURES_DIR = str(PROJECT_ROOT / "data" / "features")
DEFAULT_REPORTS_DIR = str(PROJECT_ROOT / "reports")
LATEST_REPORT = PROJECT_ROOT / "最新日报.md"

_SETTINGS = load_settings()
_DISPLAY = _SETTINGS.get("display", {})
USE_DIRECTION_V2 = bool(_DISPLAY.get("use_direction_v2", False))

_TERM_STYLE = str(_DISPLAY.get("term_style", "weather")).lower()
if _TERM_STYLE not in ("weather", "plain", "both"):
    _TERM_STYLE = "weather"

MODULE_INFO = {
    "name": "06_report.py",
    "version": "0.4.20",
    "inputs": ["data/features/features_pct_{date}.parquet", "data/features/features_today_{date}.parquet"],
    "outputs": [
        "reports/daily_report_{date}.md（完整版归档）",
        "最新日报.md（完整版，根目录，每次覆盖，有日期守卫）",
    ],
    "key_functions": [
        "weather_commentary", "build_a_section", "build_b_section", "run",
        "_get_direction_tag", "_map_sky", "_map_wind", "_compose_term",
        "interpret_row",
    ],
    "anchors_a": [
        "资金", "近忧（近月）", "远虑（远月）", "伏笔（背离）",
        "天气解读", "当前天气", "近忧", "远虑", "伏笔", "资金",
    ],
    "anchors_b": ["当前天气", "持续性", "资金", "代理传导"],
    "anchors_global": ["免责声明", "背离模式说明"],
    "preserved_features": [
        "A区近忧/远虑/伏笔三节",
        "B区天气解读（当前天气+持续性+资金）",
        "B区代理传导（未验证标记）",
        "A区六层天气解读",
        "日报归档到 reports/，根目录保留最新日报.md",
        "v0.4.14: A/B 区各加“资金”行，天气解读加“资金”键",
    ],
    "known_pitfalls": [
        "B区build_b_section曾被砍成3行，丢失天气解读——替换时必须保留anchors_b全部锚点",
        "A区三节（近忧/远虑/伏笔）曾被误删——替换build_a_section时必须保留",
        "输出目录用绝对路径（PROJECT_ROOT/reports），不依赖 cwd",
        "v0.4.3: today.empty 时报错，不再 fallback 到全量 df",
        "v0.4.3: 最新日报.md 加日期守卫，只有 data_date >= 当前日期才覆盖，不回退",
        "v0.4.4: display.use_direction_v2 控制用旧列还是 v2 列；默认 false",
        "v0.4.6: display.term_style 控制天气词/大白话/两者；默认 weather，标题和锚点不动",
        "v0.4.7: 正文术语后加短括号解释，末尾加术语速查；天气解读那节不加括号",
        "v0.4.8: interpret_row 负责组合含义",
        "v0.4.9: interpret_row 每个状态词后加“含义/该关注”，不是定义",
        "v0.4.10: 最新日报.md 直接写完整版；一句话结论移到每个标的末尾（天气解读之后）；build_brief_section 不再调用",
        'v0.4.14: share_signal/share_chg_5d 来自 04 的 pct 文件；fallback 读 features_today 时两列为空，份额行显示无份额数据，不阻断',
        'v0.4.15: pct() 只用于已乘100的分位列；oi_share 等 0~1 小数必须用 pct_ratio()，混用会印成 0%',
        'v0.4.15: 动量措辞走 _momentum_phrase，按 ret20 涨跌分语境；不得再一律写雨在加速',
        'v0.4.15: 量比(今日量比)与量比趋势(除近5日均值)是两个指标，文案必须区分名称',
        'v0.4.15: 已跌破PutWall时 _buffer_text 输出已破PutWall，不再谎报安全垫',
        'v0.4.15: B区崩溃价整组数字均属代理标的，归属前置并同时给出本标的现价',
        'v0.4.15: 远月=次月；A区新增口径行/末月行/全到期合计行，依赖 03 v0.3.6 的 last_*/all_* 列',
        'v0.4.16: 量比趋势分母改前5日(不含今日)，措辞由较近5日改为较前5日；依赖 04 v0.2.5',
        'v0.4.16: 份额新增横盘吸筹/横盘派发两类文案，与 04/05b/07 四处同口径',
        'v0.4.19: 两融信息并入结构标签行(_margin_suffix)，无数据时不显示；措辞用去杠杆不用强平——偿还额含主动还款无法分离被动强平',
        'v0.4.19: B区两融是本标的自身真实数据，必须标(本标的)与代理加权值分开，不得混进 _weighted 代理计算',
        'v0.4.19: contested 标签(牵制存疑)——期权结构偏牵制但杠杆资金在撤，由 mech_state_status=buffer_vetoed_by_deleverage 触发',
        'v0.4.19: _load_structure_map 是白名单，新增 margin_*/mech_deleverage_* 必须显式透传否则日报读不到',
        'v0.4.20: 一句话资金分歧——份额是滞后5日指标，今日主力净流出或两融去杠杆时必须点出分歧，不得无条件称趋势有资金背书；interpret_row 新增可选 st 参数取结构行两融',
    ],
}


def fmt(v, n=3):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        return f"{float(v):.{n}f}"
    except Exception:
        return str(v)


def pct(v):
    """已是百分数的值（0~100），直接加 %。

    用于 04 的 *_pct 分位列——_pct_of 已经 ×100，这里不能再乘。
    小数比例（0~1）请用 pct_ratio，勿混用。
    """
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        return f"{float(v):.0f}%"
    except Exception:
        return str(v)


def pct_ratio(v, n=1):
    """小数比例（0~1）转百分比，保留 n 位。

    v0.4.15 新增：oi_share/coverage 等是 0~1 小数，
    原先误用 pct() 导致 0.4755 被印成 "0%"（少乘 100）。
    """
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        return f"{float(v) * 100:.{n}f}%"
    except Exception:
        return str(v)


def _g(r, key, default=np.nan):
    v = r.get(key, default) if hasattr(r, "get") else default
    try:
        f = float(v)
        return f if not np.isnan(f) else default
    except Exception:
        return default


def _get_direction_tag(row):
    """取方向标签。v2 分支目前是死代码，保留接口不删。

    ⚠ 已核实（2026-11-14，逐版本 AST 扫描 v0.2.3~v0.2.23）：
    03_spot_features.py **从未产出** direction_tag_v2 / direction_score_v2 列，
    也没有 direction_score_v2 函数。CHANGELOG 的 v0.9.2 条目声称新增过，
    属"设计未落地"（与 far_gex_share_v2 同类）。

    因此即使把 config.display.use_direction_v2 置 true，
    row.get("direction_tag_v2") 恒为 None → 必然走下方 fallback 读旧列。
    当前配置为 false，连分支都不进。

    保留而非删除的理由：将来真做 v2 口径时这里是现成接口；
    删除会触发预检的"删除函数"错误，且需重建。
    """
    if USE_DIRECTION_V2:
        tag_v2 = row.get("direction_tag_v2") if hasattr(row, "get") else None
        if tag_v2 is not None and not (isinstance(tag_v2, float) and pd.isna(tag_v2)) and str(tag_v2) != "":
            score_v2 = row.get("direction_score_v2") if hasattr(row, "get") else None
            return str(tag_v2), score_v2
    tag = row.get("direction_tag", "") if hasattr(row, "get") else ""
    score = row.get("direction_score", "") if hasattr(row, "get") else ""
    return tag, score


def _map_sky(tag: str):
    t = str(tag or "")
    if t.startswith("偏强"):
        return ("晴" if t == "偏强" else "晴但不够扎实", t)
    if t.startswith("偏弱"):
        return ("阴" if t == "偏弱" else "阴但雨不大", t)
    if t.startswith("中性"):
        return ("多云", t)
    if t.startswith("数据不足"):
        return ("多云", t)
    return ("多云", t or "中性")


def _map_wind(vol: float):
    if pd.notna(vol) and vol > 1.2:
        return ("风明显增大", "明显放量")
    if pd.notna(vol) and vol > 1.0:
        return ("风略增", "小幅放量")
    if pd.notna(vol) and vol < 0.7:
        return ("风很小", "明显缩量")
    if pd.notna(vol) and vol < 1.0:
        return ("风偏小", "小幅缩量")
    return ("风力正常", "量能正常")


def _compose_term(weather_word: str, plain_word: str) -> str:
    if _TERM_STYLE == "plain":
        return plain_word
    if _TERM_STYLE == "both":
        return f"{weather_word}({plain_word})"
    return weather_word


def interpret_row(r, is_a_zone: bool = True, st=None) -> str:
    """把一行关键字段翻译成 2-5 句人话。

    每个状态词后括号是"这意味着什么/该关注什么"，不是定义。
    v0.4.14：A/B 通用份额背离判语。
    v0.4.20：st 为该标的结构行（含两融），用于识别"反弹有资金进、
    但今日资金在撤"的分歧；缺省时行为与旧版完全一致。
    """
    parts = []

    tag, _ = _get_direction_tag(r)
    t = str(tag or "")
    if t.startswith("偏强"):
        parts.append("短期偏强（方向偏多）")
    elif t.startswith("偏弱"):
        parts.append("短期偏弱（方向偏空）")
    elif t.startswith("中性"):
        parts.append("短期中性（方向不明）")
    elif t.startswith("数据不足"):
        parts.append("方向数据不够（先观察）")
    else:
        parts.append("方向不明（先观察）")

    if is_a_zone:
        ns = r.get("near_wall_state", "") if hasattr(r, "get") else ""
        ndp = _g(r, "near_dist_put")
        ndc = _g(r, "near_dist_call")
        if ns == "钉区间":
            d = min(abs(ndp) if pd.notna(ndp) else 99, abs(ndc) if pd.notna(ndc) else 99)
            if d < 1.0:
                side = "Put" if (pd.notna(ndp) and abs(ndp) <= abs(ndc)) else "Call"
                if side == "Put":
                    parts.append("近月贴着Put墙（下沿支撑位，守住=继续震荡，跌破=加速下跌）")
                else:
                    parts.append("近月贴着Call墙（上沿阻力位，突破=加速上涨，不破=回落）")
            else:
                parts.append(f"近月被夹在两墙之间，离最近墙{d:.1f}%（箱体中间，等突破）")
        elif ns == "破PutWall":
            parts.append("近月已跌破下方Put墙（下跌可能加速，不是抄底信号）")
        elif ns == "破CallWall":
            parts.append("近月已涨破上方Call墙（上涨可能加速，注意波动放大）")
        else:
            parts.append("近月墙数据缺失（先观察）")

        near_gex = _g(r, "near_gex")
        if pd.notna(near_gex):
            if near_gex > 0:
                parts.append("做市商正Gamma（箱体震荡概率高，趋势延续性差）")
            else:
                parts.append("做市商负Gamma（放大波动，趋势延续性强）")

        fq = r.get("far_data_quality", "") if hasattr(r, "get") else ""
        if fq == "low":
            # v0.4.15: low 有三种成因，不能一律说"持仓太少"。
            # 远月改为次月后持仓可达 40%，仍判 low 往往是对冲盘集中在近月。
            _fsh = _g(r, "far_oi_share")
            _fgsh = _g(r, "far_gex_share")
            # v0.4.18: 质量只由持仓决定（03 v0.4.0），故 low 必然是持仓薄
            parts.append("远月持仓太少（远虑别当真）")
        elif fq == "medium":
            parts.append("远月持仓中等（远虑可参考）")

        verdict = r.get("verdict", "") if hasattr(r, "get") else ""
        if verdict == "远虑大于近忧":
            parts.append("近远月背离：远虑大于近忧（远期风险更值得关注）")
        elif verdict == "近忧大于远虑":
            parts.append("近远月背离：近忧大于远虑（近期风险更值得关注）")
    else:
        proxy_n = r.get("proxy_n") if hasattr(r, "get") else None
        if proxy_n is not None and pd.notna(proxy_n) and proxy_n > 0:
            genv = str(r.get("proxy_gamma_env", "") if hasattr(r, "get") else "")
            if "正Gamma" in genv:
                parts.append("大盘做市商正Gamma（压波动，行业走自身逻辑）")
            elif "负Gamma" in genv:
                parts.append("大盘做市商负Gamma（放大波动，行业跟随大盘放大）")
            wstate = str(r.get("proxy_wall_state", "") if hasattr(r, "get") else "")
            if "钉区间" in wstate:
                parts.append("大盘被钉在区间内（无方向）")
            elif "偏上方破位" in wstate:
                parts.append("大盘偏上方破位（大盘偏强）")
            elif "偏下方破位" in wstate:
                parts.append("大盘偏下方破位（大盘偏弱）")
        elif r.get("proxy_gamma_env") == "不适用" if hasattr(r, "get") else False:
            parts.append("商品类（无权益代理，不适用）")

    # 份额背离（A/B 通用，v0.4.14）
    share_signal = r.get("share_signal", "") if hasattr(r, "get") else ""
    share_chg = _g(r, "share_chg_5d")
    if share_signal and share_signal not in ("无份额数据", "无显著信号") and pd.notna(share_chg):
        if share_signal == "逆势申购":
            parts.append(f"5日份额{share_chg:+.1%}，价格在跌但资金逆势申购（抄底旁证，非确认信号）")
            if t.startswith("偏弱"):
                parts.append("方向偏弱但份额逆势增，存在背离")
        elif share_signal == "获利赎回":
            parts.append(f"5日份额{share_chg:+.1%}，价格在涨但资金在赎回（获利了结，注意背离）")
            if t.startswith("偏强"):
                parts.append("方向偏强但份额在减，存在背离")
        elif share_signal == "顺势加仓":
            # v0.4.20: 不再无条件说"趋势有资金背书"——若今日资金在撤，
            # 背书已被削弱，下面 _capital_divergence_note 会补分歧提示。
            parts.append(f"5日份额{share_chg:+.1%}，反弹中份额在增（近5日有资金进）")
        elif share_signal == "顺势减仓":
            parts.append(f"5日份额{share_chg:+.1%}，与价格同向减（趋势确认偏空）")
        elif share_signal == "横盘吸筹":
            parts.append(f"5日份额{share_chg:+.1%}，价格走平但份额在增（横盘吸筹，方向待确认）")
        elif share_signal == "横盘派发":
            parts.append(f"5日份额{share_chg:+.1%}，价格走平但份额在减（横盘派发，注意撤离）")

    # v0.4.20: 资金分歧——份额是滞后5日指标，今日主力/两融可能已反向
    div = _capital_divergence_note(r, st)
    if div:
        parts.append(div)

    if r.get("cold_start") if hasattr(r, "get") else False:
        parts.append("样本不足60天（分位别当真）")

    return "；".join(parts) + "。"


def _capital_divergence_note(r, st=None) -> str:
    """识别"反弹有资金进、但今日资金在撤"的分歧（v0.4.20）。

    份额变化是**滞后5日**指标：它说的是过去5天有人申购，
    不代表今天。若今日主力净流出、或两融余额5日在去杠杆，
    说明反弹正被考验，不能把"顺势加仓"当成资金托底。

    只在份额确实在增（share_chg_5d>0）且出现反向信号时提示；
    无两融数据时仅凭主力净比判断，不编造。返回空串表示无分歧。
    """
    sc = _g(r, "share_chg_5d")
    if pd.isna(sc) or sc <= 0:
        return ""
    signals = []
    mn = _g(r, "mainnet")            # 今日主力净比（%），负=大资金出
    chg = _g(r, "chg")               # 今日涨跌（%）
    if pd.notna(mn) and mn < 0:
        signals.append(f"今日主力净流出{abs(mn):.2f}%")
    d5 = None
    if st is not None:
        v = st.get("margin_deleverage_5d")
        if v is not None and pd.notna(v):
            d5 = float(v)
    if d5 is not None and d5 < 0:
        signals.append(f"两融余额5日{d5:+.1%}（杠杆资金在撤）")
    if not signals:
        return ""
    head = "但资金面出现分歧：" + "、".join(signals)
    if pd.notna(chg) and chg < 0:
        head += f"，叠加今日下跌{abs(chg):.2f}%"
    head += "——份额是滞后5日指标，反弹正被考验，别当资金托底"
    return head


def cold_tag(row):
    if row.get("cold_start"):
        return "冷启动(样本%d天)（<60天，分位别当真）" % int(row.get("sample_days", 0))
    return "样本%d天" % int(row.get("sample_days", 0))


def _momentum_phrase(md, ret20, ret5):
    """把 momentum_decay 翻译成随涨跌语境正确的措辞。

    momentum_decay = ret5 - ret20/4，>0 只表示"5日动量强于20日均速"，
    本身不含涨跌方向。旧文案一律写"雨在加速"，在"20日跌+5日反弹"时
    语义正好说反（三只标的实测均属此类）。

    v0.4.15：按 20 日趋势方向分语境表述。
    """
    if pd.isna(md):
        return "动量数据不足"
    base = "短期动量强于20日均速" if md > 0 else "短期动量弱于20日均速"
    down = pd.notna(ret20) and ret20 < 0
    up = pd.notna(ret20) and ret20 > 0
    if down:
        tail = "跌势放缓" if md > 0 else "跌势加速"
    elif up:
        tail = "涨势加速" if md > 0 else "涨势放缓"
    else:
        tail = "由平转强" if md > 0 else "由平转弱"
    if pd.notna(ret5) and pd.notna(ret20) and ret20 < 0 and ret5 > 0:
        tail += "（5日已转正，属反弹）"
    return f"{base}，{tail}"


def weather_commentary(r):
    tag, _ = _get_direction_tag(r)
    vol = _g(r, "volratio")
    chg = _g(r, "chg")

    sky_w, sky_p = _map_sky(tag)
    wind_w, wind_p = _map_wind(vol)
    sky = _compose_term(sky_w, sky_p)
    wind = _compose_term(wind_w, wind_p)

    current = f"{sky}，量比{fmt(vol, 2)}，{wind}"
    if pd.notna(chg):
        current += f"，当日{fmt(chg, 2)}%"

    near = []
    ns = r.get("near_wall_state", "") if hasattr(r, "get") else ""
    ndp = _g(r, "near_dist_put")
    ndc = _g(r, "near_dist_call")
    if ns == "钉区间":
        d = min(abs(ndp) if pd.notna(ndp) else 99, abs(ndc) if pd.notna(ndc) else 99)
        if d < 1.0:
            side = "Put" if (pd.notna(ndp) and abs(ndp) <= abs(ndc)) else "Call"
            near.append(f"近月钉区间，{d:.1f}%贴{side}Wall，{side}侧承压")
        elif d <= 3.0:
            near.append(f"近月钉区间，距墙{d:.1f}%，余量尚可")
        else:
            near.append("近月钉区间，距墙>3%，稳定")
    elif ns in ("破PutWall", "破CallWall"):
        near.append(f"近月已{ns[1:]}，注意放大")
    else:
        near.append("近月Wall缺失")
    near_atm = _g(r, "near_atm_iv")
    near_skew = _g(r, "near_skew")
    near_pcr = _g(r, "near_pcr")
    if pd.notna(near_atm):
        near.append(f"近月ATM {near_atm*100:.1f}%")
    if pd.notna(near_skew):
        near.append(f"Skew {near_skew:.1f}")
    if pd.notna(near_pcr):
        near.append(f"PCR {near_pcr:.2f}")

    far = []
    fs = r.get("far_wall_state", "") if hasattr(r, "get") else ""
    fdp = _g(r, "far_dist_put")
    fdc = _g(r, "far_dist_call")
    if fs == "钉区间":
        d = min(abs(fdp) if pd.notna(fdp) else 99, abs(fdc) if pd.notna(fdc) else 99)
        far.append(f"远月钉区间，距墙{d:.1f}%")
    elif fs in ("破PutWall", "破CallWall"):
        far.append(f"远月已{fs[1:]}")
    far_atm = _g(r, "far_atm_iv")
    far_skew = _g(r, "far_skew")
    far_pcr = _g(r, "far_pcr")
    if pd.notna(far_atm):
        far.append(f"ATM {far_atm*100:.1f}%")
    if pd.notna(far_skew):
        far.append(f"Skew {far_skew:.1f}")
    if pd.notna(far_pcr):
        far.append(f"PCR {far_pcr:.2f}")

    diver = []
    pattern = r.get("divergence_pattern", "") if hasattr(r, "get") else ""
    verdict = r.get("verdict", "") if hasattr(r, "get") else ""
    fq = r.get("far_data_quality", "—") if hasattr(r, "get") else "—"
    tiv = _g(r, "term_slope_iv")
    tsk = _g(r, "term_slope_skew")
    tpc = _g(r, "term_slope_pcr")
    if pattern and pattern != "数据不足":
        diver.append(f"模式：{pattern}")
        if pd.notna(tiv):
            diver.append(f"IV期限差{tiv*100:+.1f}%")
        if pd.notna(tsk):
            diver.append(f"Skew期限差{tsk:+.1f}")
        if pd.notna(tpc):
            diver.append(f"PCR期限差{tpc:+.2f}")
        if verdict:
            diver.append(f"→ {verdict}")
    if fq == "low":
        diver.append("⚠ 远月数据质量低，远虑仅参考")

    mid = []
    if r.get("cold_start"):
        mid.append("冷启动，分位不可信")
    else:
        ivhv = _g(r, "iv_hv_ratio_pct")
        if pd.notna(ivhv):
            if ivhv > 80:
                mid.append(f"IV/HV分位{ivhv:.0f}%，保险费贵")
            elif ivhv < 20:
                mid.append(f"IV/HV分位{ivhv:.0f}%，保险费便宜")

    persist = []
    md = _g(r, "momentum_decay")
    vt = _g(r, "volratio_trend")
    if pd.notna(md):
        persist.append(_momentum_phrase(md, _g(r, "ret20"), _g(r, "ret5")))
    if pd.notna(vt):
        # v0.4.15: 改称"量比趋势"，与头部"量比"(今日量比)区分。
        # v0.4.16: 分母改为前5日(不含今日)，措辞同步为"较前5日"。
        # 二者是不同指标：量比=今日量/5日均量；量比趋势=今日量比/前5日量比均值。
        if vt > 1.2:
            persist.append(f"量比趋势{vt:.2f}倍，较前5日放量")
        elif vt < 0.8:
            persist.append(f"量比趋势{vt:.2f}倍，较前5日缩量")

    # 资金（份额）叙事，v0.4.14
    fund = []
    ss = r.get("share_signal", "") if hasattr(r, "get") else ""
    sc = _g(r, "share_chg_5d")
    if pd.notna(sc):
        if ss == "逆势申购":
            fund.append(f"5日份额{sc:+.1%}，跌里有人接")
        elif ss == "获利赎回":
            fund.append(f"5日份额{sc:+.1%}，涨里有人撤")
        elif ss == "顺势加仓":
            fund.append(f"5日份额{sc:+.1%}，与价同向增")
        elif ss == "顺势减仓":
            fund.append(f"5日份额{sc:+.1%}，与价同向减")
        elif ss == "横盘吸筹":
            fund.append(f"5日份额{sc:+.1%}，价平但份额在增（横盘吸筹）")
        elif ss == "横盘派发":
            fund.append(f"5日份额{sc:+.1%}，价平但份额在减（横盘派发）")
        elif ss == "无显著信号":
            fund.append(f"5日份额{sc:+.1%}，变化不显著")
        elif ss == "无份额数据":
            fund.append("无份额数据")
    else:
        fund.append("—")

    return {
        "current": current,
        "near": "；".join(near) if near else "无近月数据",
        "far": "；".join(far) if far else "无远月数据",
        "diver": "；".join(diver) if diver else "无背离信号",
        "mid": "；".join(mid) if mid else "—",
        "persist": "；".join(persist) if persist else "—",
        "fund": "；".join(fund) if fund else "—",
    }


def build_a_section(df, lines, structure_map=None):
    a = df[df["has_option"] == 1].copy()
    lines.append("## A区：有自身期权的标的\n")
    lines.append("> 近忧=近月结构，远虑=远月结构，伏笔=近远月背离。\n")
    if a.empty:
        lines.append("_无数据_\n")
        return
    data_date = str(a["date"].iloc[0]) if "date" in a.columns else ""
    crash_map = _load_crash_price_map(data_date) if data_date else {}
    for _, r in a.iterrows():
        dtag, dscore = _get_direction_tag(r)
        lines.append(f"### {r.get('name','')} ({r['code']})")
        lines.append(f"- 现价 {fmt(r.get('close'), 4)} | 当日 {fmt(r.get('chg'), 2)}% | 5日 {fmt(r.get('ret5'), 2)}% | 20日 {fmt(r.get('ret20'), 2)}%")
        lines.append(f"- 量比 {fmt(r.get('volratio'), 2)}（今天比平时热闹多少） | 主力净比 {fmt(r.get('mainnet'), 2)}%（大资金进还是出） | 方向 {dtag or '—'}(分{dscore if dscore != '' else '—'})（5个现货指标打分）")
        # 资金（份额）行，v0.4.14
        ss = r.get("share_signal", "") if hasattr(r, "get") else ""
        sc = _g(r, "share_chg_5d")
        if ss and ss not in ("无份额数据", "无显著信号") and pd.notna(sc):
            share_txt = f"5日份额{sc:+.1%}（{ss}）"
        elif ss == "无份额数据" or not ss:
            share_txt = "无份额数据"
        else:
            share_txt = f"5日份额{fmt(sc*100, 2)}%，变化不显著" if pd.notna(sc) else "无显著信号"
        lines.append(f"- 资金：{share_txt}")
        lines.append("")
        lines.append("  **近忧（近月）**")
        lines.append(f"- 近月ATM IV {fmt(r.get('near_atm_iv'), 4)}（平值预期波动） | Skew {fmt(r.get('near_skew'), 2)}（防跌险贵多少） | PCR {fmt(r.get('near_pcr'), 2)}（看跌÷看涨）")
        lines.append(f"- 距PutWall {fmt(r.get('near_dist_put'), 2)}% | 距CallWall {fmt(r.get('near_dist_call'), 2)}% | {r.get('near_wall_state','—')}（夹在两墙之间=钉区间）")
        lines.append(f"- 近月GEX {fmt(r.get('near_gex'), 0)}（对冲盘，正=压波动） | OI占比 {pct_ratio(r.get('near_oi_share'))}（持仓占比）")
        lines.append("")
        lines.append("  **远虑（远月）**")
        lines.append(f"- 远月ATM IV {fmt(r.get('far_atm_iv'), 4)}（平值预期波动） | Skew {fmt(r.get('far_skew'), 2)}（防跌险贵多少） | PCR {fmt(r.get('far_pcr'), 2)}（看跌÷看涨）")
        lines.append(f"- 距PutWall {fmt(r.get('far_dist_put'), 2)}% | 距CallWall {fmt(r.get('far_dist_call'), 2)}% | {r.get('far_wall_state','—')}（夹在两墙之间=钉区间）")
        # v0.4.18: 质量只由持仓决定（03 v0.4.0 起 GEX 不参与），
        # 故加"仅看持仓"限定，避免与下方 GEX 异常警示并排时读者困惑。
        lines.append(f"- 远月GEX {fmt(r.get('far_gex'), 0)}（对冲盘，正=压波动） | OI占比 {pct_ratio(r.get('far_oi_share'))}（持仓占比） | 质量 {r.get('far_data_quality','—')}（**仅看持仓厚薄**；GEX 异常另见下方警示，不影响此评级）")
        lines.append(f"- 口径：近月=首月，远月=次月（共{fmt(r.get('n_expiries'), 0)}个到期月）；两月合计覆盖持仓 {pct_ratio(r.get('near_far_oi_coverage'))}")
        if str(r.get("far_data_quality", "")) == "low":
            _fq_why = []
            _foi = _g(r, "far_oi")
            _fsh = _g(r, "far_oi_share")
            _fgsh = _g(r, "far_gex_share")
            if pd.notna(_foi) and _foi < 1000:
                _fq_why.append("远月持仓<1000张")
            if pd.notna(_fsh) and _fsh < 0.15:
                _fq_why.append(f"持仓占比{pct_ratio(_fsh)}<15%")
            if _fq_why:
                lines.append(f"- 质量判low的原因：{'；'.join(_fq_why)}")
            # v0.4.18: GEX占比自 03 v0.4.0 起不再参与质量判定，
            # 此处仅说明它为何被排除，避免读者以为漏判。
            if pd.notna(_fgsh) and abs(_fgsh) < 0.15:
                lines.append(
                    f"- 注：GEX占比{pct_ratio(_fgsh)}偏低（对冲盘集中在近月），"
                    "但该项已不参与质量判定——分母是净额、不是占比"
                )
        # v0.4.17: GEX占比口径警示。分母是各到期GEX的"净额"而非绝对值之和，
        # 近远月符号相反时会正负相消，比值可超100%甚至变号，
        # 此时它不是"占比"，不能据它判持仓厚薄。实测 510500 达 181.5%。
        _fgsh2 = _g(r, "far_gex_share")
        _ngex = _g(r, "near_gex")
        _fgex = _g(r, "far_gex")
        if pd.notna(_fgsh2) and abs(_fgsh2) > 1.0:
            lines.append(
                f"- ⚠ GEX占比{pct_ratio(_fgsh2)}已超100%：各到期GEX符号相反、"
                "净额相消使分母偏小，此值不是持仓占比，别据它判厚薄"
                "（仅提示口径异常，**不影响上方质量评级**）"
            )
        elif pd.notna(_ngex) and pd.notna(_fgex) and _ngex * _fgex < 0:
            lines.append(
                "- ⚠ 近远月GEX符号相反（一压波动一放大），GEX占比失去占比含义，仅看绝对值"
                "（仅提示口径异常，**不影响上方质量评级**）"
            )
        lines.append(f"- 末月（{r.get('last_expiry_date','—')}）：OI占比 {pct_ratio(r.get('last_oi_share'))} | PCR {fmt(r.get('last_pcr'), 2)} | GEX {fmt(r.get('last_gex'), 0)}（持仓薄，仅备查）")
        lines.append(f"- 全到期合计：OI {fmt(r.get('all_oi'), 0)} | PCR {fmt(r.get('all_pcr'), 2)} | GEX {fmt(r.get('all_gex'), 0)}（不丢任何持仓）")
        lines.append("")
        lines.append("  **伏笔（背离）**")
        lines.append(f"- 期限差IV {fmt(r.get('term_slope_iv'), 4)}（近月-远月） | Skew {fmt(r.get('term_slope_skew'), 2)} | PCR {fmt(r.get('term_slope_pcr'), 2)} | GEX {fmt(r.get('term_slope_gex'), 0)}")
        lines.append(f"- 模式：**{r.get('divergence_pattern','—')}**")
        lines.append(f"- 判定：**{r.get('verdict','—')}**")
        lines.append("")
        lines.append("  **分位（未验证）**")
        lines.append(f"- IV/HV {pct(r.get('iv_hv_ratio_pct'))}（保险费贵不贵，历史排第几） | PCR {pct(r.get('pcr_oi_pct'))} | GEX {pct(r.get('gex_std_pct'))}")
        lines.append(f"- 状态：{cold_tag(r)}")
        lines.append("")
        wc = weather_commentary(r)
        lines.append("  **天气解读**")
        lines.append(f"- 当前天气：{wc['current']}")
        lines.append(f"- 近忧：{wc['near']}")
        lines.append(f"- 远虑：{wc['far']}")
        lines.append(f"- 伏笔：{wc['diver']}")
        lines.append(f"- 中期：{wc['mid']}")
        lines.append(f"- 持续性：{wc['persist']}")
        lines.append(f"- 资金：{wc['fund']}")
        lines.append("")
        _st_a = (structure_map or {}).get(str(r.get("code", "")))
        lines.append(f"> **一句话**：{interpret_row(r, True, _st_a)}")
        _append_structure_line_gloss(r, structure_map, lines)
        _append_crash_line(r, crash_map, lines)
        lines.append("")


def build_b_section(df, lines, structure_map=None):
    b = df[df["has_option"] != 1].copy()
    lines.append("## B区：无自身期权的行业/主题ETF\n")
    lines.append("> 代理传导力为硬编码权重，**主观代理，未验证**，只作宽基环境旁证。\n")
    if b.empty:
        lines.append("_无数据_\n")
        return
    data_date = str(b["date"].iloc[0]) if "date" in b.columns else ""
    crash_map = _load_crash_price_map(data_date) if data_date else {}
    for _, r in b.iterrows():
        dtag, dscore = _get_direction_tag(r)
        lines.append(f"### {r.get('name','')} ({r['code']})")
        lines.append(f"- 现价 {fmt(r.get('close'), 4)} | 当日 {fmt(r.get('chg'), 2)}% | 5日 {fmt(r.get('ret5'), 2)}% | 20日 {fmt(r.get('ret20'), 2)}%")
        lines.append(f"- 量比 {fmt(r.get('volratio'), 2)}（今天比平时热闹多少） | 主力净比 {fmt(r.get('mainnet'), 2)}%（大资金进还是出） | 距5日线 {fmt(r.get('ma5dist'), 2)}%")
        lines.append(f"- 现货动量：{dtag or '—'}(分{dscore if dscore != '' else '—'})（5个现货指标打分）")
        ss = r.get("share_signal", "") if hasattr(r, "get") else ""
        sc = _g(r, "share_chg_5d")
        if ss and ss not in ("无份额数据", "无显著信号") and pd.notna(sc):
            share_txt = f"5日份额{sc:+.1%}（{ss}）"
        elif ss == "无份额数据" or not ss:
            share_txt = "无份额数据"
        else:
            share_txt = f"5日份额{fmt(sc*100, 2)}%，变化不显著" if pd.notna(sc) else "无显著信号"
        lines.append(f"- 资金：{share_txt}")
        wc = weather_commentary(r)
        lines.append(f"- 当前天气：{wc['current']}")
        lines.append(f"- 持续性：{wc['persist']}")
        lines.append(f"- 资金解读：{wc['fund']}")
        proxy_n = r.get("proxy_n")
        if pd.notna(proxy_n) and proxy_n > 0:
            lines.append(f"- **代理传导（未验证）**（用大盘期权旁证行业）")
            lines.append(f"  - 权重：{r.get('proxy_weights','—')}")
            lines.append(f"  - Gamma环境：{r.get('proxy_gamma_env','—')}（分{fmt(r.get('proxy_gamma_score'),2)}）（正=压波动，负=放大）")
            lines.append(f"  - Wall状态：{r.get('proxy_wall_state','—')}（分{fmt(r.get('proxy_wall_score'),2)}）（整体钉/偏上/偏下）")
            lines.append(f"  - 加权Skew：{fmt(r.get('proxy_skew'),2)} | 加权PCR：{fmt(r.get('proxy_pcr'),2)}")
            lines.append(f"  - 传导强度：{r.get('proxy_strength','—')} | 方向：{r.get('proxy_direction','—')}")
            lines.append(f"  - 置信度：{r.get('proxy_confidence','—')}")
        elif r.get("proxy_gamma_env") == "不适用":
            lines.append(f"- 代理传导：不适用（商品类无权益代理）")
        else:
            lines.append(f"- 代理传导：无可用代理")
        lines.append("")
        _st_b = (structure_map or {}).get(str(r.get("code", "")))
        lines.append(f"> **一句话**：{interpret_row(r, False, _st_b)}")
        _append_b_structure_line_gloss(r, structure_map, lines)
        _append_b_crash_line(r, crash_map, lines)
        lines.append("")

def build_structure_section(data_date: str, lines: list):
    """追加 05b 结构标签汇总。只输出一行汇总，逐标的详情在 A/B 区各标的底部。"""
    def _fmt_pct(v):
        try:
            return f"{float(v):+.2%}" if pd.notna(v) else "—"
        except Exception:
            return "—"

    def _fmt_num(v, n=3):
        try:
            return f"{float(v):+.{n}f}" if pd.notna(v) else "—"
        except Exception:
            return "—"

    structure_file = PROJECT_ROOT / "data" / "validation" / f"structure_{data_date}.parquet"
    if not structure_file.exists():
        lines.append("---\n")
        lines.append("## 结构标签汇总（05b，未验证）\n")
        lines.append("_05b 尚未跑当天数据，本节跳过。先跑 python 05b_structure_validation.py --date " + data_date + "。_\n")
        return
    try:
        df = pd.read_parquet(structure_file)
    except Exception as e:
        lines.append("---\n")
        lines.append("## 结构标签汇总（05b，未验证）\n")
        lines.append(f"_读取失败: {e}_\n")
        return
    if df.empty:
        return

    counts = df["structure_label"].value_counts().to_dict()
    # v0.4.17: 补入 F/G/H，原列表漏了 F_share_divergence 导致份额事件不显示计数
    order = ["A_forward", "B_event", "F_share_divergence", "D_hedge", "E_normal",
             "H_out_of_scope", "G_no_option", "C_noise"]
    parts = [f"{k} {counts[k]} 个" for k in order if k in counts]
    lines.append("---\n")
    lines.append("## 结构标签汇总（05b，未验证）\n")
    lines.append("> " + " | ".join(parts) + "\n")
    lines.append("> A区标的详情见各标的底部的「结构标签（05b）」行。")
    lines.append("> B区行业ETF按成分股映射到宽基ETF期权，详情见各标的底部的「结构标签（05b，代理）」行。")
    lines.append("> **标签语义**：C_noise=真无信号或流动性差；G_no_option=无自身期权(数据缺失，非无信号)；"
                 "H_out_of_scope=有显著份额信号但不在事件验证范围(主动排除，非无信号)。三者不可混读。")
    lines.append("> **⚠ 样本口径**：本表 F_share_divergence 只收四类背离信号(逆势申购/获利赎回/横盘吸筹/横盘派发)；"
                 "07 评分卡的 share_divergence 收全部六类(另含顺势加仓/减仓)。"
                 "两份报告样本量不同是口径差异，不是数据缺失，命中率不可直接对比。\n")


def _fmt_signed(v, pct=False):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        f = float(v)
    except Exception:
        return "—"
    return f"{f:+.2%}" if pct else f"{f:+.3f}"

def _load_structure_map(data_date: str) -> dict:
    p = PROJECT_ROOT / "data" / "validation" / f"structure_{data_date}.parquet"
    if not p.exists():
        return {}
    try:
        df = pd.read_parquet(p)
    except Exception:
        return {}
    if df.empty:
        return {}
    out = {}
    for _, r in df.iterrows():
        out[str(r.get("code", ""))] = {
            "label": r.get("structure_label", ""),
            "liquid_ratio": r.get("liquid_ratio"),
            "mechanical_flag": bool(r.get("mechanical_flag", False)),
            "near_atm_iv_chg_1d": r.get("near_atm_iv_chg_1d"),
            "far_atm_iv_chg_1d": r.get("far_atm_iv_chg_1d"),
            "term_slope_iv_chg_1d": r.get("term_slope_iv_chg_1d"),
            "near_skew_chg_1d": r.get("near_skew_chg_1d"),
            "far_oi_chg_1d": r.get("far_oi_chg_1d"),
        }
        # v0.4.19: 本映射是白名单式的，新列必须显式透传，否则日报读不到。
        # 机制状态层（05b v0.1.7）的 mech_* 列在此透传，不改既有字段。
        for _k in ("mech_regime_label", "mech_amplifier_score",
                   "mech_buffer_score", "mech_state_status",
                   "mech_buffer_coverage",
                   # v0.4.21: 两融接入（05b v0.1.8）
                   "mech_deleverage_pressure", "mech_margin_level_ratio",
                   "margin_deleverage_5d", "margin_repay_buy_ratio",
                   "margin_data_status"):
            if _k in df.columns:
                out[str(r.get("code", ""))][_k] = r.get(_k)
    return out

def _append_structure_line(r, structure_map, lines):
    if not structure_map:
        return
    st = structure_map.get(str(r.get("code", "")))
    if not st:
        return
    lr = st.get("liquid_ratio")
    lr_s = f"{float(lr):.0%}" if pd.notna(lr) else "—"
    mech = "是" if st.get("mechanical_flag") else "否"
    lines.append(
        "- **结构标签（05b）**："
        + str(st.get("label", "—"))
        + " | 流动性 " + lr_s
        + " | 机械对冲 " + mech
        + " | 近月IV " + _fmt_signed(st.get("near_atm_iv_chg_1d"), pct=True)
        + " | 远月IV " + _fmt_signed(st.get("far_atm_iv_chg_1d"), pct=True)
        + " | 期限 " + _fmt_signed(st.get("term_slope_iv_chg_1d"), pct=True)
        + " | 近月Skew " + _fmt_signed(st.get("near_skew_chg_1d"))
        + " | 远月OI " + _fmt_signed(st.get("far_oi_chg_1d"))
        + _mech_suffix(st)
    )


# v0.4.19: 机制状态并入既有结构标签行，不新增行、不改锚点。
_MECH_LABEL_CN = {
    "buffer": "牵制",
    "amplify": "放大",
    "resonance": "疑似共振",
    "neutral": "中性",
    "unknown": "数据不足",
    # v0.4.21: 期权结构偏牵制但杠杆资金在撤离，两股力量相反
    "contested": "牵制存疑",
}


def _mech_suffix(st: dict) -> str:
    """机制状态后缀。缺失或未启用时不显示，避免误导。"""
    lab = st.get("mech_regime_label")
    if lab is None or (isinstance(lab, float) and pd.isna(lab)) or str(lab) == "":
        return ""
    status = str(st.get("mech_state_status", "") or "")
    if status in ("disabled", "module_unavailable") or status.startswith("error"):
        return ""
    cn = _MECH_LABEL_CN.get(str(lab), str(lab))
    amp = st.get("mech_amplifier_score")
    buf = st.get("mech_buffer_score")
    a_s = f"{float(amp):.2f}" if pd.notna(amp) else "—"
    b_s = f"{float(buf):.2f}" if pd.notna(buf) else "—"
    out = f" | 机制 {cn}（放大{a_s}/牵制{b_s}）"
    # resonance 在 homogeneity 缺失时只是暂定，必须标注
    if status == "homogeneity_unavailable_provisional":
        out += "⚠暂定(同质化数据未足)"
    # v0.4.20: 覆盖率<1 说明有分量缺失、评分被剩余分量放大，须标注
    cov = st.get("mech_buffer_coverage")
    if cov is not None and pd.notna(cov) and float(cov) < 1.0:
        out += f"⚠口径不全(牵制项仅覆盖{float(cov):.0%})"
    if status == "buffer_vetoed_by_deleverage":
        out += "⚠资金面否决(期权结构压波动但杠杆资金在撤)"
    out += _margin_suffix(st)
    return out


def _margin_suffix(st: dict) -> str:
    """两融后缀（v0.4.19）。无数据时不显示，不编造。

    只显示余额5日变化与偿还/买入比；深市无偿还额，该项自动省略。
    措辞用"去杠杆"不用"强平"——偿还额含主动还款，无法分离被动强平。
    """
    d5 = st.get("margin_deleverage_5d")
    if d5 is None or (isinstance(d5, float) and pd.isna(d5)):
        return ""
    try:
        d5 = float(d5)
    except Exception:
        return ""
    out = f" | 两融 余额5日{d5:+.1%}"
    if d5 <= -0.10:
        out += "(快速去杠杆)"
    elif d5 < 0:
        out += "(去杠杆)"
    else:
        out += "(加杠杆)"
    rb = st.get("margin_repay_buy_ratio")
    if rb is not None and pd.notna(rb):
        out += f" 偿还/买入{float(rb):.2f}"
        # 阈值取 1.005：显示保留2位，1.0012 会印成 1.00，
        # 若按 >1.0 判就标"净偿还"，与显示值自相矛盾。
        if float(rb) >= 1.005:
            out += "(净偿还)"
    lv = st.get("mech_margin_level_ratio")
    if lv is not None and pd.notna(lv):
        out += f" 余额/估算市值{float(lv):.1%}"
    return out


def _get_proxy_weights() -> dict:
    return {
        "159865": {"510300": 0.60, "510500": 0.20, "159915": 0.20},
        "159611": {"510300": 0.60, "510050": 0.30, "510500": 0.10},
        "159736": {"510300": 0.70, "510050": 0.20, "510500": 0.10},
        "512800": {"510050": 0.70, "510300": 0.30},
        "560280": {"510300": 0.60, "510500": 0.30, "510050": 0.10},
        "159859": {"159915": 0.50, "510300": 0.30, "588000": 0.20},
        "159516": {"588000": 0.70, "510300": 0.20, "159915": 0.10},
        "515210": {"510050": 0.50, "510300": 0.40, "510500": 0.10},
        "560860": {"510300": 0.50, "510500": 0.30, "510050": 0.20},
        "159870": {"510300": 0.60, "510500": 0.30, "510050": 0.10},
        "512200": {"510050": 0.50, "510300": 0.40, "510500": 0.10},
        "512000": {"510300": 0.60, "510050": 0.20, "159915": 0.20},
        "561360": {"510050": 0.70, "510300": 0.30},
        "515220": {"510050": 0.60, "510300": 0.40},
        "515880": {"159915": 0.60, "510300": 0.30, "588000": 0.10},
    }

def _append_b_structure_line(r, structure_map, lines):
    if not structure_map:
        return
    code = str(r.get("code", ""))
    if code in {"518880"}:
        lines.append("- **结构标签（05b，代理）**：不适用（商品类无权益代理）")
        return
    weights = _get_proxy_weights().get(code) or {"510300": 1.0}
    items = []
    for proxy_code, w in weights.items():
        st = structure_map.get(proxy_code)
        if st:
            items.append((w, proxy_code, st))
    if not items:
        lines.append("- **结构标签（05b，代理）**：无可用代理（宽基期权数据缺失）")
        return

    def _weighted(key):
        s = 0.0
        n = 0.0
        for w, _, st in items:
            try:
                v = float(st.get(key))
            except Exception:
                continue
            if pd.notna(v):
                s += w * v
                n += w
        return s / n if n > 0 else None

    items_sorted = sorted(items, key=lambda x: x[0], reverse=True)
    main_label = items_sorted[0][2].get("label", "—")
    main_proxy = items_sorted[0][1]
    total_w = sum(w for w, _, _ in items) or 1.0
    detail = " ".join(f"{pc}x{(w/total_w):.2f}[{st.get('label','—')}]" for w, pc, st in items)
    lines.append(
        "- **结构标签（05b，代理）**：主代理 "
        + str(main_label) + "(" + str(main_proxy) + ")"
        + " | 加权近月IV " + _fmt_signed(_weighted("near_atm_iv_chg_1d"), pct=True)
        + " | 加权远月IV " + _fmt_signed(_weighted("far_atm_iv_chg_1d"), pct=True)
        + " | 加权期限 " + _fmt_signed(_weighted("term_slope_iv_chg_1d"), pct=True)
        + " | 加权近月Skew " + _fmt_signed(_weighted("near_skew_chg_1d"))
        + " | 加权远月OI " + _fmt_signed(_weighted("far_oi_chg_1d"))
        + " | 代理明细 " + detail
        + _mech_proxy_suffix(items_sorted, _weighted,
                             own_st=structure_map.get(code))
    )


def _mech_proxy_suffix(items_sorted, weighted_fn, own_st=None) -> str:
    """B区机制状态：按代理权重加权，标注为代理值。

    行业ETF无自身期权，机制状态只能由宽基代理推得，
    故必须标"代理"，不能让读者以为是该标的自身的机制。

    v0.4.21: own_st 是本标的自身的结构行。两融数据是**自身真实数据**
    （行业ETF自己也在两融名单里），不是代理推得的，
    故单独显示并标"本标的"，绝不混进代理加权值里。
    """
    main_st = items_sorted[0][2] if items_sorted else {}
    lab = main_st.get("mech_regime_label")
    if lab is None or (isinstance(lab, float) and pd.isna(lab)) or str(lab) == "":
        return ""
    status = str(main_st.get("mech_state_status", "") or "")
    if status in ("disabled", "module_unavailable") or status.startswith("error"):
        return ""
    cn = _MECH_LABEL_CN.get(str(lab), str(lab))
    amp = weighted_fn("mech_amplifier_score")
    buf = weighted_fn("mech_buffer_score")
    a_s = f"{amp:.2f}" if amp is not None else "—"
    b_s = f"{buf:.2f}" if buf is not None else "—"
    out = f" | 机制(代理) {cn}（放大{a_s}/牵制{b_s}）"
    if status == "homogeneity_unavailable_provisional":
        out += "⚠暂定"
    # v0.4.20: 代理覆盖率同样按权重加权，<1 须标注
    cov = weighted_fn("mech_buffer_coverage")
    if cov is not None and cov < 1.0:
        out += f"⚠口径不全(牵制项仅覆盖{cov:.0%})"
    if status == "buffer_vetoed_by_deleverage":
        out += "⚠资金面否决"
    # 本标的自身两融（真实数据，非代理）
    if own_st:
        ms = _margin_suffix(own_st)
        if ms:
            out += ms.replace(" | 两融 ", " | 两融(本标的) ")
        # 自身去杠杆严重时给提示，但**不否决代理标签**：
        # 代理机制值来自宽基期权结构，本标的两融是另一口径，
        # 用自身资金面去改代理标签会混淆归属。故只提示，不改判。
        dp = own_st.get("mech_deleverage_pressure")
        if dp is not None and pd.notna(dp) and float(dp) >= 0.60:
            out += "⚠本标的杠杆资金在撤(代理机制值未含此项)"
    return out

def _gloss_label(label):
    gloss = {
        "A_forward": "远期布局（远月在动、近月平静，像有人提前在远期下注）",
        "B_event": "事件冲击（近远月一起大幅波动，被同一个事件同时冲击）",
        "C_noise": "噪音（合约流动性差或确实无信号，指标不可信，别当真）",
        "D_hedge": "机械对冲（持仓集中在整数关口，更像做市商/结构化产品的机械对冲，不是方向性观点）",
        "E_normal": "正常（没有明显异常结构）",
        "F_share_divergence": "份额背离（价格与份额不同向且幅度够，已纳入事件验证）",
        "G_no_option": "无自身期权（行业ETF天然没有期权数据，不是没信号，只是这条路走不通）",
        "H_out_of_scope": "信号在验证范围外（有显著份额变化，但按当前口径不纳入事件验证，不等于没信号）",
    }
    return gloss.get(str(label), f"{label}（未知标签）")

def _gloss_liquid(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "未知（未读到合约级数据）"
    try:
        f = float(v)
    except Exception:
        return "未知（未读到合约级数据）"
    if f >= 0.7:
        return f"{f:.0%} 高（大部分合约有成交持仓，指标可信）"
    if f >= 0.4:
        return f"{f:.0%} 中（部分合约流动性一般，指标参考）"
    return f"{f:.0%} 低（很多合约没成交，指标可能被报价噪音污染）"

def _gloss_mech(v):
    if v:
        return "是（整数关口附近持仓集中，可能是做市商/结构化产品对冲，不是方向性布局）"
    return "否（没有明显集中在对冲区）"

def _gloss_iv_chg(v, side="近月"):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        f = float(v)
    except Exception:
        return "—"
    if abs(f) < 0.003:
        return f"{f:+.2%}（{side}平值期权价格几乎没变）"
    if f > 0:
        return f"{f:+.2%}（{side}平值期权变贵，市场对{side}波动的预期在上升）"
    return f"{f:+.2%}（{side}平值期权变便宜，市场对{side}波动的预期在下降）"

def _gloss_term_chg(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        f = float(v)
    except Exception:
        return "—"
    if abs(f) < 0.003:
        return f"{f:+.2%}（期限结构没变，近远月一样紧）"
    if f > 0:
        return f"{f:+.2%}（近月相对远月变紧，近忧升温）"
    return f"{f:+.2%}（远月相对近月变紧，远虑升温）"

def _gloss_skew_chg(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        f = float(v)
    except Exception:
        return "—"
    if abs(f) < 0.005:
        return f"{f:+.3f}（偏斜几乎没变）"
    if f > 0:
        return f"{f:+.3f}（防跌险相对变贵，下行保护需求增加，更怕跌）"
    return f"{f:+.3f}（防跌险相对变便宜，上行押注增加或下行保护需求减弱）"

def _gloss_oi_chg(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        f = float(v)
    except Exception:
        return "—"
    if abs(f) < 50:
        return f"{f:+.0f}（远月持仓几乎没变）"
    if f > 0:
        return f"{f:+.0f}（远月持仓增加，有人在远期建仓）"
    return f"{f:+.0f}（远月持仓减少，远期头寸在平）"

def _append_structure_line_gloss(r, structure_map, lines):
    if not structure_map:
        return
    st = structure_map.get(str(r.get("code", "")))
    if not st:
        return
    label = st.get("label", "")
    parts = [
        _gloss_label(label),
        "流动性 " + _gloss_liquid(st.get("liquid_ratio")),
    ]
    if label != "D_hedge":
        parts.append("机械对冲 " + _gloss_mech(st.get("mechanical_flag")))
    parts.extend([
        "近月IV " + _gloss_iv_chg(st.get("near_atm_iv_chg_1d"), "近月"),
        "远月IV " + _gloss_iv_chg(st.get("far_atm_iv_chg_1d"), "远月"),
        "期限 " + _gloss_term_chg(st.get("term_slope_iv_chg_1d")),
        "近月Skew " + _gloss_skew_chg(st.get("near_skew_chg_1d")),
        "远月OI " + _gloss_oi_chg(st.get("far_oi_chg_1d")),
    ])
    _ms = _mech_suffix(st).lstrip(" |")
    if _ms:
        parts.append(_ms)
    lines.append("- **结构标签（05b）**：" + " | ".join(parts))

def _append_b_structure_line_gloss(r, structure_map, lines):
    if not structure_map:
        return
    code = str(r.get("code", ""))
    if code in {"518880"}:
        lines.append("- **结构标签（05b，代理）**：不适用（商品类无权益代理）")
        return
    weights = _get_proxy_weights().get(code) or {"510300": 1.0}
    items = []
    for proxy_code, w in weights.items():
        st = structure_map.get(proxy_code)
        if st:
            items.append((w, proxy_code, st))
    if not items:
        lines.append("- **结构标签（05b，代理）**：无可用代理（宽基期权数据缺失）")
        return

    def _weighted(key):
        s = 0.0
        n = 0.0
        for w, _, st in items:
            try:
                v = float(st.get(key))
            except Exception:
                continue
            if pd.notna(v):
                s += w * v
                n += w
        return s / n if n > 0 else None

    items_sorted = sorted(items, key=lambda x: x[0], reverse=True)
    main_label = items_sorted[0][2].get("label", "")
    main_proxy = items_sorted[0][1]
    total_w = sum(w for w, _, _ in items) or 1.0
    detail = " ".join(f"{pc}({(w/total_w):.0%})" for w, pc, _ in items)
    lines.append(
        "- **结构标签（05b，代理）**：主代理 " + _gloss_label(main_label) + "（" + str(main_proxy) + "）"
        + " | 加权近月IV " + _gloss_iv_chg(_weighted("near_atm_iv_chg_1d"), "近月")
        + " | 加权远月IV " + _gloss_iv_chg(_weighted("far_atm_iv_chg_1d"), "远月")
        + " | 加权期限 " + _gloss_term_chg(_weighted("term_slope_iv_chg_1d"))
        + " | 加权近月Skew " + _gloss_skew_chg(_weighted("near_skew_chg_1d"))
        + " | 加权远月OI " + _gloss_oi_chg(_weighted("far_oi_chg_1d"))
        + " | 代理权重 " + detail
        + _mech_proxy_suffix(items_sorted, _weighted,
                             own_st=structure_map.get(code))
    )

def _load_crash_price_map(data_date: str) -> dict:
    cands = [
        PROJECT_ROOT / "data" / "indicators" / f"indicators_{data_date}.parquet",
        PROJECT_ROOT / "data" / "indicators" / f"indicators_{data_date[:4]}-{data_date[4:6]}-{data_date[6:]}.parquet",
    ]
    ind_path = next((p for p in cands if p.exists()), None)
    if ind_path is None:
        return {}
    try:
        ind = pd.read_parquet(ind_path)
    except Exception:
        return {}
    if ind.empty:
        return {}
    out = {}
    for code, g in ind.groupby("underlying_code"):
        spot_series = g["spot_price"].dropna()
        if spot_series.empty:
            continue
        spot = float(spot_series.iloc[0])
        if spot <= 0:
            continue
        put = g[(g["option_type_norm"] == "PUT") & g["strike_price"].notna() & g["oi"].notna()]
        if put.empty:
            continue
        strike_oi = put.groupby("strike_price")["oi"].sum().sort_values(ascending=False)
        if strike_oi.empty or strike_oi.sum() <= 0:
            continue
        putwall = float(strike_oi.index[0])
        wall_oi = float(strike_oi.iloc[0])
        below = strike_oi[strike_oi.index < putwall].sort_index(ascending=False)
        second = None
        for k, v in below.items():
            if v >= wall_oi * 0.3:
                second = float(k)
                break
        crash = min(putwall, second) if second is not None else putwall
        crash = crash * 0.99
        buffer_pct = (spot - crash) / spot * 100 if spot > 0 else None
        out[str(code)] = {
            "spot": spot,
            "crash": crash,
            "buffer": buffer_pct,
            "putwall": putwall,
            "second": second,
        }
    return out

def _buffer_text(info):
    """安全垫文案。已跌破 PutWall 时不再谎报"安全垫"。

    v0.4.15：崩溃价 = min(PutWall, 次级) × 0.99，不判断现价是否已在墙下方。
    159915 现价 2.442 已破 PutWall 2.50，却仍显示"+0.7% 安全垫"，
    方向自相矛盾。现改为显式标注"已破PutWall"，并把距离说明为到下一档。
    """
    buf = info.get("buffer")
    spot = info.get("spot")
    putwall = info.get("putwall")
    broke = (spot is not None and putwall is not None and spot < putwall)
    if buf is None:
        return "安全垫 —（未知）"
    if broke:
        return f"已破PutWall｜距下一档 {buf:.1f}%（不是安全垫，墙已失守）"
    if buf > 5:
        status = "安全"
    elif buf > 2:
        status = "关注"
    else:
        status = "危险"
    return f"安全垫 {buf:.1f}%（{status}）"


def _append_crash_line(r, crash_map, lines):
    if not crash_map:
        return
    info = crash_map.get(str(r.get("code", "")))
    if not info or info.get("crash") is None:
        return
    buf = info.get("buffer")
    second_s = f"{info['second']:.4f}" if info.get("second") else "无"
    lines.append(
        "- **崩溃价 " + f"{info['crash']:.4f}" + "**"
        + "｜" + _buffer_text(info)
        + "｜当前价 " + f"{info['spot']:.4f}"
        + "｜PutWall " + f"{info['putwall']:.4f}"
        + "｜次级 " + second_s
    )

def _append_b_crash_line(r, crash_map, lines):
    if not crash_map:
        return
    code = str(r.get("code", ""))
    if code in {"518880"}:
        lines.append("- **崩溃价（代理）**：不适用（商品类无权益代理）")
        return
    weights = _get_proxy_weights().get(code) or {"510300": 1.0}
    main = None
    for pc, w in sorted(weights.items(), key=lambda x: x[1], reverse=True):
        if pc in crash_map and crash_map[pc].get("crash") is not None:
            main = (pc, crash_map[pc])
            break
    if not main:
        return
    pc, info = main
    # v0.4.15: 归属前置到整组数字，并显式写出本标的自身现价，
    # 避免"当前价 1.3540"被误读成 159516 自己的价（实为 588000）。
    own_close = r.get("close")
    own_s = f"{float(own_close):.4f}" if pd.notna(own_close) else "—"
    lines.append(
        "- **崩溃价（代理 " + str(pc) + "，以下均为该代理标的的数，非本标的）"
        + f"：崩溃价 {info['crash']:.4f}"
        + "**｜" + _buffer_text(info)
        + "｜代理现价 " + f"{info['spot']:.4f}"
        + "｜本标的现价 " + own_s
    )

def _read_latest_report_date() -> Optional[str]:
    if not LATEST_REPORT.exists():
        return None
    try:
        with open(LATEST_REPORT, "r", encoding="utf-8") as f:
            first_line = f.readline()
        m = re.search(r'(\d{8})', first_line)
        return m.group(1) if m else None
    except Exception:
        return None


def _write_latest_with_guard(content: str, data_date: str) -> bool:
    existing = _read_latest_report_date()
    if existing and existing > data_date:
        print(f"[跳过] 最新日报已是 {existing}，不倒退写 {data_date}")
        return False
    try:
        with open(LATEST_REPORT, "w", encoding="utf-8") as f:
            f.write(content)
        return True
    except Exception as e:
        print(f"[警告] 最新日报.md 写入失败: {e}")
        return False


def run(features_dir: str, data_date: str, output_dir: Optional[str] = None) -> int:
    feat_path = Path(features_dir)
    pct_file = feat_path / f"features_pct_{data_date}.parquet"
    today_file = feat_path / f"features_today_{data_date}.parquet"

    if not pct_file.exists():
        if today_file.exists():
            df = pd.read_parquet(today_file)
            today = df.copy()
            today["cold_start"] = True
            today["sample_days"] = 1
            n_total = len(today)
            n_cold = n_total
            sample_max = 1
        else:
            print(f"[错误] 未找到 {pct_file.name} 或 {today_file.name}")
            print(f"  → 先跑 03/04 --date {data_date}，不要用其他日期顶替")
            return 1
    else:
        df = pd.read_parquet(pct_file)
        today = df[df["date"] == data_date].copy()
        if today.empty:
            dates_in_file = sorted(df["date"].astype(str).unique().tolist())
            print(f"[错误] features_pct_{data_date}.parquet 里没有 date={data_date} 的行")
            print(f"  → 文件内包含的日期: {dates_in_file[:10]}")
            print(f"  → 检查 03/04 是否用错日期，或重跑 04 --date {data_date}")
            return 1
        n_total = len(today)
        n_cold = int(today["cold_start"].sum()) if "cold_start" in today.columns else 0
        sample_max = int(today["sample_days"].max()) if "sample_days" in today.columns else 0

    lines = [f"# 期权观测日报 {data_date}\n"]
    lines.append(f"- 数据日期：{data_date}（交易日，报告反映的是这一天收盘后的状态）")
    lines.append(f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}（跑脚本的时间，可能晚于数据日期）")
    lines.append(f"- 标的：{n_total} | 冷启动：{n_cold}/{n_total} | 样本最多：{sample_max}天")
    lines.append(f"- 方向展示：{'v2（缺失/0 记中性）' if USE_DIRECTION_V2 else '旧口径（缺失记偏弱）'}")
    lines.append(f"- 术语风格：{_TERM_STYLE}")
    lines.append("")
    lines.append("> 免责声明：本报告为观察清单，不构成交易信号。")
    lines.append("> A区：近忧=近月结构，远虑=远月结构，伏笔=近远月背离。")
    lines.append("> B区：无自身期权，只出现货描述 + 天气解读，代理环境未验证。")
    lines.append("> 每个标的末尾的“一句话”是整段解读；有事的再往上翻数字。\n")
    lines.append("---\n")

    structure_map = _load_structure_map(data_date)
    build_a_section(today, lines, structure_map)
    lines.append("---\n")
    build_b_section(today, lines, structure_map)
    lines.append("---\n")
    build_structure_section(data_date, lines)
    lines.append("## 附录：背离模式说明\n")
    lines.append("- **近月紧张、远月平静**：短期有事件，长期认为会过去 → 近忧大于远虑")
    lines.append("- **近月平静、远月紧张**：短期麻痹，远期在防 → 远虑大于近忧")
    lines.append("- **近月进攻、远月防守**：短期乐观但远期在防 → 伏笔，近月忽视的风险")
    lines.append("- **近月防守、远月进攻**：短期谨慎但远期乐观 → 近忧大于远虑")
    lines.append("- 远月数据质量 low 时，远虑与伏笔仅参考")
    lines.append("")
    lines.append("---\n")
    lines.append("## 附录：术语速查\n")
    lines.append("| 术语 | 大白话 | 这意味着什么/该关注什么 |")
    lines.append("|---|---|---|")
    lines.append("| ATM IV | 平值期权预期波动 | 越高保险费越贵，方向不预示 |")
    lines.append("| Skew | 防跌险比防涨险贵多少 | 正=更怕跌，负=更怕涨 |")
    lines.append("| PCR | 看跌筹码÷看涨筹码 | >1 偏防守，<1 偏进攻 |")
    lines.append("| GEX | 做市商对冲盘 | 正=压波动（震荡概率高），负=放大波动 |")
    lines.append("| 压波动 | 做市商正Gamma时，对冲行为抑制价格单边 | 涨不动也跌不深，适合高抛低吸，不适合追趋势 |")
    lines.append("| 放大波动 | 做市商负Gamma时，对冲行为助推价格单边 | 涨得快跌得也快，趋势延续性强，注意止损 |")
    lines.append("| PutWall | 下方持仓最集中的行权价 | 下沿支撑位，跌破=加速下跌 |")
    lines.append("| CallWall | 上方持仓最集中的行权价 | 上沿阻力位，突破=加速上涨 |")
    lines.append("| 钉区间 | 价格夹在两墙之间 | 箱体震荡，等突破 |")
    lines.append("| 破PutWall | 价格跌破下沿 | 下跌可能加速，不是抄底信号 |")
    lines.append("| 破CallWall | 价格涨破上沿 | 上涨可能加速，注意波动放大 |")
    lines.append("| 期限差 | 近月减远月 | 正=近月更紧，负=远月更紧 |")
    lines.append("| 分位 | 当前值在历史排第几 | 高=贵，低=便宜 |")
    lines.append("| 冷启动 | 样本<60天 | 分位别当真，只看趋势 |")
    lines.append("| 量比 | 今天成交量÷5日均量 | 大=热闹，小=冷清 |")
    lines.append("| 量比趋势 | 今日量比÷前5日量比均值（不含今日） | >1.2=较前5日放量，与上面的量比是两个指标 |")
    lines.append("| 动量衰减 | 5日涨幅−20日涨幅÷4 | 正=短期强于20日均速；跌势中为正意味着跌势放缓，不是加速 |")
    lines.append("| 远月 | 次月合约（不是最远月） | 末月持仓常不足2%，另列末月备查 |")
    lines.append("| 主力净比 | 大单净流入÷成交额 | 正=大资金进，负=大资金出 |")
    lines.append("| 方向分 | 5个现货指标打分 | 正=偏强，负=偏弱，0=中性 |")
    lines.append("| 代理传导 | 用大盘期权旁证行业 | 未验证，只作旁证 |")
    # v0.4.20: 机制状态五态 + 两融术语（原先只有正文标注、速查表未收录）
    lines.append("| 机制 牵制 | 期权结构在压波动 | 震荡概率高；但只看期权面，不代表资金面也在托 |")
    lines.append("| 机制 放大 | 期权结构在助推单边 | 涨跌都可能加速，注意止损 |")
    lines.append("| 机制 疑似共振 | 多个通道同时偏放大 | ⚠暂定：同质化数据未足，不是完整共振结论 |")
    lines.append("| 机制 中性 | 两边都不明显 | 没有明确的结构偏向 |")
    lines.append("| 机制 牵制存疑 | 期权结构说压波动，但杠杆资金在撤 | 两股力量相反，别把牵制当安全垫；评分未改，只是标签降级 |")
    lines.append("| ⚠资金面否决 | 去杠杆压力≥0.60 时把牵制改判存疑 | 即余额5日跌幅≥9%；与下面\"快速去杠杆\"的10%是两个阈值，别混 |")
    lines.append("| ⚠口径不全 | 牵制评分有分量缺失 | 剩余分量被重新归一，分数偏高，读时要打折 |")
    lines.append("| 两融 余额5日 | 融资余额较5个交易日的变化 | 负=去杠杆（借钱买的在撤），≤−10%标快速去杠杆 |")
    lines.append("| 偿还/买入 | 当日融资偿还额÷买入额 | >1=净偿还（还的比借的多）；深市无偿还额故不显示 |")
    lines.append("| 余额/估算市值 | 融资余额÷(份额×收盘价) | 杠杆水位参考；分母是估算值非交易所口径，不进评分 |")
    lines.append("| 去杠杆 ≠ 强平 | 偿还额里混了主动还款 | 分不清被动强平；真强平判据(维持担保比例)已停止披露 |")
    lines.append("| 两融(本标的) | 行业ETF自身的真实两融数据 | 不是代理推得的，与同行代理机制值是两个口径 |")

    out_dir = Path(output_dir) if output_dir else Path(DEFAULT_REPORTS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"daily_report_{data_date}.md"
    content = "\n".join(lines)
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"[OK] 完整版归档 -> {out_file}")

    wrote = _write_latest_with_guard(content, data_date)
    if wrote:
        print(f"[OK] 最新日报（完整版）-> {LATEST_REPORT}")

    print(f"[统计] 标的{n_total} | 冷启动{n_cold} | 样本最多{sample_max}天 | v2={USE_DIRECTION_V2} | term={_TERM_STYLE}")
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--features-dir", default=DEFAULT_FEATURES_DIR)
    parser.add_argument("--output-dir", default=None)
    args = parser.parse_args()
    sys.exit(run(args.features_dir, args.date, args.output_dir))


if __name__ == "__main__":
    main()                                                                 # 测试隔离层

