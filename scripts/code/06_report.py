"""06_report.py — 期权观测数据快照（纯数据层）

日报输出：
  reports/daily_report_{date}.md   ← 完整版归档
  最新日报.md                       ← 完整版（根目录，每次覆盖，有日期守卫）

v0.7.0 变更（判断层剥离，2026-11-30 用户定案）：
- 日报彻底转为**纯数据快照**：删除「本标的信号：看多N｜风险M」判断行
  （A/B区标题下）、每标的一条的「一句话」判断结论（A/B区末尾）；
- 方向行不再输出「偏强(+5)」判定词，改出「方向净分 +5」原始投票净分；
- 头部 3 行判断读法说明与 AI 阅读协议中 5 条判断类读法移除，只留数据口径类；
- 术语表「本标的信号」行移除，「代理置信度低」措辞去掉指向判断段的表述；
- interpret_row / _signal_line / _capital_divergence_note / _fmt_direction
  及天气层函数**函数体保留但不再被日报调用**（预检把「基线函数消失」判为
  错误，且回归测试仍直调这些函数验证判定口径）；
- 判断内容全部由 06r_interpret_report.py（数据解读报告，内部自用）承载。

历史版本说明（文件头曾长期停留在 v0.4.10，与实际 SCRIPT_VERSION 脱节两个
大版本，v0.7.0 起以 SCRIPT_VERSION 为准，此处只记录破坏性变更）：
v0.4.10：最新日报.md 改写完整版；一句话结论移到每个标的末尾。
v0.4.9：interpret_row 每个状态词后加“含义/该关注”，不是定义。
v0.4.8：速览版（最新日报.md）+ 完整版（reports/）；interpret_row 组合含义。
v0.4.7：正文术语后加短括号解释，末尾加术语速查。
v0.4.6：display.term_style 可选 weather / plain / both。
v0.4.4：_get_direction_tag；display.use_direction_v2 控制旧列/v2 列。
v0.4.3：today.empty 时报错；最新日报.md 加日期守卫。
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

# v0.6.12（2026-11-29）：判定逻辑单一来源化。
# 判断类函数已迁入规则层 common/mechanism_state.py，此处以别名导入复用，
# 不再保留第二份实现——两份同名函数一旦改一处漏一处，就会制造口径分裂
# （与当年 share_signal 三份复制的坑同类）。别名保持旧名，46 处调用点零改动。
from common.mechanism_state import (
    _g,
    get_direction_tag as _get_direction_tag,
    proxy_mech_for as _proxy_mech_for,
    get_proxy_weights as _get_proxy_weights,
    collect_signals_for as _collect_signals_for,
    minor_proxy_notes as _minor_proxy_notes,
    USE_DIRECTION_V2,
    MECH_LABEL_CN as _MECH_LABEL_CN,
)
from common.paths import get_reports_dir, get_latest_reports_dir

SCRIPT_VERSION = "0.6.19"

SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT_ENV = os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_PROJECT_ROOT_ENV) if _PROJECT_ROOT_ENV else SCRIPT_DIR.parent
DEFAULT_FEATURES_DIR = str(PROJECT_ROOT / "data" / "features")
DEFAULT_REPORTS_DIR = str(get_reports_dir(PROJECT_ROOT))
LATEST_REPORT = get_latest_reports_dir(PROJECT_ROOT) / "最新日报.md"

_SETTINGS = load_settings()
_DISPLAY = _SETTINGS.get("display", {})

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
        "build_a_section", "build_b_section", "run",
        "_get_direction_tag", "interpret_row", "_persist_text",
        "_wall_gloss", "_capital_divergence_note",
        "_collect_signals_for", "_signal_line", "_proxy_mech_for",
        "_fmt_direction", "_fmt_wall_dist", "_fmt_own_label",
        "_minor_proxy_notes",
        "_load_causal_stats", "_causal_glossary_lines",
        "_fmt_shape_line", "_rebalance_note",
        "_data_dictionary", "_dict_lookup",
        "weather_commentary(已废弃,不再调用)",
    ],
    "anchors_a": [
        "资金", "近忧（近月）", "远虑（远月）", "伏笔（背离）",
        "分位（未验证）", "持续性", "本标的信号",
    ],
    "anchors_b": ["持续性", "资金", "代理传导", "本标的信号"],
    "anchors_global": ["免责声明", "背离模式说明", "AI 阅读协议"],
    "preserved_features": [
        "A区近忧/远虑/伏笔三节",
        "B区代理传导（未验证标记）",
        "持续性单行（动量+量比趋势，原天气层唯一增量）",
        "日报归档到 reports/，根目录保留最新日报.md",
        "v0.5.0: 天气解读层已删除（纯复述），一句话瘦身为纯结论",
        "v0.5.2: 信号汇总按标的，置于各标的标题下第一行（_signal_line）；全局汇总节已移除",
        "v0.6.0: 一句话=方向+机制+信号清单全部看多/风险+样本提示，与清单完全同源；机制按归属取数(A自身/B代理)",
        "v0.6.0: 同源风险合并(破墙+墙失守否决计1条)；B区自身资金面否决独立成条，不混入代理机制",
        "v0.6.0: 结构汇总加统计范围+逐类明细；主代理标签不参与计数；方向格式统一为带符号分数",
        "v0.6.1: F/H/G归类规则写明(F=四类且|chg|>5%双门槛,H=显著但未达F,G=无期权无显著份额)；明细附份额依据",
        "v0.6.1: B区结构行加自身标签+主代理否决触发说明；A区一句话加近远月GEX矛盾提示；看多旁证/反向措辞",
        "v0.6.2: 开头表述明确反向旁证不计信号；自身标签带代码+归类原因(_fmt_own_label)；术语补F_share_divergence",
        "v0.6.3: AI可读性修复——未去杠杆改未触发否决、次要代理破墙旁证、全到期GEX负明示、AI阅读协议、冷启动硬标记",
        "v0.6.4: 次要代理破墙旁证进信号栏/一句话单列(不计信号)；518880补自身标签G；资金面否决口径区分A/B区",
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
        'v0.5.0: 解读逻辑重构——天气解读层删除(对数据区纯复述)，持续性保留为单行；一句话只给方向+机制+至多一个异常，不复述数字',
        'v0.5.0: 资金分歧降级为显著份额信号的注脚，复用04的±3%噪声阈值，按ret5分反弹/下跌/横盘语境；主力净流出须≥0.3%、两融去杠杆须≥5%才触发，修复对噪声份额误报分歧',
        'v0.5.0: 墙态括号解释走_wall_gloss随状态变化，不再写死钉区间；破墙文案补动词(已跌破/已涨破)，修复已PutWall残缺',
        'v0.5.0: 方向行标注多日综合口径非当日快照；B区原现货动量标签实为方向分，已改名方向',
        'v0.5.0: 机制新增墙失守否决(buffer_vetoed_by_wall_break)，近月破Put墙时牵制降级存疑，与崩溃价口径对齐',
        'v0.5.0: 删除天气层属有意重构，snapshots/baseline_LATEST.json 锚点已同步更新；weather_commentary 保留函数体但不再调用',
        'v0.5.1: 信号汇总只计明确判定(偏强/偏弱/显著份额/破墙/机制放大/存疑)，中性钉区间牵制不计；'
        'B区代理机制未验证不计入本标的信号，只计自身方向与份额；同一标的不同维度各计一条',
        'v0.5.2: 信号汇总改为按标的(_signal_line)，置于各标的标题下第一行；全局今日信号汇总节已移除，'
        '基线锚点同步去掉该节、A/B区锚点加入本标的信号；计数口径与v0.5.1完全一致',
        'v0.6.0: 尊重事实原则——矛盾可存在但须是真实市场分歧，不得技术制造。同源事件(破墙+墙失守否决)合并计1条；'
        'B区一句话机制走_proxy_mech_for(代理加权)与结构标签行同源，自身资金面否决只进信号清单/两融警示',
        'v0.6.0: 结构汇总统计自身标签(含B区G/H)，主代理标签不参与计数；明细表逐类列代码可复核',
        'v0.6.0: 两融余额5日=存量差、偿还/买入=当日流量，窗口不同，加杠杆+净偿还并存非矛盾；已加窗口说明',
        'v0.6.0: 破墙距离用_fmt_wall_dist明示已失守，不用正号距离；方向用_fmt_direction剥离(弱)后缀',
        'v0.6.1: F归类是双门槛(四类白名单 且 |share_chg_5d|>5%)，5%阈值经用户确认不可动；'
        '外部意见曾误判"F应为4"要把159859(+4.92%)/159611(-3.80%)移入F，实为≤5%应归H，已核实拒绝误改',
        'v0.6.1: 汇总明细的份额依据从features_pct_{date}读(share_signal/share_chg_5d在04产出，不在features_today)',
        'v0.6.1: B区自身标签取structure_map[code].label；主代理否决只看主代理状态，次要代理破墙不触发',
        'v0.6.2: 反向旁证(主力净流出/未达否决阈值的两融去杠杆)是注脚不计信号，开头表述须明示以免与"完全同源"字面冲突',
        'v0.6.2: 自身标签用_fmt_own_label带代码+原因(F/H/G)，H区分"四类但≤5%"与"顺势类非背离"，与汇总表逐字对应',
        'v0.6.3: "未去杠杆"是事实错误(主代理可能去杠杆只是未达9%阈值)，改"未触发否决"；未触发否决≠无风险',
        'v0.6.3: 术语表F行绝对值符号|5日变化|的竖线会截断Markdown表格，改"5日变化绝对值>5%"',
        'v0.6.3: 方向口径标签"缺失记偏弱"已过时(03 v0.3.6起_vote缺失记0)，头部改准确描述',
        'v0.6.3: 全到期GEX为负时一句话明示放大风险未计入机制层，不笼统"净额待观察"；999999标"无份额数据"非"信号弱"',
        'v0.6.4: 次要代理破墙旁证须进信号栏/一句话单列(不计信号)——外部意见曾建议改协议抹掉该信息，'
        '违背尊重事实原则被否；真实市场旁证要呈现，只是不计风险计数(_minor_proxy_notes)',
        'v0.6.4: 518880结构行须补自身标签G(商品类)使汇总表可复核；资金面否决口径A区可改判自身机制/B区只进信号清单',
        'v0.6.14(E14): 术语速查表6行(GEX/压波动/放大波动/破PutWall/破CallWall/动量衰减)的样本数与效应值'
        '改读06v当日causal_check结果(_load_causal_stats带日期校验)，不再写死660/0.0197/1.46%/仅3例/r=-0.22；'
        '结果未就绪时退回不带数值的保守文案，保留未验证状态词',
        'v0.6.15(接线1/2/3): A/B区现货行后加形态透传行(_fmt_shape_line，不参与判定)；'
        'A区近/远月行与分位行、B区代理加权行加成交量口径PCR(_vol列，依赖03 v0.4.13/04 v0.2.9)；'
        '资金行后加指数调样窗口标注(_rebalance_note，纯weekday日历推算，6/12月第二个周五后下一交易日起5交易日，'
        '节假日误差可容忍——仅提示份额解读需谨慎，不改判定不计信号)；术语表加PCR_vol/指数调样窗口/形态三条',
        'v0.6.16(接线3修正): 实测现货池原始表(通达信导出)短/中/长期形态是1~14数字编码而非文字描述，'
        '项目内无编码对照表——形态行与术语表改为"形态编码"原样透传，含义以采集源为准，'
        '本系统不猜编码含义不解读(不编造原则)；_fmt_shape_line输出文案同步改',
        'v0.6.17(字典内置化): 机读数据字典_data_dictionary()内置本模块(发布机制不支持新文件，'
        '故不建common模块)；06b经importlib复用_fmt_shape_line自动生效。形态编码官方对照已由'
        '用户提供SHAPE_SHORT官方说明定案(2026-12-01，1倒V型反转…14其它形态)，status=confirmed；'
        '两版第三方解读在7/11/12号冲突已被官方表否定，不得再引用。人读源=项目根数据字典\\两份md，'
        '与机读字典有同步义务，官方口径更新须两处同改。字典只供展示释义，不参与判定；'
        '文案须避开06b禁用词锁(test_b2b_report)',
        'v0.6.18(官方口径核实): 官方文档库(help.tdx.com.cn/book.html)8份文档入库核实——'
        '主力净比旧文案"大单净流入÷成交额"实为主力占比口径，已改官方"主力净额÷自由流通市值×100"'
        '(红宝书20：主力=超大单≥3000手或90万元+大单≥1000手或30万元，按逐笔委托单大小)；'
        '量比改官方"开市后每分钟均量÷过去5日每分钟均量"(红宝书13，原文在期货行情字段表、属通用定义)；'
        '换手补×100与基金场内份额口径注；贝塔补官方函数BETA(N)、N取值官方未说明仍标透传；'
        '形态14名称经官方公式函数文档逐字复核一致、周期见红宝书30。'
        '份额/连涨天/距5日线/总金额单位官方文档未覆盖，维持透传不编造。'
        '同步改AI阅读协议第5条与术语表量比/主力净比两行；人读源新增行情与资金字段官方口径.md',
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




def _fmt_wall_dist(state, dist_put, dist_call):
    """墙距展示（v0.6.0）：破墙时明示"已失守"，不用易误读的正号距离。

    未破墙保持"距PutWall -2.60%"（负号=墙在下方）。
    破PutWall 时正号距离会被读成"还有0.46%安全垫"，改为
    "低于PutWall 0.46%（墙在上方，已失守）"。破CallWall 同理。
    """
    s = str(state or "")
    dp = fmt(dist_put, 2)
    dc = fmt(dist_call, 2)
    if s == "破PutWall":
        try:
            return f"低于PutWall {abs(float(dist_put)):.2f}%（墙在上方，已失守） | 距CallWall {dc}%"
        except (TypeError, ValueError):
            return f"已破PutWall（墙在上方，已失守） | 距CallWall {dc}%"
    if s == "破CallWall":
        try:
            return f"距PutWall {dp}% | 高于CallWall {abs(float(dist_call)):.2f}%（墙在下方，已突破）"
        except (TypeError, ValueError):
            return f"距PutWall {dp}% | 已破CallWall（墙在下方，已突破）"
    return f"距PutWall {dp}% | 距CallWall {dc}%"


def _fmt_own_label(label, r):
    """B区自身标签展示（v0.6.2）：带代码+归类原因，与汇总表逐字对应。

    F=四类背离且|chg|>5%；H=显著但未达F（顺势类，或四类但≤5%）；
    G=无自身期权且无显著份额。把原因写出来，读者不用查规则就知道
    "横盘派发-3.8%为何归H"（属四类但幅度≤5%未达F）。
    """
    lab = str(label or "")
    code_letter = lab.split("_")[0] if lab else ""
    sig = str(r.get("share_signal", "") or "")
    chg = _g(r, "share_chg_5d")
    chg_s = f"{chg:+.1%}" if pd.notna(chg) else "无份额数据"
    _F_WL = ("逆势申购", "获利赎回", "横盘吸筹", "横盘派发")
    if lab == "F_share_divergence":
        reason = f"{sig} {chg_s} >5%，已纳入事件验证"
    elif lab == "H_out_of_scope":
        if sig in _F_WL:
            reason = f"{sig} {chg_s}，属四类但幅度≤5%未达F"
        else:
            reason = f"{sig} {chg_s}，顺势类非背离"
    elif lab == "G_no_option":
        # v0.6.3: 区分"无份额数据"与"有数据但信号弱"，避免指数基准被误纳入横截面
        # v0.6.4: 518880商品类单独标注
        _c = str(r.get("code", ""))
        if _c.startswith("999"):
            reason = "指数基准，无份额数据，不参与信号计数"
        elif _c == "518880":
            reason = "商品类，无权益代理，无≥3%显著份额信号"
        elif sig == "无份额数据" or pd.isna(chg):
            reason = "无自身期权，无份额数据"
        else:
            reason = "无自身期权，无≥3%显著份额信号"
    else:
        reason = _gloss_label(lab)
    if code_letter:
        return f"自身标签 {code_letter}（{reason}）"
    return f"自身标签 {reason}"


def _fmt_direction_score(dscore):
    """方向只呈现投票原始净分（v0.7.0 判断层剥离）。

    v0.6.0 的 _fmt_direction 输出「偏强(+5)」，前半的偏强/偏弱是判定词
    （判定口径 ≥+2 偏强 / ≤−2 偏弱，在 07 与规则层），属判断层产物。
    日报这边只给带符号的净投票分，判定归 06r 解读报告。
    """
    try:
        return f"{int(dscore):+d}"
    except (TypeError, ValueError):
        return "—"


def _fmt_direction(dtag, dscore):
    """方向展示统一为 偏强(+N)/偏弱(-N)/中性(N)（v0.6.0）。

    ⚠ v0.7.0 起日报不再调用本函数——判定词属判断层，已移交 06r。
    函数体保留仅供回归测试与跨层复用，勿在日报渲染中重新接入。
    原实现说明：
    03 的 direction_tag 自带强度后缀（如"偏弱(弱)"），与分数并排时
    读成"偏强又弱"。此处剥离强度后缀，只留方向+带符号分数。
    不改 03 的打分与标签本体，仅改展示。
    """
    base = str(dtag or "").split("(")[0].strip() or "—"
    try:
        n = int(dscore)
        return f"{base}({n:+d})"
    except (TypeError, ValueError):
        return base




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




def interpret_row(r, is_a_zone: bool = True, st=None, structure_map=None) -> str:
    """一句话结论（v0.6.0：方向 + 机制 + 信号清单全部看多/风险 + 样本提示）。

    ⚠ v0.7.0（判断层剥离）：日报已不再调用本函数。用户定案「数据就是数据，
    判断彻底剥离」——本函数产出的是判断（方向结论/机制结论/看多风险计数），
    归属 06r 数据解读报告。函数体保留原因同 weather_commentary：
    预检把「基线函数在新版消失」判为错误（见 CHANGELOG 2026-11-29 记的同类坑），
    且既有回归测试仍直接调用它验证判定口径。**勿在日报渲染中重新接入。**

    设计原则（用户定调）：尊重事实，矛盾可以存在，但必须是真实市场矛盾，
    不能是技术制造的矛盾。因此：
    - 机制结论按归属取数：A区=自身机制，B区=代理加权机制（与结构标签行同源）；
      本标的自身资金面否决不进代理结论，走信号清单/两融警示独立呈现。
    - 看多与风险覆盖信号清单全部条目（与 _collect_signals_for 同源），
      不再"至多一个异常"把看多挤掉；同源风险已在清单侧合并，此处不重复。
    - 分歧注脚仍挂在份额信号后（_capital_divergence_note），算同一条。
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

    # 机制结论：A区自身 / B区代理（各自归属，不混用）
    if is_a_zone:
        if st:
            lab = st.get("mech_regime_label")
            status = str(st.get("mech_state_status", "") or "")
            if lab and not (isinstance(lab, float) and pd.isna(lab)) and \
                    status not in ("disabled", "module_unavailable") and \
                    not status.startswith("error"):
                cn = _MECH_LABEL_CN.get(str(lab), str(lab))
                m = f"机制{cn}"
                if status == "homogeneity_unavailable_provisional":
                    m += "·暂定"
                if status == "buffer_vetoed_by_deleverage":
                    m += "·资金面否决"
                if status == "buffer_vetoed_by_wall_break":
                    m += "·墙失守否决"
                # v0.6.1: 机制层只看近月，近远月GEX符号相反时如实提示内部矛盾，
                # 不强行统一（尊重事实原则）。
                # v0.6.3: 全到期GEX为负时明示放大风险未计入机制层，
                # 不再笼统"净额待观察"（510500全到期-11.5亿是确定负值）。
                _ngex = _g(r, "near_gex")
                _fgex = _g(r, "far_gex")
                _agex = _g(r, "all_gex")
                if pd.notna(_ngex) and pd.notna(_fgex) and _ngex * _fgex < 0:
                    _fw = "放大" if _fgex < 0 else "牵制"
                    if pd.notna(_agex) and _agex < 0:
                        m += f"（近月口径；远月及全到期GEX为负，放大风险未计入机制层）"
                    else:
                        m += f"（近月口径；远月GEX{_fw}，净额待观察）"
                parts.append(m)
    else:
        if str(r.get("proxy_gamma_env", "") if hasattr(r, "get") else "") == "不适用":
            parts.append("商品类（无权益代理，不适用）")
        else:
            pm = _proxy_mech_for(r.get("code", ""), structure_map)
            if pm:
                parts.append(pm)

    # 看多/风险覆盖信号清单全部条目（与清单同源，同源已合并，条数可控）。
    # 不取"各至多一条"——那会漏掉清单里的其他信号（如方向偏弱+份额派发
    # 只显方向），造成一句话与清单不一致。全部呈现保证两处完全对得上。
    bull, risk = _collect_signals_for(r, st)
    if bull:
        _btxt = []
        _has_share_bull = False
        _div_notes = []          # v0.6.11: 反向旁证独立成段，不再贴在份额项尾部
        for s0, b0 in bull:
            t0 = f"{s0}({b0})"
            if "份额" in s0:
                _has_share_bull = True
                _dn = _capital_divergence_note(r, st)
                if _dn:
                    _div_notes.append(_dn)
            _btxt.append(t0)
        # v0.6.1: 份额类看多属旁证（非确认），称"看多旁证"更准确
        _bull_label = "看多旁证：" if _has_share_bull else "看多："
        parts.append(_bull_label + "、".join(_btxt))
        # v0.6.11（同源修复）：旧实现把"；反向：…"直接拼在份额看多项字符串尾部，
        # 若清单里份额项之后还有其它看多项（如 510500 的"近月涨破Call墙"），
        # 拼出来的句子会把该看多项读到"反向："之后——违反"一句话与清单同源"。
        # 现改为独立段落，排在全部看多/风险项之后，位置与归属都明确。
        parts.extend(_div_notes)
    if risk:
        parts.append("风险：" + "、".join(f"{s0}({b0})" for s0, b0 in risk))

    # v0.6.4: B区次要代理破墙旁证单列（不计信号），与信号栏一致，
    # 让只读一句话的 AI 也能看到真实代理旁证，不抹掉信息。
    if not is_a_zone:
        _mn = _minor_proxy_notes(r.get("code", ""), structure_map)
        if _mn:
            parts.append(_mn)

    if r.get("cold_start") if hasattr(r, "get") else False:
        parts.append("样本不足60天（分位别当真）")

    return "；".join(parts) + "。"


