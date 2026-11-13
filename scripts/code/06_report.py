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

SCRIPT_VERSION = "0.4.10"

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
    "version": SCRIPT_VERSION,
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
        "近忧（近月）", "远虑（远月）", "伏笔（背离）",
        "天气解读", "当前天气", "近忧", "远虑", "伏笔",
    ],
    "anchors_b": ["当前天气", "持续性", "代理传导"],
    "anchors_global": ["免责声明", "背离模式说明"],
    "preserved_features": [
        "A区近忧/远虑/伏笔三节",
        "B区天气解读（当前天气+持续性）",
        "B区代理传导（未验证标记）",
        "A区六层天气解读",
        "日报归档到 reports/，根目录保留最新日报.md",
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
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        return f"{float(v):.0f}%"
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


def interpret_row(r, is_a_zone: bool = True) -> str:
    """把一行关键字段翻译成 2-5 句人话。

    每个状态词后括号是“这意味着什么/该关注什么”，不是定义。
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

    if r.get("cold_start") if hasattr(r, "get") else False:
        parts.append("样本不足60天（分位别当真）")

    return "；".join(parts) + "。"


def cold_tag(row):
    if row.get("cold_start"):
        return "冷启动(样本%d天)（<60天，分位别当真）" % int(row.get("sample_days", 0))
    return "样本%d天" % int(row.get("sample_days", 0))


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
        persist.append("短期动量强于20日均速，雨在加速" if md > 0
                       else "短期动量弱于20日均速，雨在衰减")
    if pd.notna(vt):
        if vt > 1.2:
            persist.append(f"量比{vt:.2f}倍，放量")
        elif vt < 0.8:
            persist.append(f"量比{vt:.2f}倍，缩量")

    return {
        "current": current,
        "near": "；".join(near) if near else "无近月数据",
        "far": "；".join(far) if far else "无远月数据",
        "diver": "；".join(diver) if diver else "无背离信号",
        "mid": "；".join(mid) if mid else "—",
        "persist": "；".join(persist) if persist else "—",
    }


def build_a_section(df, lines):
    a = df[df["has_option"] == 1].copy()
    lines.append("## A区：有自身期权的标的\n")
    lines.append("> 近忧=近月结构，远虑=远月结构，伏笔=近远月背离。\n")
    if a.empty:
        lines.append("_无数据_\n")
        return
    for _, r in a.iterrows():
        dtag, dscore = _get_direction_tag(r)
        lines.append(f"### {r.get('name','')} ({r['code']})")
        lines.append(f"- 现价 {fmt(r.get('close'), 4)} | 当日 {fmt(r.get('chg'), 2)}% | 5日 {fmt(r.get('ret5'), 2)}% | 20日 {fmt(r.get('ret20'), 2)}%")
        lines.append(f"- 量比 {fmt(r.get('volratio'), 2)}（今天比平时热闹多少） | 主力净比 {fmt(r.get('mainnet'), 2)}%（大资金进还是出） | 方向 {dtag or '—'}(分{dscore if dscore != '' else '—'})（5个现货指标打分）")
        lines.append("")
        lines.append("  **近忧（近月）**")
        lines.append(f"- 近月ATM IV {fmt(r.get('near_atm_iv'), 4)}（平值预期波动） | Skew {fmt(r.get('near_skew'), 2)}（防跌险贵多少） | PCR {fmt(r.get('near_pcr'), 2)}（看跌÷看涨）")
        lines.append(f"- 距PutWall {fmt(r.get('near_dist_put'), 2)}% | 距CallWall {fmt(r.get('near_dist_call'), 2)}% | {r.get('near_wall_state','—')}（夹在两墙之间=钉区间）")
        lines.append(f"- 近月GEX {fmt(r.get('near_gex'), 0)}（对冲盘，正=压波动） | OI占比 {pct(r.get('near_oi_share'))}（持仓占比）")
        lines.append("")
        lines.append("  **远虑（远月）**")
        lines.append(f"- 远月ATM IV {fmt(r.get('far_atm_iv'), 4)}（平值预期波动） | Skew {fmt(r.get('far_skew'), 2)}（防跌险贵多少） | PCR {fmt(r.get('far_pcr'), 2)}（看跌÷看涨）")
        lines.append(f"- 距PutWall {fmt(r.get('far_dist_put'), 2)}% | 距CallWall {fmt(r.get('far_dist_call'), 2)}% | {r.get('far_wall_state','—')}（夹在两墙之间=钉区间）")
        lines.append(f"- 远月GEX {fmt(r.get('far_gex'), 0)}（对冲盘，正=压波动） | OI占比 {pct(r.get('far_oi_share'))}（持仓占比） | 质量 {r.get('far_data_quality','—')}（low=远月持仓少，仅参考）")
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
        lines.append("")
        # v0.4.10: 一句话移到末尾
        lines.append(f"> **一句话**：{interpret_row(r, True)}")
        lines.append("")


def build_b_section(df, lines):
    b = df[df["has_option"] != 1].copy()
    lines.append("## B区：无自身期权的行业/主题ETF\n")
    lines.append("> 代理传导力为硬编码权重，**主观代理，未验证**，只作宽基环境旁证。\n")
    if b.empty:
        lines.append("_无数据_\n")
        return
    for _, r in b.iterrows():
        dtag, dscore = _get_direction_tag(r)
        lines.append(f"### {r.get('name','')} ({r['code']})")
        lines.append(f"- 现价 {fmt(r.get('close'), 4)} | 当日 {fmt(r.get('chg'), 2)}% | 5日 {fmt(r.get('ret5'), 2)}% | 20日 {fmt(r.get('ret20'), 2)}%")
        lines.append(f"- 量比 {fmt(r.get('volratio'), 2)}（今天比平时热闹多少） | 主力净比 {fmt(r.get('mainnet'), 2)}%（大资金进还是出） | 距5日线 {fmt(r.get('ma5dist'), 2)}%")
        lines.append(f"- 现货动量：{dtag or '—'}(分{dscore if dscore != '' else '—'})（5个现货指标打分）")
        wc = weather_commentary(r)
        lines.append(f"- 当前天气：{wc['current']}")
        lines.append(f"- 持续性：{wc['persist']}")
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
        # v0.4.10: 一句话移到末尾
        lines.append(f"> **一句话**：{interpret_row(r, False)}")
        lines.append("")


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
    lines.append(f"- 生成：{datetime.now():%Y-%m-%d %H:%M:%S}")
    lines.append(f"- 标的：{n_total} | 冷启动：{n_cold}/{n_total} | 样本最多：{sample_max}天")
    lines.append(f"- 方向展示：{'v2（缺失/0 记中性）' if USE_DIRECTION_V2 else '旧口径（缺失记偏弱）'}")
    lines.append(f"- 术语风格：{_TERM_STYLE}")
    lines.append("")
    lines.append("> 免责声明：本报告为观察清单，不构成交易信号。")
    lines.append("> A区：近忧=近月结构，远虑=远月结构，伏笔=近远月背离。")
    lines.append("> B区：无自身期权，只出现货描述 + 天气解读，代理环境未验证。")
    lines.append("> 每个标的末尾的“一句话”是整段解读；有事的再往上翻数字。\n")
    lines.append("---\n")

    build_a_section(today, lines)
    lines.append("---\n")
    build_b_section(today, lines)
    lines.append("---\n")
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
    lines.append("| PutWall | 下方持仓最集中的行权价 | 下沿支撑位，跌破=加速下跌 |")
    lines.append("| CallWall | 上方持仓最集中的行权价 | 上沿阻力位，突破=加速上涨 |")
    lines.append("| 钉区间 | 价格夹在两墙之间 | 箱体震荡，等突破 |")
    lines.append("| 破PutWall | 价格跌破下沿 | 下跌可能加速，不是抄底信号 |")
    lines.append("| 破CallWall | 价格涨破上沿 | 上涨可能加速，注意波动放大 |")
    lines.append("| 期限差 | 近月减远月 | 正=近月更紧，负=远月更紧 |")
    lines.append("| 分位 | 当前值在历史排第几 | 高=贵，低=便宜 |")
    lines.append("| 冷启动 | 样本<60天 | 分位别当真，只看趋势 |")
    lines.append("| 量比 | 今天成交量÷5日均量 | 大=热闹，小=冷清 |")
    lines.append("| 主力净比 | 大单净流入÷成交额 | 正=大资金进，负=大资金出 |")
    lines.append("| 方向分 | 5个现货指标打分 | 正=偏强，负=偏弱，0=中性 |")
    lines.append("| 代理传导 | 用大盘期权旁证行业 | 未验证，只作旁证 |")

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