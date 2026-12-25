"""06b_b2b_report.py (v0.1.0)

B2B 精简版市场结构数据日报（合规版）。

定位：面向机构客户（量化私募 / 金融数据商 / 券商 IT）的客观市场结构数据摘要。
与完整版日报（06_report.py）并存，互不影响：
  reports/b2b_report_{date}.md   ← B2B 版归档
  最新B2B日报.md                  ← B2B 版（根目录，每次覆盖，有日期守卫）

合规设计（核心）：
  本模块只呈现客观市场结构指标与数据质量元信息，刻意剔除以下内容——
    × 方向判断（偏强 / 偏弱 / 看多 / 看空）
    × 买卖建议、交易信号、荐股
    × 价格预测、崩溃价、安全垫、抄底 / 逃顶
    × 机制的方向性解读（牵制 / 放大 / 共振 等含操作暗示的标签）
  保留：IV / Skew / PCR / GEX / 墙态 / OI 占比 / 流动性 / 机械对冲标记 /
        两融客观变化 / 样本量与冷启动状态 / 数据可用性。
  目的：把产品价值落在「数据工程与客观结构描述」，而非「投资决策辅助」，
        规避《证券法》第 120/160 条证券投资咨询特许经营的合规风险。

数据来源：复用 06_report 的 _load_structure_map 与 features parquet，
  不重复实现数据加载逻辑，保证与完整版同源。

v0.4.1：报告头部新增「两融截至」说明（_margin_coverage_line，只读校验）——
  按上交所细则第51条点明当日两融次日才披露，避免把披露节奏误读为数据缺失；
  配套 生成B2B日报.bat 出报告前先跑 fetch_margin --date（已存在自动跳过）。
v0.4.0：新增盘友圈文章稿自动生成（common/article_gen，同源数据≥300字纯客观），
  输出 reports/盘友圈文章_{date}.md 与 最新盘友圈文章稿.md，随日报每日更新，
  用户复制粘贴即可发布；失败降级不阻断。
v0.3.0：报告标题/页眉去掉「B2B 精简版」字样（对外即《市场结构数据日报》）；
  新增微信长图导出（common/image_export，PIL渲染1080px宽PNG），输出
  reports/b2b_report_{date}.png 与 最新B2B日报.png，失败降级不阻断。
v0.2.0：排版重构——仿完整版日报，一个标的一节（### 标题 + 现货/期权结构/
  数据质量/两融 分组短句），不再堆大表格；新增 PDF 导出（common/pdf_export，
  经本机 Word，失败降级保留 MD）；输出增加 reports/b2b_report_{date}.pdf
  与 最新B2B日报.pdf。
v0.1.0：首版。A 区自身期权结构表 + B 区现货与份额表 + 数据质量说明。
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from common.paths import get_reports_dir, get_latest_reports_dir

SCRIPT_VERSION = "0.4.14"

SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT_ENV = os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_PROJECT_ROOT_ENV) if _PROJECT_ROOT_ENV else SCRIPT_DIR.parent
DEFAULT_FEATURES_DIR = str(PROJECT_ROOT / "data" / "features")
DEFAULT_REPORTS_DIR = str(get_reports_dir(PROJECT_ROOT))
LATEST_B2B_REPORT = get_latest_reports_dir(PROJECT_ROOT) / "最新B2B日报.md"

MODULE_INFO = {
    "name": "06b_b2b_report.py",
    "version": SCRIPT_VERSION,
    "inputs": [
        "data/features/features_pct_{date}.parquet",
        "data/features/features_today_{date}.parquet",
        "data/validation/structure_{date}.parquet（经 06_report._load_structure_map）",
    ],
    "outputs": [
        "日报/期权观测系统/归档/b2b_report_{date}.md（B2B 版归档，按日留存）",
        "日报/期权观测系统/最新/最新B2B日报.md（B2B 版，每次覆盖，有日期守卫）",
    ],
    # ★条件产物单独登记，不进 outputs：pdf/png 依赖本机 Word、Pillow 在场，
    #   缺库时脚本只提醒不阻断。而 postflight 按 outputs 里含 {date} 的归档
    #   产物做存在性+字节硬判，条件产物进 outputs 会让没装 Word 的机器必然
    #   误报发布失败。故此处只做如实声明，由 update_map 渲染进模块清单。
    "optional_outputs": [
        "日报/期权观测系统/归档/b2b_report_{date}.pdf（需本机 Word，缺则跳过）",
        "日报/期权观测系统/归档/b2b_report_{date}.png（微信长图，需 Pillow）",
        "日报/期权观测系统/归档/盘友圈文章_{date}.md",
        "日报/期权观测系统/归档/异动榜卡片_{date}.png（需 Pillow）",
        "日报/期权观测系统/最新/最新B2B日报.pdf（Word 在场时复制）",
        "日报/期权观测系统/最新/最新B2B日报.png（Pillow 在场时复制）",
        "日报/期权观测系统/最新/最新盘友圈文章稿.md",
        "日报/期权观测系统/最新/最新异动榜卡片.png（Pillow 在场时复制）",
    ],
    "key_functions": [
        "run", "build_b2b_report", "_load_today",
        "_build_a_section", "_build_b_section", "_build_quality_section",
        "_fmt_iv", "_fmt_skew", "_fmt_pcr", "_fmt_gex", "_fmt_ratio",
        "_wall_state_cn", "_margin_cell", "_sample_cell",
        "_write_latest_with_guard", "_read_latest_report_date",
        "_shape_line",
    ],
    "anchors_global": ["合规边界声明", "数据质量与样本说明", "字段口径"],
    "preserved_features": [
        "只呈现客观市场结构指标，不含方向判断/买卖建议/价格预测",
        "A区自身期权结构表（IV/Skew/PCR/GEX/墙态/OI占比/流动性）",
        "B区现货与份额客观数据表（无代理方向解读）",
        "两融客观变化（余额5日/偿还买入比），标注数据可用性",
        "冷启动与样本量显式标注，数据质量元信息",
        "复用 06_report._load_structure_map，与完整版同源",
        "日报归档 reports/，根目录保留最新B2B日报.md，日期守卫不回退",
    ],
    "known_pitfalls": [
        "严禁加入方向/看多/看空/崩溃价/安全垫/买卖/抄底等含投资建议语义的词",
        "墙态只描述客观位置（区间内/跌破下沿/突破上沿），不写加速涨跌等操作暗示",
        "两融措辞用去杠杆/加杠杆（客观资金变化），不用强平（无法分离被动强平）",
        "GEX 只给原始数值与正负，不解读为压波动/放大波动的操作结论",
        "B区不呈现代理机制方向，只给本标的现货与份额客观数据",
        "_load_today 与 06_report.run 同逻辑：pct 缺失时 fallback today 并标冷启动",
        "输出目录用绝对路径（PROJECT_ROOT/reports），不依赖 cwd",
        "v0.4.12(接线3): _spot_lines 收盘价行后加形态透传行，同源复用 06_report._fmt_shape_line"
        "（_shape_line 惰性加载缓存，避免第二份实现）；形态是采集源描述，"
        "文案含不参与判定声明，无方向/建议词；B区仍不呈现代理解读",
    ],
}


# ---------------------------------------------------------------------------
# 复用 06_report 的结构数据加载（同源，避免重复实现）
# ---------------------------------------------------------------------------
def _load_report_module():
    """按文件路径加载 06_report.py（数字开头无法常规 import）。"""
    path = SCRIPT_DIR / "06_report.py"
    spec = importlib.util.spec_from_file_location("_b2b_src_06_report", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载 06_report.py: {path}")
    mod = importlib.util.module_from_spec(spec)
    mod.__file__ = str(path)
    sys.modules["_b2b_src_06_report"] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# 客观格式化（只描述数值与客观状态，不含操作暗示）
# ---------------------------------------------------------------------------
def _num(v, n=3):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    try:
        return f"{float(v):.{n}f}"
    except (TypeError, ValueError):
        return "—"


def _fmt_iv(v):
    """隐含波动率，百分比客观值。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"{float(v) * 100:.1f}%"