def _capital_divergence_note(r, st=None) -> str:
    """显著份额信号的注脚（v0.5.0 重构，不再是独立解读逻辑）。

    ⚠ v0.7.0（判断层剥离）：仅被 interpret_row 调用，随之一并停止被日报使用。
    "份额增但今日主力在撤"这类分歧判断归 06r；日报只并列份额与主力净比两个数值。

    修复 v0.4.20 的三个缺陷：
    1. 无噪声阈值：份额 +0.7%（04 判"无显著信号"）也触发分歧，
       与份额分类自相矛盾。现复用 04 的 ±3% 阈值，且只在
       share_signal 为显著信号时调用。
    2. 语境套错：五天大跌也叫"反弹正被考验"。现按 ret5 分语境：
       反弹/下跌/横盘各用各的措辞。
    3. 触发过敏：主力净流出任意负值（如 -0.03%）就触发。
       现要求净流出 ≥0.3%，或两融去杠杆 ≥5%，才算有效反向信号。

    返回空串表示无分歧。只描述事实，不下"别当托底"这类断言。
    """
    sig = str(r.get("share_signal", "") if hasattr(r, "get") else "")
    if sig in ("", "无份额数据", "无显著信号"):
        return ""
    sc = _g(r, "share_chg_5d")
    if pd.isna(sc) or abs(sc) < 0.03:   # 与 04 SHARE_NOISE_THRESHOLD 同口径
        return ""
    if sc <= 0:
        return ""   # 份额在减时"今日资金撤"是同向确认，不是分歧

    signals = []
    mn = _g(r, "mainnet")
    if pd.notna(mn) and mn <= -0.3:
        signals.append(f"今日主力净流出{abs(mn):.2f}%")
    if st is not None:
        v = st.get("margin_deleverage_5d")
        if v is not None and pd.notna(v) and float(v) <= -0.05:
            signals.append(f"两融余额5日{float(v):+.1%}（杠杆资金在撤）")
    if not signals:
        return ""

    r5 = _g(r, "ret5")
    if pd.notna(r5) and r5 > 0:
        ctx = "反弹中的申购正被考验"
    elif pd.notna(r5) and r5 < 0:
        ctx = "下跌中的承接面临抛压"
    else:
        ctx = "横盘中的吸筹面临抛压"
    # v0.6.1: 用"反向："明确这是与看多相反的证据，保留矛盾不强行统一
    # v0.6.11: 去掉前导分号——本段现由 parts.extend 独立拼接，
    # 外层统一用"；"连接，前导分号会产生"；；"重复。
    return "反向：" + "、".join(signals) + f"（{ctx}）"


def cold_tag(row):
    if row.get("cold_start"):
        return "冷启动(样本%d天)（<60天，分位别当真）" % int(row.get("sample_days", 0))
    return "样本%d天" % int(row.get("sample_days", 0))


def _momentum_phrase(md, ret20, ret5):
    """把 momentum_decay 翻译成**纯位置描述**，不加趋势延续暗示。

    momentum_decay = ret5 - ret20/4，>0 只表示"5日动量强于20日均速"，
    本身不含涨跌方向。

    v0.4.15：按 20 日趋势方向分语境。
    v0.6.13（2026-11-29）：**删除"涨势加速/跌势加速"等延续暗示**。
    06v 检验 C10 判定「反向」且经严格复核：
      整体 r = -0.219（预期正相关）
      按四分位：动量最强组(Q4) 后续5日均值 -4.13%，最弱组(Q1) -2.31%，
      **Q4-Q1 = -1.82pct，即动量越强后续反而越差**
      22 个标的中 20 个为负相关（仅 159516、159865 为正）
    分时段：前半 r=-0.26、后半 r=+0.01，方向不稳定
    剔除极端值后 r=-0.15，方向仍为负
    既然"强势延续"不成立，就不能写"涨势加速"。改为只描述
    「当前动量在均速之上/之下」，把方向判断交还读者。
    """
    if pd.isna(md):
        return "动量数据不足"
    base = "短期动量强于20日均速" if md > 0 else "短期动量弱于20日均速"
    down = pd.notna(ret20) and ret20 < 0
    up = pd.notna(ret20) and ret20 > 0
    if down:
        tail = "（20日趋势向下，5日跌速已放缓）" if md > 0 else "（20日趋势向下，5日跌速在加快）"
    elif up:
        tail = "（20日趋势向上，5日涨速在加快）" if md > 0 else "（20日趋势向上，5日涨速已放缓）"
    else:
        tail = "（20日走平）"
    if pd.notna(ret5) and pd.notna(ret20) and ret20 < 0 and ret5 > 0:
        tail += "，5日已转正属反弹"
    # 明确提示：这只是速度描述，不是方向预测
    return f"{base}{tail}〔仅为速度描述，不预示后续方向：本系统实测动量强组后续反而更弱，见术语表〕"


def _wall_gloss(state) -> str:
    """墙态的括号解释（v0.5.0）：随真实状态变化，不再写死。

    旧版无论钉区间还是破墙都印"夹在两墙之间=钉区间"，
    588000 破PutWall 时解释与状态直接打架。

    v0.6.13（2026-11-29）：清除"下跌/上涨可能加速"的因果断言。
    06v 检验显示——破PutWall后5日收益实测比钉区间高1.46%（方向相反），
    破CallWall 仅3例且全在样本末日、无后续数据。既然驱动力未证实，
    这里只陈述位置，不下加速判断。
    """
    s = str(state or "").strip()
    if s == "钉区间":
        return "夹在两墙之间=箱体震荡"
    if s == "破PutWall":
        return "已跌破下方持仓密集处（「加速下跌」未获本系统实测支持）"
    if s == "破CallWall":
        return "已涨破上方持仓密集处（「加速上涨」尚无样本可验）"
    return "墙数据缺失，先观察"