def _fmt_skew(v):
    return _num(v, 3)


def _fmt_pcr(v):
    return _num(v, 2)


def _fmt_gex(v):
    """GEX 原始数值（科学计数），只给客观值与正负，不做操作解读。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"{float(v):+.3e}"


def _fmt_ratio(v):
    """0~1 小数转百分比（OI 占比、流动性等）。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"{float(v) * 100:.1f}%"


def _fmt_signed_pct(v):
    """0~1 小数转带符号百分比（份额变化、两融等小数比例字段）。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"{float(v) * 100:+.1f}%"


def _fmt_pct_direct(v):
    """已是百分数（0~100）的字段直接加 %，不再乘 100。

    用于 chg/ret5/ret20/mainnet——03 已 ×100，与 06_report.pct() 同口径。
    小数比例（0~1）请用 _fmt_signed_pct / _fmt_ratio，勿混用。
    """
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"{float(v):+.2f}%"


_WALL_CN = {
    "inside": "区间内",
    "between": "区间内",
    "钉区间": "区间内",
    "below_put": "跌破下沿",
    "破PutWall": "跌破下沿",
    "above_call": "突破上沿",
    "破CallWall": "突破上沿",
}


def _wall_state_cn(state):
    """墙态客观描述：只说价格相对持仓墙的位置，不含涨跌加速等操作暗示。"""
    if state is None or (isinstance(state, float) and pd.isna(state)):
        return "—"
    s = str(state)
    return _WALL_CN.get(s, s)


_MARGIN_STATUS_CN = {
    "ok": "可用",
    "no_file": "无文件",
    "no_target": "无目标数据",
    "insufficient_history": "历史不足",
}


def _margin_cell(st: dict) -> str:
    """两融客观变化单元格。无数据时标注可用性，不编造。"""
    if not st:
        return "无数据"
    status = str(st.get("margin_data_status", "") or "")
    d5 = st.get("margin_deleverage_5d")
    if d5 is None or (isinstance(d5, float) and pd.isna(d5)):
        return _MARGIN_STATUS_CN.get(status, "无数据")
    try:
        d5 = float(d5)
    except (TypeError, ValueError):
        return "无数据"
    out = f"余额5日{d5:+.1%}"
    rb = st.get("margin_repay_buy_ratio")
    if rb is not None and pd.notna(rb):
        out += f" / 偿还买入{float(rb):.2f}"
    return out


def _sample_cell(r) -> str:
    """样本量与冷启动状态（数据质量元信息）。"""
    sd = r.get("sample_days")
    cold = r.get("cold_start")
    sd_s = str(int(sd)) if pd.notna(sd) else "—"
    if cold is True or (pd.notna(cold) and bool(cold)):
        return f"{sd_s}天·冷启动"
    return f"{sd_s}天"


# ---------------------------------------------------------------------------
# 数据加载（与 06_report.run 同逻辑）
# ---------------------------------------------------------------------------
def _load_today(features_dir: str, data_date: str):
    """返回 (today_df, n_total, n_cold, sample_max)；无数据返回 (None,0,0,0)。"""
    feat_path = Path(features_dir)
    pct_file = feat_path / f"features_pct_{data_date}.parquet"
    today_file = feat_path / f"features_today_{data_date}.parquet"

    if not pct_file.exists():
        if today_file.exists():
            df = pd.read_parquet(today_file)
            today = df.copy()
            today["cold_start"] = True
            today["sample_days"] = 1
            return today, len(today), len(today), 1
        return None, 0, 0, 0

    df = pd.read_parquet(pct_file)
    today = df[df["date"] == data_date].copy()
    if today.empty:
        return None, 0, 0, 0
    n_total = len(today)
    n_cold = int(today["cold_start"].sum()) if "cold_start" in today.columns else 0
    sample_max = int(today["sample_days"].max()) if "sample_days" in today.columns else 0
    return today, n_total, n_cold, sample_max


def _has_option(r) -> bool:
    """判定是否有自身期权（A区）：近月 ATM IV 存在即视为有。"""
    v = r.get("near_atm_iv")
    return v is not None and pd.notna(v)


# ---------------------------------------------------------------------------
# 逐标的分节构建（v0.2.0：仿完整版日报，一个标的一节，分组短句，不堆大表）
# ---------------------------------------------------------------------------
_SHAPE_FMT = None


def _shape_line(r):
    """接线3：形态透传行，同源复用 06_report._fmt_shape_line（避免第二份实现）。

    透传采集源描述，不参与判定；NaN/空串渲染为—。惰性加载并缓存。
    """
    global _SHAPE_FMT
    if _SHAPE_FMT is None:
        _SHAPE_FMT = _load_report_module()._fmt_shape_line
    return _SHAPE_FMT(r)


def _spot_lines(r, lines):
    """现货客观数据（两行短句＋形态透传行）。"""
    lines.append(
        f"- 收盘价 {_num(r.get('close'), 4)} ｜ 当日 {_fmt_pct_direct(r.get('chg'))}"
        f" ｜ 5日 {_fmt_pct_direct(r.get('ret5'))} ｜ 20日 {_fmt_pct_direct(r.get('ret20'))}"
    )
    # 接线3：形态透传列展示（采集参考，不参与判定）
    lines.append(_shape_line(r))
    lines.append(
        f"- 量比 {_num(r.get('volratio'), 2)} ｜ 主力净比 {_fmt_pct_direct(r.get('mainnet'))}"
        f" ｜ 份额5日变化 {_fmt_signed_pct(r.get('share_chg_5d'))}"
    )


def _option_lines(r, lines):
    """期权客观结构（近月/远月/墙位置三行短句）。"""
    lines.append(
        f"- 近月：IV {_fmt_iv(r.get('near_atm_iv'))} ｜ Skew {_fmt_skew(r.get('near_skew'))}"
        f" ｜ PCR {_fmt_pcr(r.get('near_pcr'))} ｜ GEX {_fmt_gex(r.get('near_gex'))}"
        f" ｜ OI占比 {_fmt_ratio(r.get('near_oi_share'))}"
    )
    lines.append(
        f"- 远月：IV {_fmt_iv(r.get('far_atm_iv'))} ｜ Skew {_fmt_skew(r.get('far_skew'))}"
        f" ｜ PCR {_fmt_pcr(r.get('far_pcr'))} ｜ GEX {_fmt_gex(r.get('far_gex'))}"
        f" ｜ OI占比 {_fmt_ratio(r.get('far_oi_share'))}"
    )
    lines.append(
        f"- 持仓墙位置：近月 {_wall_state_cn(r.get('near_wall_state'))}"
        f" ｜ 远月 {_wall_state_cn(r.get('far_wall_state'))}"
        "（仅描述价格相对持仓集中行权价的位置）"
    )


def _quality_lines(r, st, lines):
    """数据质量（流动性/机械对冲/样本，一行）。"""
    lr = st.get("liquid_ratio") if st else None
    mech = ("是" if st.get("mechanical_flag") else "否") if st else "—"
    lines.append(
        f"- 流动性 {_fmt_ratio(lr)} ｜ 整数关口集中 {mech} ｜ 样本 {_sample_cell(r)}"
    )


def _build_a_section(today, structure_map, lines):
    """A区：有自身期权的标的，逐标的分节。"""
    a = today[today.apply(_has_option, axis=1)].copy()
    lines.append("## A区：有自身期权的标的\n")
    if a.empty:
        lines.append("_无自身期权标的_\n")
        return
    lines.append("> 每标的一节，均为客观市场结构指标。GEX 为对冲敞口原始值（正/负仅表符号）。\n")
    for _, r in a.iterrows():
        code = str(r.get("code", ""))
        st = structure_map.get(code, {})
        lines.append(f"### {r.get('name', '')} ({code})\n")
        lines.append("**现货**")
        _spot_lines(r, lines)
        lines.append("")
        lines.append("**期权结构（客观指标）**")
        _option_lines(r, lines)
        lines.append("")
        lines.append("**数据质量**")
        _quality_lines(r, st, lines)
        lines.append("")
        lines.append("**两融（客观变化）**")
        lines.append(f"- {_margin_cell(st)}")
        lines.append("")


def _build_b_section(today, structure_map, lines):
    """B区：无自身期权的标的，逐标的分节（不含代理方向解读）。"""
    b = today[~today.apply(_has_option, axis=1)].copy()
    lines.append("## B区：无自身期权的标的\n")
    if b.empty:
        lines.append("_无此类标的_\n")
        return
    lines.append("> 本区标的无自身期权，仅呈现现货与份额的客观数据，不提供代理方向解读。\n")
    for _, r in b.iterrows():
        code = str(r.get("code", ""))
        st = structure_map.get(code, {})
        lines.append(f"### {r.get('name', '')} ({code})\n")
        lines.append("**现货与份额**")
        _spot_lines(r, lines)
        lines.append("")
        lines.append("**数据质量**")
        _quality_lines(r, st, lines)
        lines.append("")
        lines.append("**两融（客观变化）**")
        lines.append(f"- {_margin_cell(st)}")
        lines.append("")


def _build_quality_section(n_total, n_cold, sample_max, structure_map, lines):
    """数据质量与样本说明（数据工程元信息，B2B 核心价值）。"""
    lines.append("## 数据质量与样本说明\n")
    lines.append(f"- 标的总数：{n_total}")
    lines.append(f"- 冷启动标的：{n_cold}/{n_total}（样本 < 60 天，历史分位不具统计意义）")
    lines.append(f"- 最大样本量：{sample_max} 天")
    # 两融数据可用性统计
    n_margin_ok = sum(
        1 for st in structure_map.values()
        if str(st.get("margin_data_status", "")) == "ok"
    )
    lines.append(f"- 两融数据可用标的：{n_margin_ok}/{len(structure_map)}（其余为无文件/历史不足/无目标）")
    lines.append("")
    lines.append("**数据可用性标记说明**：")
    lines.append("- 冷启动：样本不足 60 天，所有历史分位类指标仅供参考，不应用于统计推断。")
    lines.append("- 两融「无文件/历史不足/无目标」：该标的两融数据缺失，非数值为零，不可据此判断资金面。")
    lines.append("- 「—」：该字段原始数据缺失，未做任何填充或反推。")
    lines.append("- 流动性：有成交持仓的合约占比，越高表示指标受报价噪音污染越小。")
    lines.append("")


# ---------------------------------------------------------------------------
# 两融截至说明（v0.4.1）
# ---------------------------------------------------------------------------
def _margin_coverage_line(data_date: str) -> str:
    """说明两融数据截至哪一天，并点明当日未披露属交易所节奏而非缺数。

    依据上交所细则第51条：每交易日开市前公布**前一交易日**两融信息，
    故当日跑必然只能拿到前一交易日；深市更晚。此处只读文件状态，不下载。
    """
    try:
        from common.margin_check import check_margin_data
        res = check_margin_data(str(data_date))
        st = res.get("status")
        if st == "ok":
            return f"两融数据：沪深 {data_date} 均已就位"
        if st == "weekend":
            return f"两融数据：{data_date} 为非交易日，交易所不披露（正常）"
        if st == "lag":
            return (f"两融数据：沪市 {data_date} 已就位，深市尚未披露"
                    "（深交所晚于上交所，次日补齐，非数据缺失）")
        # missing / no_dir：当日尚未披露或下载失败，需说清规律与影响
        return (f"两融数据：{data_date} 尚未就位。交易所于次一交易日开市前公布"
                "前一交易日两融信息（上交所细则第51条），故当日数据次日方可获得；"
                "本报告两融项按实际可得日期呈现，未做填充")
    except Exception:
        return "两融数据：状态未能校验（不影响期权与现货部分）"


# ---------------------------------------------------------------------------
# 报告组装
# ---------------------------------------------------------------------------
def build_b2b_report(today, data_date, n_total, n_cold, sample_max, structure_map) -> str:
    lines = [f"# 市场结构数据日报 {data_date}\n"]
    lines.append(f"- 数据日期：{data_date}（交易日收盘后状态）")
    _now = datetime.now()
    _cross = _now.strftime("%Y%m%d") != str(data_date)
    lines.append(f"- 生成时间：{_now:%Y-%m-%d %H:%M:%S}"
                 + ("（**跨日生成**：标题日期=最新完整数据日，非运行日；当日数据导出后重跑即更新）"
                    if _cross else ""))
    lines.append(f"- 标的：{n_total} | 冷启动：{n_cold}/{n_total} | 样本最多：{sample_max}天")
    lines.append(f"- {_margin_coverage_line(data_date)}")
    lines.append("")
    lines.append("## 合规边界声明\n")
    lines.append("> 本报告为**客观市场结构数据摘要**，面向机构客户的数据工程与结构研究用途。")
    lines.append("> 报告**不含**任何证券投资分析、预测或建议，**不构成**投资建议、交易信号或荐股。")
    lines.append("> 所有指标均为市场公开数据的客观计算结果；「—」表示原始数据缺失，未做填充。")
    lines.append("> 使用者应自行独立判断，本报告不作为任何投资决策的依据。")
    lines.append("")
    # v0.4.3: 利率口径说明（三态 + 抓取源 + 交叉验证源），置于靠前部分。
    try:
        from common.risk_free import (get_rate_state, format_rate_note,
                                      authenticity_summary)
        lines.extend(format_rate_note(get_rate_state(str(data_date)),
                                      authenticity_summary(), external=True))
    except Exception as e:
        lines.append(f"## 利率口径说明\n\n- 利率状态未能获取（{type(e).__name__}），"
                     "本报告沿用配置中的定价参数。\n")
    # v0.4.5: 统一数据说明（估算/缺失/披露时点），对外日报必备。
    try:
        from common.data_note import build_data_note
        lines.extend(build_data_note(str(data_date)))
    except Exception as e:
        lines.append(f"## 数据说明\n\n- 未能生成（{type(e).__name__}）。\n")
    lines.append("---\n")
    _build_a_section(today, structure_map, lines)
    lines.append("---\n")
    _build_b_section(today, structure_map, lines)
    lines.append("---\n")
    _build_quality_section(n_total, n_cold, sample_max, structure_map, lines)
    lines.append("## 字段口径\n")
    lines.append("- **近月IV**：近月平值期权隐含波动率（年化，百分比）")
    lines.append("- **Skew**：偏斜（看跌与看涨隐含波动率之差）")
    lines.append("- **PCR**：看跌/看涨持仓量比值")
    lines.append("- **GEX**：做市商 gamma 敞口原始值（正/负仅表符号）")
    lines.append("- **持仓墙位置**：价格相对持仓集中行权价的位置（区间内/跌破下沿/突破上沿）")
    lines.append("- **OI占比**：该到期月持仓量占全到期月的比例")
    lines.append("- **流动性**：有成交持仓的合约占比")
    lines.append("- **整数关口集中**：持仓是否集中在整数行权价（客观标记，非方向观点）")
    lines.append("- **两融余额5日**：融资余额较5个交易日前的变化（客观资金存量变化）")
    lines.append("- **偿还买入**：当日融资偿还额/买入额（深市无偿还额则省略）")
    lines.append("- **份额5日变化**：基金份额较5个交易日前的申赎变化")
    lines.append("- **主力净比**：大单净流入/成交额")
    lines.append("- **样本**：历史样本天数；冷启动=不足60天")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 持久化（日期守卫，与 06_report 同机制）
# ---------------------------------------------------------------------------
def _read_latest_report_date() -> Optional[str]:
    if not LATEST_B2B_REPORT.exists():
        return None
    try:
        head = LATEST_B2B_REPORT.read_text(encoding="utf-8").splitlines()[0]
    except Exception:
        return None
    import re
    m = re.search(r"(20\d{6})", head)
    return m.group(1) if m else None


def _write_latest_with_guard(content: str, data_date: str) -> bool:
    cur = _read_latest_report_date()
    if cur is not None and data_date < cur:
        return False
    LATEST_B2B_REPORT.write_text(content, encoding="utf-8")
    return True


def run(features_dir: str, data_date: str, output_dir: Optional[str] = None) -> int:
    today, n_total, n_cold, sample_max = _load_today(features_dir, data_date)
    if today is None:
        print(f"[错误] 未找到 features_pct_{data_date}.parquet 或 features_today_{data_date}.parquet")
        print(f"  → 先跑 03/04 --date {data_date}")
        return 1

    report_mod = _load_report_module()
    structure_map = report_mod._load_structure_map(data_date)

    content = build_b2b_report(today, data_date, n_total, n_cold, sample_max, structure_map)

    out_dir = Path(output_dir) if output_dir else Path(DEFAULT_REPORTS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"b2b_report_{data_date}.md"
    out_file.write_text(content, encoding="utf-8")
    print(f"[OK] B2B版归档 -> {out_file}")

    wrote = _write_latest_with_guard(content, data_date)
    if wrote:
        print(f"[OK] 最新B2B日报 -> {LATEST_B2B_REPORT}")

    # v0.2.0: PDF 导出（本机 Word）。失败只提醒不阻断——MD 始终可用。
    try:
        from common.pdf_export import export_pdf
        pdf_file = out_dir / f"b2b_report_{data_date}.pdf"
        if export_pdf(content, pdf_file, header=f"市场结构数据日报 {data_date}"):
            print(f"[OK] B2B版PDF -> {pdf_file}")
            if wrote:
                latest_pdf = LATEST_B2B_REPORT.parent / "最新B2B日报.pdf"
                import shutil
                shutil.copyfile(pdf_file, latest_pdf)
                print(f"[OK] 最新B2B日报PDF -> {latest_pdf}")
        else:
            print("[提示] PDF 导出不可用（需本机 Microsoft Word），已保留 MD 版本")
    except Exception as e:
        print(f"[提示] PDF 导出失败（不影响MD日报）: {type(e).__name__}: {e}")

    # v0.3.0: 微信长图导出（PIL渲染，手机宽度1080px）。失败只提醒不阻断。
    try:
        from common.image_export import export_image
        png_file = out_dir / f"b2b_report_{data_date}.png"
        if export_image(content, png_file):
            print(f"[OK] 微信长图 -> {png_file}")
            if wrote:
                latest_png = LATEST_B2B_REPORT.parent / "最新B2B日报.png"
                import shutil
                shutil.copyfile(png_file, latest_png)
                print(f"[OK] 最新微信长图 -> {latest_png}")
        else:
            print("[提示] 长图导出不可用（需 Pillow 与本机中文字体），已保留 MD/PDF")
    except Exception as e:
        print(f"[提示] 长图导出失败（不影响MD/PDF日报）: {type(e).__name__}: {e}")

    # v0.4.0: 盘友圈文章稿自动生成（同源数据，≥300字纯客观+风险声明）。
    try:
        from common.article_gen import build_article, build_movers_card
        article = build_article(today, structure_map, data_date)
        art_file = out_dir / f"盘友圈文章_{data_date}.md"
        art_file.write_text(article, encoding="utf-8")
        print(f"[OK] 盘友圈文章稿归档 -> {art_file}")
        if wrote:
            latest_art = LATEST_B2B_REPORT.parent / "最新盘友圈文章稿.md"
            latest_art.write_text(article, encoding="utf-8")
            print(f"[OK] 最新盘友圈文章稿 -> {latest_art}（复制粘贴即可发布）")
        # v0.4.6: 异动榜卡片PNG（盘友圈传播配图，仅客观记录+声明）。
        # v0.4.9: 固定尺寸 800×320 像素（用户指定规格，原500×300）。
        try:
            from common.image_export import export_image_fixed
            card_md = build_movers_card(today, structure_map, data_date)
            card_png = out_dir / f"异动榜卡片_{data_date}.png"
            if export_image_fixed(card_md, card_png, width=800, height=320):
                print(f"[OK] 异动榜卡片 -> {card_png}")
                if wrote:
                    latest_card = LATEST_B2B_REPORT.parent / "最新异动榜卡片.png"
                    import shutil
                    shutil.copyfile(card_png, latest_card)
                    print(f"[OK] 最新异动榜卡片 -> {latest_card}")
            else:
                print("[提示] 异动榜卡片导出不可用（需Pillow与中文字体），文章稿内表格仍可用")
        except Exception as e:
            print(f"[提示] 异动榜卡片导出失败（不影响文章稿）: {type(e).__name__}: {e}")
    except Exception as e:
        print(f"[提示] 文章稿生成失败（不影响日报）: {type(e).__name__}: {e}")

    print(f"[统计] 标的{n_total} | 冷启动{n_cold} | 样本最多{sample_max}天 | 两融可用{sum(1 for s in structure_map.values() if str(s.get('margin_data_status',''))=='ok')}")
    return 0


def main():
    parser = argparse.ArgumentParser(description="B2B 精简版市场结构数据日报（合规版）")
    parser.add_argument("--date", required=True)
    parser.add_argument("--features-dir", default=DEFAULT_FEATURES_DIR)
    parser.add_argument("--output-dir", default=None)
    args = parser.parse_args()
    sys.exit(run(args.features_dir, args.date, args.output_dir))


if __name__ == "__main__":
    main()