def _persist_text(r) -> str:
    """持续性单行（v0.5.0）：原天气解读层唯一的增量信息。

    动量（5日 vs 20日均速）+ 量比趋势（今日 vs 前5日）。
    末尾注明与"方向"的口径差异，化解"方向中性但涨势加速"类表面矛盾。
    """
    parts = []
    md = _g(r, "momentum_decay")
    if pd.notna(md):
        parts.append(_momentum_phrase(md, _g(r, "ret20"), _g(r, "ret5")))
    vt = _g(r, "volratio_trend")
    if pd.notna(vt):
        if vt > 1.2:
            parts.append(f"量比趋势{vt:.2f}倍，较前5日放量")
        elif vt < 0.8:
            parts.append(f"量比趋势{vt:.2f}倍，较前5日缩量")
    if not parts:
        return "—"
    return "；".join(parts) + "（动量看5日相对20日的速度变化，与方向的多日综合打分口径不同）"


def weather_commentary(r):
    """已废弃（v0.5.0）：天气解读层从日报移除，本函数不再被调用。

    保留函数体仅为兼容可能的外部引用；其输出是对数据区的复述，
    删除原因见 CHANGELOG"解读逻辑重构"。勿在新代码中使用。
    """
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
        _verb = "跌破" if ns == "破PutWall" else "涨破"
        # v0.6.13：去掉"注意放大"——"破墙会放大波动"是机制假设，
        # 06v C3/C4 均未通过检验（C3 实测方向相反，C4 无后续样本）。
        near.append(f"近月已{_verb}{ns[1:]}（位置事实，后续方向未验证）")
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
        _verb = "跌破" if fs == "破PutWall" else "涨破"
        far.append(f"远月已{_verb}{fs[1:]}")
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


def _data_dictionary():
    """数据字典（机读内部资源，v0.6.17 字典内置化）。

    人读源：项目根 数据字典\\00_总览与获取指引.md 与
    数据字典\\01_通达信现货池字段\\ 下各 md（形态编码.md、行情与资金字段官方口径.md）。
    两处有同步义务：官方口径更新时须同改本函数与 md，不得只改一处。

    纪律：
    - 形态编码 1~14 官方名称已由用户提供 SHAPE_SHORT 官方说明定案
      （2026-12-01，status=confirmed），并经官方《通达信公式-全部函数》
      文档逐字复核一致；names 只存官方对照，不掺第三方解读
      （两版第三方在 7/11/12 号冲突，已被官方表否定）。
    - 现货字段口径以官方文档为准（2026-12-01 核实，原件存
      数据字典\\01_通达信现货池字段\\官方文档\\）：量比见红宝书13、
      主力净比/主力占比见红宝书20、换手见红宝书1与公式函数文档、
      贝塔见公式函数文档 BETA(N)。官方未覆盖的口径明确标注，不编造。
    - 所有文案须避开 06b 禁用词锁（tests/test_b2b_report.py），
      因 06b 经 importlib 复用本模块的形态行函数。
    - 字典只供展示层对照释义，不参与任何判定。
    """
    return {
        "spot_fields": {
            "量比": {"释义": "开市后每分钟平均成交量÷过去5个交易日每分钟平均成交量",
                   "说明": "大=热闹，小=冷清；官方原文见红宝书13期货行情字段表（量比为通用定义）",
                   "来源": "通达信官方文档"},
            "量比趋势": {"释义": "今日量比÷前5日量比均值（不含今日）",
                     "说明": ">1.2=较前5日放量，与量比是两个指标", "来源": "本系统自算"},
            "主力净比": {"释义": "主力净额÷自由流通市值×100；主力=超大单+大单（超大单≥3000手或≥90万元，大单≥1000手或≥30万元，按逐笔委托单大小划分）",
                     "说明": "正=大资金进，负=大资金出；别与主力占比（主力净额÷总金额×100）混淆",
                     "来源": "通达信官方文档（红宝书20）"},
            "换手": {"释义": "当日成交量÷流通股本×100", "说明": "高=交易活跃，低=清淡；基金类另有按场内份额计算的口径",
                   "来源": "通达信官方文档（红宝书1、公式函数文档DYNAINFO(37)）"},
            "贝塔系数": {"释义": "标的N周期收益相对对应大盘指数收益的贝塔系数（官方函数BETA(N)）",
                     "说明": "采集透传，导出列的N取值官方文档未说明，口径以采集源为准",
                     "来源": "通达信官方文档（公式函数文档BETA(N)）"},
            "形态编码": {"释义": "短/中/长期K线走势的数字编码", "说明": "见 shape_codes 条目", "来源": "通达信"},
        },
        "shape_codes": {
            "status": "confirmed",
            "value_range": [1, 14],
            "names": {
                1: "倒V型反转", 2: "V型反转", 3: "W底", 4: "M顶",
                5: "盘整", 6: "盘整后上行", 7: "盘整后下跌", 8: "上升通道",
                9: "下降通道", 10: "拐头下跌", 11: "拐头上升", 12: "上行盘整",
                13: "下跌盘整", 14: "其它形态",
            },
            "periods": {"短": "最近60根K线", "中": "最近120根K线", "长": "最近240~500根K线"},
            "source_func": {"短": "SHAPE_SHORT", "中": "SHAPE_MID", "长": "SHAPE_LONG"},
            "note": ("官方对照已由用户提供SHAPE_SHORT官方说明定案（2026-12-01），"
                     "并经官方《通达信公式-全部函数》文档逐字复核一致；"
                     "周期定义另见红宝书30（短60/中120/长240~500天）；"
                     "仅作展示释义，不参与判定"),
        },
        "computed": {
            "PCR": {"释义": "认沽持仓÷认购持仓", "说明": ">1 偏防守，<1 偏进攻", "来源": "本系统自算（持仓口径）"},
            "PCR_vol": {"释义": "认沽成交量÷认购成交量",
                        "说明": "成交量口径的PCR，与持仓口径PCR并列参考；无成交数据时显示—",
                        "来源": "本系统自算（成交量口径）"},
            "GEX": {"释义": "做市商对冲敞口的符号加权", "说明": "定义性构造，非预测", "来源": "本系统自算"},
            "分位": {"释义": "当前值在历史排第几", "说明": "高=贵，低=便宜；样本<60天冷启动别当真", "来源": "本系统自算"},
        },
    }


def _dict_lookup(field):
    """按字段名查字典释义；未收录返回 None（不猜、不编造）。"""
    d = _data_dictionary()
    for group in ("spot_fields", "computed"):
        hit = d[group].get(str(field).strip())
        if hit is not None:
            return hit
    return None


def _fmt_shape_line(r):
    """接线3：现货形态列展示（shape_s/m/l 为采集透传列，仅参考，不参与判定）。

    NaN/None/空串/"nan" 一律渲染为 "—"，不阻断。
    v0.6.17（字典内置化）：数字编码对照机读字典 _data_dictionary()，
    status=confirmed 时渲染"编码(官方名称)"；未确认则只透传数字并注明
    不作释义。名称只取字典官方对照，不掺第三方解读。
    """
    def _one(key):
        v = r.get(key) if hasattr(r, "get") else None
        if v is None or pd.isna(v):
            return "—"
        s = str(v).strip()
        if s in ("", "nan", "NaN", "None"):
            return "—"
        return s
    vals = [_one("shape_s"), _one("shape_m"), _one("shape_l")]
    sc = _data_dictionary()["shape_codes"]
    names = sc.get("names") or {}
    confirmed = sc["status"] == "confirmed"

    def _render(v):
        if confirmed and v.isdigit():
            nm = names.get(int(v))
            if nm:
                return f"{v}({nm})"
        return v

    if any(v.isdigit() for v in vals):
        if confirmed:
            tail = "（采集源数字编码，含义以采集源为准，字典已对照官方名称，不参与判定）"
        else:
            tail = "（采集源数字编码，含义以采集源为准；字典：官方名称未确认，不作释义；不参与判定）"
    else:
        tail = "（采集源数字编码，含义以采集源为准，不参与判定）"
    return (f"- 形态编码：短{_render(vals[0])}｜中{_render(vals[1])}｜长{_render(vals[2])}"
            f"{tail}")


def _rebalance_note(code, data_date):
    """接线2：指数调样窗口日历标注（仅报告提示，不改任何判定）。

    规则：指数定期调样在每年6月/12月第二个周五后的下一交易日生效，
    窗口=生效日起5个交易日。纯 weekday 推算（无网络、无节假日日历）：
    生效日取第二个周五后的周一，窗口即该周一至周五；节假日误差可容忍，
    因为本标注只提示份额解读需谨慎，不参与信号计数与机制判定。
    无映射标的（行业ETF/指数基准/商品类）返回 None。
    """
    from datetime import timedelta
    _map = {
        "510300": "沪深300", "510050": "上证50", "510500": "中证500",
        "588000": "科创50", "159915": "创业板指",
    }
    name = _map.get(str(code))
    if not name:
        return None
    try:
        d = datetime.strptime(str(data_date)[:8], "%Y%m%d")
    except (ValueError, TypeError):
        return None

    def _second_friday(y, m):
        first = datetime(y, m, 1)
        offset = (4 - first.weekday()) % 7  # 首个周五
        return first + timedelta(days=offset + 7)

    for m in (6, 12):
        fri = _second_friday(d.year, m)
        eff = fri + timedelta(days=3)  # 下一交易日（周一近似）
        if eff <= d <= eff + timedelta(days=4):  # 生效日起5个交易日
            return (f"指数调样窗口：{name}成分调整生效，ETF份额变动可能含机械申赎，"
                    "份额信号解读需谨慎（仅提示，不改判定）")
    return None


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
        # v0.7.0（判断层剥离）：原此处为「本标的信号：看多N｜风险M」判断汇总行
        # （_signal_line），属判断层产物，已移交 06r 数据解读报告。
        # 判断函数与 _signal_line 本体保留但不再被日报调用，理由见 interpret_row 上方说明。
        lines.append(f"- 现价 {fmt(r.get('close'), 4)} | 当日 {fmt(r.get('chg'), 2)}% | 5日 {fmt(r.get('ret5'), 2)}% | 20日 {fmt(r.get('ret20'), 2)}%")
        # 接线3：形态透传列展示（不参与判定）
        lines.append(_fmt_shape_line(r))
        lines.append(f"- 量比 {fmt(r.get('volratio'), 2)}（今天比平时热闹多少） | 主力净比 {fmt(r.get('mainnet'), 2)}%（大资金进还是出） | 方向净分 {_fmt_direction_score(dscore)}（5个现货指标多日投票净分，非当日快照；该净分的判定结论见同日数据解读报告）")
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
        # 接线2：指数调样窗口标注（仅提示，不改判定）
        _rb = _rebalance_note(r.get("code", ""), data_date)
        if _rb:
            lines.append(f"- ⚠ {_rb}")
        lines.append("")
        lines.append("  **近忧（近月）**")
        lines.append(f"- 近月ATM IV {fmt(r.get('near_atm_iv'), 4)}（平值预期波动） | Skew {fmt(r.get('near_skew'), 2)}（防跌险贵多少） | PCR {fmt(r.get('near_pcr'), 2)}（看跌÷看涨） | PCR_vol {fmt(r.get('near_pcr_vol'), 2)}（成交量口径）")
        lines.append(f"- {_fmt_wall_dist(r.get('near_wall_state'), r.get('near_dist_put'), r.get('near_dist_call'))} | {r.get('near_wall_state','—')}（{_wall_gloss(r.get('near_wall_state'))}）")
        lines.append(f"- 近月GEX {fmt(r.get('near_gex'), 0)}（对冲盘，正=压波动） | OI占比 {pct_ratio(r.get('near_oi_share'))}（持仓占比）")
        lines.append("")
        lines.append("  **远虑（远月）**")
        lines.append(f"- 远月ATM IV {fmt(r.get('far_atm_iv'), 4)}（平值预期波动） | Skew {fmt(r.get('far_skew'), 2)}（防跌险贵多少） | PCR {fmt(r.get('far_pcr'), 2)}（看跌÷看涨） | PCR_vol {fmt(r.get('far_pcr_vol'), 2)}（成交量口径）")
        lines.append(f"- {_fmt_wall_dist(r.get('far_wall_state'), r.get('far_dist_put'), r.get('far_dist_call'))} | {r.get('far_wall_state','—')}（{_wall_gloss(r.get('far_wall_state'))}）")
        # v0.4.18: 质量只由持仓决定（03 v0.4.0 起 GEX 不参与），
        # 故加"仅看持仓"限定，避免与下方 GEX 异常警示并排时读者困惑。
        lines.append(f"- 远月GEX {fmt(r.get('far_gex'), 0)}（对冲盘，正=压波动） | OI占比 {pct_ratio(r.get('far_oi_share'))}（持仓占比） | GEX占比 {pct_ratio(r.get('far_gex_share'))}（净额口径，可能失真，异常见下方警示） | 质量 {r.get('far_data_quality','—')}（**仅看持仓厚薄**；GEX 异常另见下方警示，不影响此评级）")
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
            _near_word = "牵制" if _ngex > 0 else "放大"
            _far_word = "放大" if _fgex < 0 else "牵制"
            lines.append(
                f"- ⚠ 近远月GEX符号相反：近月{_near_word}、远月{_far_word}，净额待观察。"
                "GEX占比失去占比含义，仅看绝对值"
                "（仅提示口径异常，**不影响上方质量评级**；机制层目前只看近月）"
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
        lines.append(f"- IV/HV {pct(r.get('iv_hv_ratio_pct'))}（保险费贵不贵，历史排第几） | PCR {pct(r.get('pcr_oi_pct'))} | GEX {pct(r.get('gex_std_pct'))} | PCR_vol近月 {pct(r.get('near_pcr_vol_pct'))} | PCR_vol远月 {pct(r.get('far_pcr_vol_pct'))}（成交量口径）")
        lines.append(f"- 状态：{cold_tag(r)}")
        # v0.6.3: 冷启动硬标记——分位不可用于回归/均值回归，只能趋势/结构/资金
        if r.get("cold_start"):
            lines.append("- ⚠ 冷启动：分位**不可用于分位回归/均值回归**，前瞻只能用趋势/结构/资金")
        lines.append("")
        # v0.5.0: 天气解读层已删除——其 7 行中 6 行是上方数据区的复述。
        # 唯一增量"持续性"（动量+量比趋势）保留为单行。
        lines.append(f"- 持续性：{_persist_text(r)}")
        lines.append("")
        # v0.7.0（判断层剥离）：原此处为「一句话」判断结论（interpret_row，含方向+
        # 机制+看多/风险计数+反向旁证），属判断层产物，已移交 06r 数据解读报告。
        # 原 _st_a 局部变量随之一并移除——下方 _append_structure_line_gloss
        # 自行从 structure_map 取数，不依赖它。
        _append_structure_line_gloss(r, structure_map, lines)
        _append_crash_line(r, crash_map, lines)
        lines.append("")


def build_b_section(df, lines, structure_map=None):
    b = df[df["has_option"] != 1].copy()
    lines.append("## B区：无自身期权的行业/主题/商品ETF 与指数旁证\n")
    lines.append("> 代理传导力为硬编码权重，**主观代理，未验证**，只作宽基环境旁证。")
    lines.append("> 999xxx 为指数观察基准（非ETF）、518880 为商品类（无权益代理），均在本区列示但不参与信号计数。\n")
    if b.empty:
        lines.append("_无数据_\n")
        return
    data_date = str(b["date"].iloc[0]) if "date" in b.columns else ""
    crash_map = _load_crash_price_map(data_date) if data_date else {}
    for _, r in b.iterrows():
        dtag, dscore = _get_direction_tag(r)
        _code = str(r.get("code", ""))
        _cls = ""
        if _code.startswith("999"):
            _cls = "〔指数基准，非ETF〕"
        elif _code == "518880":
            _cls = "〔商品类，无权益代理〕"
        lines.append(f"### {r.get('name','')} ({_code}){_cls}")
        # v0.7.0（判断层剥离）：原此处为「本标的信号：看多N｜风险M」判断汇总行
        # （_signal_line，含次要代理破墙旁证），属判断层产物，已移交 06r。
        lines.append(f"- 现价 {fmt(r.get('close'), 4)} | 当日 {fmt(r.get('chg'), 2)}% | 5日 {fmt(r.get('ret5'), 2)}% | 20日 {fmt(r.get('ret20'), 2)}%")
        # 接线3：形态透传列展示（不参与判定）
        lines.append(_fmt_shape_line(r))
        lines.append(f"- 量比 {fmt(r.get('volratio'), 2)}（今天比平时热闹多少） | 主力净比 {fmt(r.get('mainnet'), 2)}%（大资金进还是出） | 距5日线 {fmt(r.get('ma5dist'), 2)}%")
        lines.append(f"- 方向净分：{_fmt_direction_score(dscore)}（5个现货指标多日投票净分，非当日快照；该净分的判定结论见同日数据解读报告）")
        ss = r.get("share_signal", "") if hasattr(r, "get") else ""
        sc = _g(r, "share_chg_5d")
        if ss and ss not in ("无份额数据", "无显著信号") and pd.notna(sc):
            share_txt = f"5日份额{sc:+.1%}（{ss}）"
        elif ss == "无份额数据" or not ss:
            share_txt = "无份额数据"
        else:
            share_txt = f"5日份额{fmt(sc*100, 2)}%，变化不显著" if pd.notna(sc) else "无显著信号"
        lines.append(f"- 资金：{share_txt}")
        # 接线2：指数调样窗口标注（仅提示，不改判定）
        _rb = _rebalance_note(_code, data_date)
        if _rb:
            lines.append(f"- ⚠ {_rb}")
        # v0.5.0: 当前天气/资金解读是数据区复述，已删除；持续性保留
        lines.append(f"- 持续性：{_persist_text(r)}")
        proxy_n = r.get("proxy_n")
        if pd.notna(proxy_n) and proxy_n > 0:
            lines.append(f"- **代理传导（未验证）**（用大盘期权旁证行业）")
            lines.append(f"  - 权重：{r.get('proxy_weights','—')}")
            lines.append(f"  - Gamma环境：{r.get('proxy_gamma_env','—')}（分{fmt(r.get('proxy_gamma_score'),2)}）（正=压波动，负=放大）")
            lines.append(f"  - Wall状态：{r.get('proxy_wall_state','—')}（分{fmt(r.get('proxy_wall_score'),2)}）（整体钉/偏上/偏下）")
            lines.append(f"  - 加权Skew：{fmt(r.get('proxy_skew'),2)} | 加权PCR：{fmt(r.get('proxy_pcr'),2)} | 加权PCR_vol：{fmt(r.get('proxy_pcr_vol'),2)}（成交量口径）")
            lines.append(f"  - 传导强度：{r.get('proxy_strength','—')} | 方向：{r.get('proxy_direction','—')}")
            lines.append(f"  - 置信度：{r.get('proxy_confidence','—')}")
        elif r.get("proxy_gamma_env") == "不适用":
            lines.append(f"- 代理传导：不适用（商品类无权益代理）")
        else:
            lines.append(f"- 代理传导：无可用代理")
        lines.append("")
        # v0.7.0（判断层剥离）：原此处为「一句话」判断结论（interpret_row），
        # 属判断层产物，已移交 06r 数据解读报告。
        _append_b_structure_line_gloss(r, structure_map, lines)
        _append_b_crash_line(r, crash_map, lines)
        lines.append("")





def _signal_line(r, st=None, structure_map=None):
    """单标的信号汇总行（v0.5.2）：置于该标的标题下第一行。

    格式：本标的信号：看多N｜风险M —— 看多：…；风险：…；旁证：…
    无信号时明示"无明确信号"，不硬凑。次要代理旁证单列不计信号（v0.6.4）。
    """
    bull, risk = _collect_signals_for(r, st)
    head = f"- **本标的信号**：看多 {len(bull)} ｜ 风险 {len(risk)}"
    parts = []
    if bull:
        parts.append("看多：" + "、".join(f"{s}({b})" for s, b in bull))
    if risk:
        parts.append("风险：" + "、".join(f"{s}({b})" for s, b in risk))
    if not parts:
        parts.append("无明确信号（中性/钉区间/变化不显著不计）")
    # v0.6.4: B区次要代理破墙旁证单列（不计信号计数）
    if r.get("has_option") != 1:
        _mn = _minor_proxy_notes(r.get("code", ""), structure_map)
        if _mn:
            parts.append(_mn)
    return head + " —— " + "；".join(parts)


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
    # v0.6.1: 统计范围 + F/H/G 归类规则 + 逐类明细（含份额依据），使数量可复核。
    # 修复"F/H 归类与正文信号对不上"：根因是 F 有双门槛（四类白名单 且 |chg|>5%），
    # 旧说明只写四类没写 5% 阈值，读者拿"逆势申购/横盘派发"对 F 表会对不上。
    lines.append("> **统计范围**：全部 22 个标的的**自身**结构标签，每标的仅计一个主标签，合计=22。"
                 "A区按自身期权结构或显著份额信号取主标签（显著份额信号F/H优先于期权结构）；B区按份额信号判自身标签（F/H/G），一并计入。")
    lines.append("> **主代理标签不参与计数**：B区正文「主代理 XX」是所代理宽基的标签，仅供参考，"
                 "与本标的自身标签是两回事，勿据此核对汇总数量。")
    lines.append("> **B区归类规则（F/H/G）**：")
    lines.append("> - **F_share_divergence**：份额信号属四类背离（逆势申购/获利赎回/横盘吸筹/横盘派发）**且 |5日变化|>5%**（双门槛，缺一不进F）；")
    lines.append("> - **H_out_of_scope**：有显著份额信号（|5日变化|≥3%）但未达 F——要么属顺势类（加仓/减仓，非背离），要么属四类但幅度≤5%；")
    lines.append("> - **G_no_option**：无自身期权且无≥3%显著份额信号（数据天然缺失，非无信号）。")
    lines.append("> 故「逆势申购/横盘派发」不一定进 F：幅度≤5% 时归 H。下表附份额依据可逐条核对。")
    lines.append("")
    # 载入份额信号与幅度，供明细表标注依据
    _share_map = {}
    _pct_file = PROJECT_ROOT / "data" / "features" / f"features_pct_{data_date}.parquet"
    if _pct_file.exists():
        try:
            _pdf = pd.read_parquet(_pct_file)
            _pdf = _pdf[_pdf["date"] == data_date]
            for _, _pr in _pdf.iterrows():
                _share_map[str(_pr.get("code", ""))] = (
                    str(_pr.get("share_signal", "") or ""), _pr.get("share_chg_5d"))
        except Exception:
            pass
    lines.append("**逐类明细（可复核，B区附份额依据）**\n")
    lines.append("| 标签 | 数量 | 标的（份额信号/5日变化） |")
    lines.append("|---|---|---|")
    for k in order:
        if k not in counts:
            continue
        _rows = df[df["structure_label"] == k]
        _cells = []
        for _, _r in _rows.iterrows():
            _c = str(_r["code"])
            if k in ("F_share_divergence", "H_out_of_scope", "G_no_option") and _c in _share_map:
                _sig, _chg = _share_map[_c]
                _chg_s = f"{float(_chg):+.1%}" if pd.notna(_chg) else "无份额"
                _cells.append(f"{_c}({_sig}/{_chg_s})")
            else:
                _cells.append(_c)
        lines.append(f"| {k} | {len(_rows)} | {', '.join(_cells)} |")
    lines.append("")
    lines.append("> **标签语义**：C_noise=真无信号或流动性差；G_no_option=无自身期权(数据缺失，非无信号)；"
                 "H_out_of_scope=有显著份额信号但不在事件验证范围(主动排除，非无信号)。三者不可混读。")
    lines.append("> **注**：G_no_option 中的 999999(指数基准)、518880(商品类)仅作旁证，不计入信号统计，但计入结构标签总数。")
    lines.append("> **⚠ 样本口径**：本表 F_share_divergence 只收四类背离信号且变化绝对值>5%；"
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
        # v0.2.4：06v 多混杂回归判该因果为 D（p=0.688，控制后消失），
        # 故不再写「杠杆在撤→压制价格」，改为纯并列事实。
        out += ("⚠资金面与结构背离(期权结构偏牵制、融资余额5日大幅下降；"
                "「去杠杆会压制价格」未通过混杂控制，仅作事实并列)")
    if status == "buffer_vetoed_by_wall_break":
        out += "⚠墙失守否决(已破Put墙，箱体前提不成立)"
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
    # v0.6.0: 时间窗口说明。余额5日是存量差、偿还/买入是当日流量比，
    # 窗口不同，"加杠杆+净偿还"并存是真实市场现象而非数据矛盾。
    out += "（余额5日=存量变化，偿还/买入=当日流量，窗口不同；份额为申赎5日、主力净比为当日，口径各异）"
    return out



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
        out += "⚠资金面与结构背离(未验证)"
    if status == "buffer_vetoed_by_wall_break":
        out += "⚠墙失守否决"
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
        # v0.6.4: 补自身标签G，使汇总表G行的518880可从正文逐条核对
        _own_st = structure_map.get(code) or {}
        _own_label = str(_own_st.get("label", "") or "")
        _own_txt = f"{_fmt_own_label(_own_label, r)} | " if _own_label else ""
        lines.append("- **结构标签（05b，代理）**：" + _own_txt + "代理不适用（商品类无权益代理）")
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
    main_st = items_sorted[0][2]
    total_w = sum(w for w, _, _ in items) or 1.0
    detail = " ".join(f"{pc}({(w/total_w):.0%})" for w, pc, _ in items)
    # v0.6.2: 自身标签带代码+归类原因，与汇总表逐字对应可复核
    _own_st = structure_map.get(code) or {}
    _own_label = str(_own_st.get("label", "") or "")
    _own_txt = f"{_fmt_own_label(_own_label, r)} | " if _own_label else ""
    # v0.6.3: 主代理否决触发说明。措辞修正：原"未去杠杆"是事实错误——
    # 主代理可能在去杠杆只是未达9%否决阈值，不能写成"未去杠杆"误导资金面判断。
    _main_status = str(main_st.get("mech_state_status", "") or "")
    if _main_status == "buffer_vetoed_by_wall_break":
        _veto_txt = f" | 主代理{main_proxy}破墙→触发墙失守否决"
    elif _main_status == "buffer_vetoed_by_deleverage":
        _veto_txt = f" | 主代理{main_proxy}去杠杆达阈值→触发资金面否决"
    else:
        _veto_txt = (f" | 主代理{main_proxy}未触发否决"
                     f"（**破PutWall**／去杠杆均未达阈值；破CallWall属看多信号，不触发否决）")
    # v0.6.3: 次要代理破墙/否决提示——不触发本标的否决，但作前瞻旁证单列，
    # 避免只看主代理结论而漏掉代理环境的偏下方破位。
    _minor_notes = []
    for _w, _pc, _st in items_sorted[1:]:
        _s = str(_st.get("mech_state_status", "") or "")
        if _s == "buffer_vetoed_by_wall_break":
            _minor_notes.append(f"{_pc}破墙")
        elif _s == "buffer_vetoed_by_deleverage":
            _minor_notes.append(f"{_pc}去杠杆达阈值")
    if _minor_notes:
        _veto_txt += f" | 次要代理{'、'.join(_minor_notes)}（仅旁证，不触发否决）"
    lines.append(
        "- **结构标签（05b，代理）**：" + _own_txt + "主代理 " + _gloss_label(main_label) + "（" + str(main_proxy) + "）"
        + " | 加权近月IV " + _gloss_iv_chg(_weighted("near_atm_iv_chg_1d"), "近月")
        + " | 加权远月IV " + _gloss_iv_chg(_weighted("far_atm_iv_chg_1d"), "远月")
        + " | 加权期限 " + _gloss_term_chg(_weighted("term_slope_iv_chg_1d"))
        + " | 加权近月Skew " + _gloss_skew_chg(_weighted("near_skew_chg_1d"))
        + " | 加权远月OI " + _gloss_oi_chg(_weighted("far_oi_chg_1d"))
        + " | 代理权重 " + detail
        + _veto_txt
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


def _load_causal_stats(data_date):
    """读 06v 当日因果检验结果，提取术语速查表要用的数字（E14）。

    日期校验：payload['data_date'] 须等于 data_date（双方去连字符比较），
    不符/缺失/读取失败一律返回 None——术语表退回不带数值的保守文案，
    绝不拿旧日期的数字冒充当日结论（与 06r get_causal_payload 同口径）。
    """
    import json as _j
    import re as _re
    try:
        cand = sorted((PROJECT_ROOT / "data" / "validation").glob("causal_check_*.json"))
        if not cand:
            return None
        payload = _j.loads(cand[-1].read_text(encoding="utf-8"))
        pd_date = str(payload.get("data_date", "")).replace("-", "")
        if pd_date != str(data_date).replace("-", ""):
            return None
        by_id = {r.get("id"): r for r in payload.get("results", [])}
        c1, c3, c4 = by_id.get("C1"), by_id.get("C3"), by_id.get("C4")
        c10 = by_id.get("C10")
        if not (c1 and c3 and c4 and c10):
            return None
        means = None
        mm = _re.search(r"([+-]?\d+\.\d+)\s*vs\s*([+-]?\d+\.\d+)", str(c1.get("note", "")))
        if mm:
            means = (float(mm.group(1)), float(mm.group(2)))
        return {
            "c1_need": c1.get("n_needed"),
            "c1_n1": int(c1.get("n1") or 0),
            "c1_n2": int(c1.get("n2") or 0),
            "c1_means": means,
            "c3_effect": c3.get("effect"),
            "c3_n1": int(c3.get("n1") or 0),
            "c4_n1": int(c4.get("n1") or 0),
            "c10_r": c10.get("effect"),
            "c10_n": int(c10.get("n") or 0),
        }
    except Exception:
        return None

def _causal_glossary_lines(cs):
    """术语速查表中依赖 06v 数字的 6 行（E14：按当日数据生成）。

    cs 为 _load_causal_stats 的返回值；None 时输出不带数值的保守文案，
    保留「未验证」等状态词。返回顺序固定：
    GEX / 压波动 / 放大波动 / 破PutWall / 破CallWall / 动量衰减。
    """
    if cs is None:
        return [
            "| GEX | 做市商对冲盘（按持仓量推断，非交易所披露） | 正=对冲方向偏卖方，负=偏买方。**「正GEX压波动」是机制假设，本系统未验证**（当日因果检验未就绪） |",
            "| 压波动 | 正Gamma时做市商对冲方向与价格变动相反 | **未验证**。当日因果检验未就绪，暂无最新效应值 |",
            "| 放大波动 | 负Gamma时做市商对冲方向与价格变动同向 | **未验证**。当日因果检验未就绪，暂无最新样本数 |",
            "| 破PutWall | 价格跌破下沿 | 历史自测方向曾与常识相反；当日因果检验未就绪，**「必然加速下跌」未被证实** |",
            "| 破CallWall | 价格涨破上沿 | 位置已在上方。**「上涨加速」无样本可验**（当日因果检验未就绪） |",
            "| 动量衰减 | 5日涨幅−20日涨幅÷4 | 正=短期强于20日均速；跌势中为正意味着跌势放缓，不是加速。⚠**「强势延续」方向存疑**：当日因果检验未就绪 |",
        ]
    need = cs["c1_need"]
    need_txt = f"{float(need):.0f}" if need is not None and need != float("inf") else "—"
    if cs["c1_means"]:
        m_pos, m_neg = cs["c1_means"]
        vol_txt = (f"自测：正GEX后5日波动{m_pos:.4f} vs 负GEX {m_neg:.4f}，"
                   "差异小于可检测水平，看不出压制")
    else:
        vol_txt = "自测差异小于可检测水平，看不出压制"
    eff3 = cs["c3_effect"]
    if eff3 is not None and float(eff3) > 0:
        put_txt = (f"**实测方向与常识相反**：破墙后5日收益比钉区间高{float(eff3) * 100:.2f}%"
                   f"（n={cs['c3_n1']}），虽未达可检测水平，但不能说「必然加速下跌」")
    elif eff3 is not None:
        put_txt = (f"自测：破墙后5日收益比钉区间低{abs(float(eff3)) * 100:.2f}%"
                   f"（n={cs['c3_n1']}），方向与常识一致但未达可检测水平，不能说「必然加速下跌」")
    else:
        put_txt = "当日检验待数据，**「必然加速下跌」未被证实**"
    r10 = cs["c10_r"]
    if r10 is not None and float(r10) < 0:
        mom_txt = (f"⚠**「强势延续」方向存疑**：自测 r={float(r10):.2f}（n={cs['c10_n']}），"
                   "动能越强后续5日反而越差")
    elif r10 is not None:
        mom_txt = (f"自测 r={float(r10):.2f}（n={cs['c10_n']}），"
                   "「强势延续」未获统计支持，仍不作方向依据")
    else:
        mom_txt = "⚠**「强势延续」方向存疑**：当日检验待数据"
    return [
        f"| GEX | 做市商对冲盘（按持仓量推断，非交易所披露） | 正=对冲方向偏卖方，负=偏买方。**「正GEX压波动」是机制假设，本系统未验证**[C1：需每组{need_txt}样本，现有{cs['c1_n2']}] |",
        f"| 压波动 | 正Gamma时做市商对冲方向与价格变动相反 | **未验证**。{vol_txt} |",
        f"| 放大波动 | 负Gamma时做市商对冲方向与价格变动同向 | **未验证**。自测同样看不出放大；且负GEX样本仅{cs['c1_n2']}个，几乎无法检验 |",
        f"| 破PutWall | 价格跌破下沿 | {put_txt} |",
        f"| 破CallWall | 价格涨破上沿 | 位置已在上方。**「上涨加速」无样本可验**（仅{cs['c4_n1']}例且均在样本末日，尚无后续数据） |",
        f"| 动量衰减 | 5日涨幅−20日涨幅÷4 | 正=短期强于20日均速；跌势中为正意味着跌势放缓，不是加速。{mom_txt} |",
    ]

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
    _now = datetime.now()
    _cross = _now.strftime("%Y%m%d") != str(data_date)
    lines.append(f"- 生成时间：{_now:%Y-%m-%d %H:%M:%S}"
                 + ("（**跨日生成**：标题日期=最新完整数据日，非运行日；当日数据导出后重跑即更新）"
                    if _cross else "（跑脚本的时间，可能晚于数据日期）"))
    lines.append(f"- 标的：{n_total} | 冷启动：{n_cold}/{n_total} | 样本最多：{sample_max}天")
    lines.append(f"- 方向口径：{'v2（缺失/0 记中性）' if USE_DIRECTION_V2 else '多日投票（持平记0；缺失弃权不计票，按有效票计分；**存在弃权时**该标的会标注「有效票 N/5」，5 项齐全则不标注）'}")
    lines.append(f"- 术语风格：{_TERM_STYLE}")
    lines.append("")
    lines.append("> 免责声明：本报告为观察清单，不构成交易信号。")
    lines.append("> A区：近忧=近月结构，远虑=远月结构，伏笔=近远月背离。")
    lines.append("> B区：无自身期权，现货描述+持续性为主，另附未验证的代理结构/代理机制/代理崩溃价，前瞻勿跳过代理数据。")
    # v0.7.0（判断层剥离）：原此处 3 行说明「一句话」「本标的信号」的读法与
    # 机制归属判定规则，均为判断层产物说明，已随判断内容一并移交 06r。
    lines.append("> **本报告只呈现数据，不含判断**。方向/机制/看多风险计数等判断层"
                 "内容见同日「数据解读报告」（06r，内部自用）。\n")
    # v0.6.3: AI 阅读协议——供自动化行情/前瞻分析遵循，消除表述误读
    # v0.7.0（判断层剥离）：原 9 条中第1/2/7/8/9 条为判断读法（先读信号再读
    # 一句话、否决标签优先级、次要代理旁证进风险栏、反向旁证计数、未触发否决
    # ≠无风险），已移交 06r；此处只留数据口径类条目。
    lines.append("## AI 阅读协议\n")
    lines.append("1. 放大/牵制分是**相对评分非概率**，1.00 不等于确定压波动，勿高估震荡确定性。")
    lines.append("2. 代理机制来自代理权重加权推算，与本标的自身两融/资金面是**两个不同来源的数据**，不可互换。")
    lines.append("3. 近月/远月/全到期 GEX 是**三个不同到期范围的独立数值**；机制层数值只取近月。")
    lines.append("4. 冷启动样本<60天，分位**不可用于分位回归/均值回归**，只能用趋势/结构/资金。")
    lines.append("5. 量比（开市后每分钟均量÷过去5日每分钟均量，官方口径）与量比趋势（今日量比÷前5日量比均值）是两个指标，数值不可互推。")
    lines.append("6. 缺失以「—」标注，未填充、未反推；估算值均显式标明。\n")
    lines.append("---\n")

    # v0.6.6: 利率口径说明（两标签 + 抓取源 + 交叉验证源 + 真实性百分比）。
    # 只读标注，不改 pricing.risk_free_rate；抓取失败降级不阻断。
    try:
        from common.risk_free import (get_rate_state, format_rate_note,
                                      authenticity_summary)
        lines.extend(format_rate_note(get_rate_state(str(data_date)),
                                      authenticity_summary()))
        lines.append("---\n")
    except Exception as e:
        lines.append(f"## 利率口径说明\n\n- 利率状态未能获取（{type(e).__name__}），"
                     "本报告沿用配置中的定价参数。\n")
        lines.append("---\n")

    # v0.6.7: 统一数据说明（估算/缺失/披露时点），对外日报必备。
    try:
        from common.data_note import build_data_note
        lines.extend(build_data_note(str(data_date)))
        lines.append("---\n")
    except Exception as e:
        lines.append(f"## 数据说明\n\n- 未能生成（{type(e).__name__}）。\n")
        lines.append("---\n")

    structure_map = _load_structure_map(data_date)
    # v0.5.2: 信号汇总改为按标的，置于各标的标题下第一行（_signal_line），
    # 不再在日报开头做全局汇总。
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
    # 接线1/2/3：成交量PCR、指数调样窗口、形态三条术语
    lines.append("| PCR_vol | 看跌成交量÷看涨成交量 | 成交量口径的PCR，与持仓口径PCR并列参考；无成交数据时显示— |")
    lines.append("| 指数调样窗口 | 6月/12月第二个周五后的下一交易日起5个交易日 | 窗口内ETF份额变动可能含机械申赎，份额信号解读需谨慎；仅提示，不改判定 |")
    # v0.6.17（字典内置化）：形态两条术语改由机读字典 _data_dictionary() 生成，
    # 官方对照（用户提供 SHAPE_SHORT 官方说明，2026-12-01）确认后自动出名称。
    _sc = _data_dictionary()["shape_codes"]
    if _sc["status"] == "confirmed" and _sc.get("names"):
        _pairs = "、".join(f"{k}={_sc['names'][k]}" for k in sorted(_sc["names"]))
        lines.append("| 形态编码 短/中/长 | 采集源（通达信）的短中长期形态数字编码，已对照内置字典官方名称 | 短=最近60根K线、中=120根、长=240~500根；仅展示释义，不参与任何判定 |")
        lines.append(f"| 形态编码官方对照 | {_pairs} | 官方来源：SHAPE_SHORT函数说明（用户提供，2026-12-01）；14=其它形态即无法归类 |")
    else:
        lines.append("| 形态编码 短/中/长 | 采集源（通达信）的短中长期形态数字编码 | 编码透传展示，含义以采集源为准，官方名称未确认前不作释义、不参与任何判定 |")
    # v0.6.14（E14）：以下 6 行术语的样本数/效应值改读 06v 当日结果，不再写死
    _cs = _load_causal_stats(data_date)
    _gl = _causal_glossary_lines(_cs)
    lines.append(_gl[0])
    lines.append(_gl[1])
    lines.append(_gl[2])
    lines.append("| PutWall | 下方持仓最集中的行权价 | 下方持仓密集处，**不是价格支撑位**——「跌破就加速跌」是假设，本系统实测未支持 |")
    lines.append("| CallWall | 上方持仓最集中的行权价 | 上方持仓密集处，**不是价格阻力位**——「突破就加速涨」是假设，本系统尚无可验证样本 |")
    lines.append("| 钉区间 | 价格夹在两墙之间 | 箱体震荡，等突破 |")
    lines.append(_gl[3])
    lines.append(_gl[4])
    lines.append("| 期限差 | 近月减远月 | 正=近月更紧，负=远月更紧 |")
    lines.append("| 分位 | 当前值在历史排第几 | 高=贵，低=便宜 |")
    lines.append("| 冷启动 | 样本<60天 | 分位别当真，只看趋势 |")
    lines.append("| 量比 | 开市后每分钟平均成交量÷过去5个交易日每分钟平均成交量 | 大=热闹，小=冷清；官方口径（红宝书13） |")
    lines.append("| 量比趋势 | 今日量比÷前5日量比均值（不含今日） | >1.2=较前5日放量，与上面的量比是两个指标 |")
    lines.append(_gl[5])
    lines.append("| 远月 | 次月合约（不是最远月） | 末月持仓常不足2%，另列末月备查 |")
    lines.append("| 主力净比 | 主力净额÷自由流通市值×100（主力=超大单+大单） | 正=大资金进，负=大资金出；官方口径（红宝书20），别与主力占比（净额÷总金额×100）混淆 |")
    lines.append("| 方向分 | 5个现货指标多日综合投票 | -1~+1=中性，≤-2=偏弱，≥+2=偏强；看多日水平，与当日涨跌、动量速度是不同口径，可并存不矛盾 |")
    lines.append("| 代理传导 | 用大盘期权旁证行业 | 未验证，只作旁证 |")
    # v0.4.20: 机制状态五态 + 两融术语（原先只有正文标注、速查表未收录）
    lines.append("| 机制 牵制 | 各通道GEX符号加权后偏正（**定义性构造，非预测**） | 只说明期权面符号偏正，**「震荡概率高」未验证**；也不代表资金面在托 |")
    lines.append("| 机制 放大 | 各通道GEX符号加权后偏负（**定义性构造，非预测**） | 只说明期权面符号偏负，**「涨跌加速」未验证** |")
    lines.append("| 机制 疑似共振 | 多个通道同时偏放大 | ⚠暂定：同质化数据未足，不是完整共振结论 |")
    lines.append("| 机制 中性 | 两边都不明显 | 没有明确的结构偏向 |")
    lines.append("| 机制 牵制存疑 | 期权结构说压波动，但杠杆资金在撤 | 两股力量相反，别把牵制当安全垫；评分未改，只是标签降级 |")
    lines.append("| ⚠资金面与结构背离 | 去杠杆压力≥0.60 时把牵制改判存疑 | 即余额5日跌幅≥9%；与\"快速去杠杆\"的10%是两个阈值。**这是「结构说压波动、杠杆在撤」的事实并列，不是「杠杆会压制价格」的因果**——06v 多混杂回归判该因果 D 级（p=0.69，控制大盘等变量后消失）。**仅A区自身机制改判**；B区本标的资金面背离独立列示于信号清单，不改判代理机制 |")
    lines.append("| ⚠墙失守否决 | 近月已破Put墙时把牵制改判存疑 | 墙失守后箱体前提不成立。**A区**自身破墙即触发；**B区**仅主代理破墙才触发，次要代理破墙不否决 |")
    lines.append("| ⚠口径不全 | 牵制评分有分量缺失 | 剩余分量被重新归一，分数偏高，读时要打折 |")
    lines.append("| 放大/牵制分 | 机制相对评分（0~1） | **是评分不是概率**，牵制1.00≠确定压波动，只表示结构偏向最强，勿当确定性 |")
    lines.append("| 否决优先 | 有存疑/否决标签时的读法 | 机制结论以否决后标签为准，不取牵制数值；否决=箱体前提不成立或资金面反向 |")
    lines.append("| 两融 余额5日 | 融资余额较5个交易日的变化 | 负=去杠杆（借钱买的在撤），≤−10%标快速去杠杆 |")
    lines.append("| 偿还/买入 | 当日融资偿还额÷买入额 | >1=净偿还（还的比借的多）；深市无偿还额故不显示 |")
    lines.append("| 余额/估算市值 | 融资余额÷(份额×收盘价) | 杠杆水位参考；分母是估算值非交易所口径，不进评分 |")
    lines.append("| 去杠杆 ≠ 强平 | 偿还额里混了主动还款 | 分不清被动强平；真强平判据(维持担保比例)已停止披露 |")
    lines.append("| 两融(本标的) | 行业ETF自身的真实两融数据 | 不是代理推得的，与同行代理机制值是两个口径 |")
    # v0.6.10（2026-11-29）：修正术语表与实现不符。
    # 实测 510300：现价4.1620、PutWall3.9000、次级3.8000、崩溃价=min(3.90,3.80)×0.99=3.7620。
    # 「安全垫9.6%」=(4.1620-3.7620)/4.1620，基准是**崩溃价**，不是PutWall（距PutWall为6.30%）。
    # 旧文写"现价距PutWall的缓冲幅度"，与实现不符。
    # 另：价位次序为 PutWall(3.90) → 次级(3.80) → 崩溃价(3.762=次级×0.99)，
    # 旧文"次级=崩溃价失守后的再下一道参考"把顺序写反了。
    lines.append("| 崩溃价 | min(PutWall,次级)×0.99，最终防线参考价 | 破墙后观察的下一道防线，不是买入价；因取 min×0.99，数值恒低于次级 |")
    lines.append("| 安全垫 | 现价距**崩溃价**的缓冲幅度（非距PutWall） | 客观缓冲距离。⚠分级 >5%=安全、2%~5%=关注、≤2%=危险，**三个阈值均为经验设定、未经验证**——「缓冲越大越抗跌」的因果本系统未证实；破PutWall后不称安全垫，改称距下一档 |")
    lines.append("| 次级 | PutWall下方第二档支撑（持仓≥首档30%的首个价位） | 价位次序：PutWall → 次级 → 崩溃价(=次级×0.99，再留1%缓冲) |")
    lines.append("| 质量 high/low | 远月持仓厚薄评级 | 仅看持仓，GEX异常不影响此评级；low时远虑别当真 |")
    lines.append("| 流动性 96% 高 | 有成交持仓的合约占比 | 越高指标越可信，低则可能被报价噪音污染 |")
    lines.append("| 机械对冲 | 持仓集中在整数关口 | 更像做市商/结构化产品对冲，不是方向性观点 |")
    lines.append("| F_share_divergence | 份额背离，四类背离信号且5日变化绝对值>5% | 已纳入事件验证；双门槛缺一不进F |")
    lines.append("| 信号在验证范围外(H_out_of_scope) | 有显著份额变化(≥3%)但不纳入事件验证 | 顺势类非背离，或四类但幅度≤5%未达F；主动排除，非无信号 |")
    lines.append("| G_no_option | 无自身期权且无≥3%显著份额信号 | 数据缺失，非无信号；含指数基准(999xxx)/商品类(518880)等无自身期权或无可比份额数据的标的 |")
    lines.append("| 主代理 | B区权重最大的代理宽基 | 其标签仅供参考，不参与结构汇总计数 |")
    lines.append("| 代理权重 | 各宽基代理的加权占比 | 硬编码主观权重，未验证 |")
    lines.append("| 代理置信度低 | 多代理加权的间接传导 | 只作旁证，不是本标的自身的期权观测数据 |")
    lines.append("| 伏笔 | 近远月结构背离 | 近月忽视的风险或远期在防的信号 |")
    lines.append("| 期限差 IV/Skew/PCR/GEX | 近月减远月的各指标差 | 正=近月更紧，负=远月更紧 |")
    lines.append("| GEX占比 | 某到期GEX÷全到期GEX净额 | 分母是净额非绝对值之和，符号相反时会超100%失真，别据它判厚薄 |")
    # v0.7.0（判断层剥离）：原「本标的信号」术语行随判断层一并移交 06r。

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

