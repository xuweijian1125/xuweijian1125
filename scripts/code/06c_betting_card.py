# -*- coding: utf-8 -*-
"""06c_betting_card.py

职责：生成「期权押注解读卡」HTML（单文件、自带样式），落到日报目录。

由来：原为工作区原型 `工作区/原型_风险态度解读卡.py`，一键运行看不到它
（不在 code/ ⇒ 不进 releases/<版本>/code/），故 20261223 那张卡此后不再刷新。
本脚本把原型正式化并入日链（批5，2026-12-25）。

★正式化只改工程性缺陷，渲染口径与参数一律沿用原型，不做任何口径改动：
  1. 项目根改 OPTION_PROJECT_ROOT 优先——原型用 `__file__.parents[1]`，
     进 releases/<版本>/code/ 后会解析成版本目录（无 data/），与
     「06r --output-dir 沙箱写穿真实日报」同源的一类路径坑；
  2. 输出改日报目录（阅读类交付产物一律放「日报」，工作区被 gitignore）；
  3. 全链 fail-soft——缺依赖不再 SystemExit。run_all.run_one_date 见
     returncode != 0 会 break 整条链，日报都出不来，故任何异常只打印
     [跳过] 并 return 0；
  4. 接 --date（run_all 对每个脚本都传，不接就 argparse 报错断链）；
  5. 脚注里写死的样本天数与行业指数只数改为动态实测值——原型写死
     「33 个交易日」「14 只行业指数」，数据刷新后即为事实漂移。

口径（沿用原型，逐字未改）：
- 组主＝有期权映射的宽基指数基金；成员＝行业指数基金。
- 归组依据＝实测成分股重叠覆盖率：行业指数成分股中有多少比例落在该宽基
  指数成分股内。达到门槛的行业基金挂入对应宽基组；覆盖率最高者标「主关联」，
  其余标「次关联」。宽基彼此的重叠不是分组依据（仅在脚注说明）。
- 下跌恐慌押注 = 近月虚值认沽隐含波动率（市场为下跌保护付的价）→ 绿色系
- 上涨押注     = 近月虚值认购隐含波动率（市场为上涨敞口付的价）→ 红色系
- 三态箭头：变贵=↑、变便宜=↓、|相对变化|<=死区=不上不下（无箭头、白字）
- 现货现价与份额变化：涨=红+↑、跌=绿+↓、平=白+无箭头（A股红涨绿跌）
- 显示层不使用英文缩写，指标名一律中文；标的名称沿用数据源原文

合规边界（与 06/06b/06r 同族红线）：
- 只呈现风险定价痕迹，回答「市场为哪些风险付了多少钱、比昨日贵还是便宜」；
- **不回答涨跌方向、不含买卖建议、不做价格预测**；
- 不含任何因果检验编号／样本需求／效应值口径（该能力线已整体移除）。

★命名 06c_ 会被 run_all.discover_scripts 的 glob "[0-9][0-9]*_*.py"
  自动纳入日链，排在 06b 之后、06r 之前；此时 03 已写完 features_history。
  刻意**不进** run_backfill.SCRIPT_ORDER：补跑是回放历史日期，而本卡的价值
  在「今日 vs 昨日」的对照读数，回放无意义，且该清单被
  tests/test_backfill.py、test_mechanism_integration.py（len==10）、
  test_p3_data_chain.py（06 家族恰三项）三处锁死，加进去即三处误报。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import warnings
from pathlib import Path
from typing import List, Optional, Tuple

import pandas as pd

SCRIPT_VERSION = "0.1.12"

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common.paths import get_latest_reports_dir, get_reports_dir  # noqa: E402
from collections import Counter

warnings.filterwarnings("ignore")

# 项目根：env 优先（run_active.py 会设 OPTION_PROJECT_ROOT=scripts/），
# 无 env 时按 __file__ 推导。切勿只用 __file__——发布副本会指错根。
_ROOT_ENV = os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_ROOT_ENV) if _ROOT_ENV else SCRIPT_DIR.parent

# ---- 可调参数（沿用原型原值，未做任何调整）----
DEAD_ZONE = 0.01      # 「不上不下」死区：相对变化 <=1% 视为持平
SHARE_DEAD = 0.005    # 份额死区：0.5%
MIN_COV = 0.05        # 归组门槛：行业成分被该宽基覆盖 >=5% 才列入该组

# ---- 数据文件 ----
FEATURES_REL = ("data", "features", "features_history.parquet")
# 实测重叠数据：数据资产归一口径下正址在 data/index_weights/；
# 保留工作区旧址兜底，迁移前后都能跑（旧址被 .gitignore 排除，属草稿区）。
OVERLAP_CANDIDATES: List[Tuple[str, ...]] = [
    ("data", "index_weights", "宽基行业重叠_实测.json"),
    ("工作区", "宽基行业重叠_实测.json"),
]
META_JSON = PROJECT_ROOT / "data" / "index_weights" / "industry" / "_fetch_meta.json"

OUT_NAME_TPL = "期权押注解读卡_{date}.html"

# 宽基指数基金 → 指数代码（成分股数据在场，可实测重叠）
BROAD_INDEX = {
    "510050": "000016",   # 上证50指数基金   → 上证50指数
    "510300": "000300",   # 沪深300指数基金  → 沪深300指数
    "510500": "000905",   # 中证500指数基金  → 中证500指数
    "588000": "000688",   # 科创50指数基金   → 科创50指数
    "159915": "399006",   # 创业板指数基金   → 创业板指数
    "159901": "399330",   # 深证100指数基金  → 深证100指数（国证体系）
}

# 宽基指数代码 → 中文指数名（权威名称，非猜测）
BROAD_INDEX_NAME = {
    "000016": "上证50指数",
    "000300": "沪深300指数",
    "000905": "中证500指数",
    "000688": "科创50指数",
    "399006": "创业板指数",
    "399330": "深证100指数",
}

# ============ MODULE_INFO（update_map.py 读取，勿删）============
MODULE_INFO = {
    "name": "06c_betting_card.py",
    "version": SCRIPT_VERSION,
    "inputs": [
        "data/features/features_history.parquet（03 产出，标的级日度）",
        "data/index_weights/宽基行业重叠_实测.json（实测成分股重叠覆盖率）",
        "data/index_weights/industry/_fetch_meta.json（行业指数权威中文名）",
    ],
    "outputs": [
        "日报/期权观测系统/最新/期权押注解读卡_{date}.html（阅读件，每次覆盖）",
        "日报/期权观测系统/归档/期权押注解读卡_{date}.html（按日留存）",
        "data/card_status.json（运行状态账本：ok/skipped/failed + 字节数 + 落盘目标 + 时间戳）",
    ],
    "key_functions": [
        "run",
        "_write_card_status",
        "_resolve_overlap_json",
        "load_pair",
        "load_overlap",
        "load_index_names",
        "idx_label",
        "_as_float",
        "tri_state",
        "price_state",
        "build_groups",
        "cell_bet",
        "cell_px",
        "render",
        "_other_info",
        "_cls",
        "_footnote",
        "ratio_val_label",
        "cell_valuation",
        "dir_premium_ratio",
        "dir_prem_rate",
        "prem_state_label",
        "prem_change_state",
        "cell_prem_rate",
        "premium_band",
        "cell_mainnet",
        "_owner_metrics",
        "_owner_tiers",
        "_owner_reading",
        "_follow_history",
        "_follow_events",
        "_follow_rate",
        "_tier_text",
        "group_follow_table",
        "proxy_strength",
        "fund_class",
        "_owner_states",
        "_owner_series",
        "_pct_rank",
        "_roll_pctiles",
        "_stay_len",
        "_recent_had_high",
        "_exit_lag",
        "_crowd_flags",
        "_window_ok",
        "peak_state",
        "crowd_state",
        "pred_type",
        "alert_level",
        "owner_alert_profile",
        "_ordered",
        "evidence_grade",
        "member_tags",
        "_ev_cells",
        "evidence_details",
        "_prem_line",
        "_dim_line",
        "peak_crowd_line",
        "group_alert_card",
        "summary_cards",
        "build_group_data",
        "g_member_basis",
        "mix_pair",
        "apply_cooldown",
        "_chg_phrase",
        "_today_line",
        "_now_line",
        "_why_line",
        "_caliber_details",
        "plain_interpret",
        "build_06c_margin_narrative",
    ],
    "preserved_features": [
        "只呈现风险定价痕迹，不含方向判断/买卖建议/价格预测",
        "组主＝有期权映射的宽基指数基金、成员＝行业指数基金，按实测覆盖率归组",
        "下跌恐慌押注＝近月虚值认沽 IV（绿系）、上涨押注＝近月虚值认购 IV（红系）",
        "三态箭头（变贵↑/变便宜↓/死区内白字无箭头），现货与份额 A股红涨绿跌",
        "当日缺数据一律显示破折号，绝不用 0 占位",
        "当日有值而对照日缺＝「无对照」白字水平读数，不判涨跌也不上色（不伪造方向）",
        "全链 fail-soft：任何异常都 return 0 不中断日链，但失败落 data/card_status.json（status=failed）"
            "供体检报警；设计内跳过记 skipped、代码异常记 failed，两者语义分开",
        "脚注披露分组口径、数据来源与缺口、各组规模、宽基互相关说明、「无对照」与「—」的区别、不适用声明",
        "v0.1.4 折叠区估值展示：已实现波动率（年化）源列直显、认沽/认购溢价（虚值−平值，pp）、IV/RV 三档估值标签（RATIO_DEAD=0.02 含边界）"
            "、平值IV与比值日变化箭头（折叠区白字纪律不变）",
        "v0.1.5 主表「保费贵贱」列：IV/RV 比值＋日变化箭头＋三档估值标签，仅有自身期权的组主评估、一律白字；折叠区去除重复比值项，hv/溢价/平值IV 读数仍留折叠区",
        "v0.1.6 五指标估值列：「保费贵贱」改名「整体保费贵贱」并移至全表首列（口径不变＝平值IV÷RV）；新增下跌/上涨方向保费（虚值IV÷RV，复用cell_valuation 三档标签与相对变化1%死区）"
            "与下跌/上涨方向溢价率（(虚值−平值)÷RV，占RV百分比一位小数、状态三档±PREM_LABEL_DEAD=0.02含边界、日变化用绝对差死区PREM_DEAD=0.01）"
            "；五列一律白字、仅有自身期权的组主评估、缺值「—」不反推、前日缺「无对照」；主表共11列",
        "v0.1.7 排版改版＋统计模块：五项估值从主表列移入每组组头汇总条（premium_band，sticky 锁定组顶；__other__ 兜底组无组主不出条）"
            "；主表 7 列新序：标的→现货现价（价格涨跌）→份额变化→主力净比→下跌恐慌押注→上涨押注→其它信息；主力净比＝mainnet 源列直显（cell_mainnet，"
            "正红负绿零白、当日快照无箭头）；卡片底部新增follow_stats_table 统计模块：六组主×五项指标 Δ保费（绝对差）与价格涨跌的同日/次日 Pearson 相关＋配对数，"
            "n<FOLLOW_MIN_N=5 显「—」，池化行合并六组主；只读观测、相关≠因果、不构成买卖建议（v0.1.7 发布记录，该底部模块已被 v0.1.8 组内表替代）",
        "v0.1.8 组内路径统计表（v0.1.9 改名「历史路径背景」）＝事实计数统计（非相关性）：表头＝组主五项保费当日读数＋档位，行＝组内全部标的（含无期权成员，"
            "不受有没有期权对应影响，价格端取标的自身涨跌幅）；事件＝组主保费发生贵贱变化（判据复用 tri_state/prem_change_state，持平不计入）"
            "，同向＝方向符合且趋势没有起来（变贵登记为下行保护需求抬升为登记约定）；格＝同向天数÷变化天数百分比＋档位分布小字；行按整体保费列降序＋前三标记；一律白字；"
            "变化天数<5 与兜底组不出数；实测依据写入脚注；不构成因果与买卖建议",
        "v0.1.9 防御预判警报器改版：默认视图只给结论——顶部四卡（防御预判温度／定价高峰与预判拥挤／资金配合／证据质量）＋每组一张警报卡＋每只标的标签串，"
            "原主表七列读数（现货现价／份额变化／主力净比／下跌恐慌押注／上涨押注／其它信息）与公式全部折叠进「证据详情」，点开才看；结论层与折叠区调用同一套函数与阈值（cell_px／cell_mainnet／cell_bet／premium_band 原样复用）"
            "，不另写第二套。新增判据：proxy_strength（覆盖率＞30%强／15–30%中／＜15%弱）、fund_class（份额日变化相对死区0.1%×主力净比绝对死区0.05pp→配合／背离／无信号／缺值，"
            "按标的去重计数）、peak_state（近20日滚动分位，80%／90%／95%三档＋高峰停留／高峰回落，窗口内有效观测＜5日或不足满窗即「样本不足」"
            "显「—」）、crowd_state（高位停留＋边际钝化＋推进受阻＋退出缓慢四维，叫「预判拥挤」不是仓位拥挤）、alert_level（证据不足＞显著拥挤＞预判拥挤＞防御升温＞观察＞拥挤松动＞静默七级）"
            "＋同类型警报24小时冷却降级为观察；持平一律叫「预判未更新／防御定价暂停」，不叫跟随；历史共现表改名「历史路径背景（折叠·仅记录）」，格内改叫「同向占比」"
            "，不作确认／因果／警报主依据",
        "v0.1.10 可读性改版（仅界面/文案层，判据与数据零触碰）：顶部四卡人话化（①今天要不要升级警报②有没有高峰或拥挤——主标题禁写「样本不足」、窗口不足单独交代「暂不判定」"
            "③资金配合计数＋覆盖④自身/代理/无读数覆盖＋代理三档＋混合格数）；组卡改五行模板（状态标题｜今天＝变化／现在＝水平／为什么＝升级条件／证据＋下一步）"
            "，走贵/走便宜后必带（当前档位），档位取 prof[lbl]['pct']与折叠区同源；成员方向标签冠「组主：」并带（代理），只给侧别升温摘要不逐项重复；"
            "图例缩到三条＋观察定义（观察＝有变化但未达到升级条件）；统计口径移「口径说明」折叠块（mix格数/分位窗口/死区/代理阈值全动态或引用同源常量）；路径表 summary 缩短一句话、"
            "展开后首行「看占比，不看因果」，其余口径文本逐字保留；冷却文案「同类型警报 24 小时内冷却」→「同类型24小时内不升级」（apply_cooldown 判据体逐字未动）",
        "v0.1.11 人话解读卡 v1.3（纯解读层，判据与数据零触碰）：每个组主 alert 卡后、成员表格前新增默认展开的「人话解读」块（details.plain open，"
            "浅底色＋左侧色条与 alert 区分），固定五段式＝①时间地点主角②今天发生了什么（现货/份额/主力/普通保险/看跌保险/更远端看跌保险，只带关键数字）"
            "③这些现象代表什么④可能是什么动机（只写「可能是…只是推测，不是事实」）⑤不能误读成什么＋接下来看什么（2–4 个观察条件）；只消费 build_group_data 算好的 prof/states/verdict/fund，"
            "PCR/偏度/平值IV 状态复用 tri_state 本体（与证据详情同源），不另设阈值、不重算警报等级；「看跌保险/看涨端/追着买看跌」是产品名词，"
            "裸「看跌/看涨」当方向结论禁止；否定式免责句允许；数字全动态（份额亿份/主力百分点/现货百分比），缺值如实「今天没有读到」、solo 标「无对照」不反推；"
            "__other__ 兜底组不生成；fail-soft 任何异常返回「未能生成」披露块绝不抛出；样式三段→四段（新增 EXTRA_CSS_PLAIN 随 insert_function_after 落位）",
        "v0.1.12 两融杠杆资金人话节（P1 纯展示，判据与数据零触碰）：人话解读块「接下来看」段后新增第六段「两融杠杆资金」，只读当日行 margin_balance/margin_deleverage_5d/margin_repay_buy_ratio（features_history 现有列，inputs 不变）；判据沿用 06 日报 _margin_suffix：d5≤−10% 快速去杠杆、<0 去杠杆、≥0 加杠杆或未去杠杆，无持平死区；rb≥1.005 标（净偿还）；余额单位元显示亿元；全缺写「今天没有读到两融，不推断」、部分缺写「无读数」不反推、d5 缺不判三态；只陈述余额变化事实，不写因果（去杠杆压制价格已实测证伪）不写方向，动机只写「可能是…只是推测」；模块级常量 ENABLE_06C_MARGIN_NARRATIVE=True 开关（翻转走发布链，不承诺配置热切换）；新函数自带 try/except 异常只输出「本节暂不可用」绝不抛出；不参与 verdict/温度/升级/冷却/代理强度",
    ],
    "known_pitfalls": [
        "严禁加入方向/看多/看空/崩溃价/安全垫/买卖/抄底等含投资建议语义的词",
        "严禁重新引入因果检验编号、样本需求、效应值口径（能力线已整体移除）",
        "项目根必须 env 优先：__file__.parents[1] 在 releases/<版本>/code/ 下指错根",
        "必须吃下 --date：run_all 对每个脚本都传，不接则 argparse 报错断整条链",
        "异常必须 return 0：run_one_date 见非零退出即 break，日报都出不来",
        "--output-dir 指定时只写该目录，不得同时写日报目录（验证隔离，防写穿）",
        "v0.1.0(批5): 由工作区原型正式化；脚注样本天数与行业指数只数改为动态实测，原写死的「33 个交易日」「14 只行业指数」在数据刷新后即为事实漂移",
        "刻意不进 run_backfill.SCRIPT_ORDER：三处测试锁死该清单（10 项/06 家族三项）",
        "v0.1.1(批7): tri_state 新增 solo 态。★给 tri_state 加任何新状态，必须同步四处消费者 ARROW / cell_bet / cell_px / _cls——后两处是字典下标取值，"
            "漏一个即 KeyError，而 run() 是 fail-soft，结果是整张卡静默不生成",
        "solo 一律白字、禁止上 put-*/call-*/px-* 涨跌色：颜色在本卡编码的是「比昨日贵／便宜」，无对照时上色＝凭空造方向，与「不伪造」原则冲突",
        "solo 与 na 的分界只看**当日**有没有值：当日缺即 na（哪怕对照日有值），绝不能因为对照日有值就反推出一个当日读数",
        "v0.1.2(批8-C前置): run() 末尾的组主摘要打印必须留在 try 内——此前它在所有 try 之外，build_groups 抛异常会穿透到 sys.exit 非零，"
            "run_one_date 见非零即 break，整条日链断、主日报都出不来",
        "状态账本只在非隔离模式写：--output-dir 验证跑必须跳过 _write_card_status，否则生产状态被验证态覆盖，体检读到假结果",
        "_write_card_status 自身异常只 print 警告、绝不抛：记账不该有能力弄坏产物",
        "产物非空下限 MIN_HTML_BYTES=1024：写盘成功不等于有内容，空壳 HTML 会骗过只看退出码或文件存在性的检查；不达标只记 failed，绝不生成占位内容凑数",
        "v0.1.4(估值展示): 溢价源列是小数须×100 再显示 pp，否则 +0.03pp 假读数；tri_state 返回文本固定 {:.4f}，IV 展示只取状态位自配 {:.2%} 格式；"
            "估值标签纯文本禁上 put-*/call-* 涨跌色（颜色只编码比昨日贵/便宜）",
        "v0.1.5(主表列): 主表加列必须同步 thead 与行内两分支（有/无自身期权各出一个 td），漏一个即整表列错位；cell_valuation 是 tri_state 的又一消费者，"
            "新增状态须同步它（ARROW 下标取值，漏即 KeyError 而 fail-soft 静默丢卡）",
        "v0.1.6(五指标估值列): 主表11列，加列/移列必须同步 thead 与行内两分支（有/无自身期权各出五个 td），漏一个即整表列错位；溢价率可正可负可过零，"
            "日变化必须用绝对差（prem_change_state），禁套相对变化（分母过零爆炸/变号），也禁套 0.98/1.02 贵贱标签；整体保费分子是平值IV、"
            "方向保费分子是虚值IV，脚注必须披露口径差异不可互替；prem_change_state 沿用五态词汇复用 ARROW，新增状态须同步全部消费者（漏即 KeyError 而 fail-soft 静默丢卡）",
        "v0.1.7(组头条＋统计): CSS .group 的 overflow:hidden 会废掉 sticky，EXTRA_CSS 必须覆盖为 visible（CSS 是多行常量，"
            "update_constant 只支持单行赋值，故新样式走 EXTRA_CSS 常量随新函数块落位＋render 拼接）；主表 7 列，移列/删列必须同步 thead 与行内各分支出齐 td；"
            "组头条复用 cell_valuation/cell_prem_rate，缺值与无对照语义同主表；统计模块自读全历史且必须按 data_date 截断（防未来数据泄漏）"
            "，异常只如实披露不伪造，措辞只用相关性/跟随观测，禁因果检验术语与方向结论",
        "v0.1.8(组内路径统计表，v0.1.9 改名「历史路径背景」): 表结构写死 6 列（表头 1+5、行内 1+5 个 td），漏一个即整表错位；"
            "同向占比禁上涨跌色（颜色只编码比昨日贵/便宜）、禁写高低好坏；「变贵登记为下行保护需求抬升」是登记约定，脚注必须写明不是方向判断；贵贱变化判据必须复用主表的 tri_state（比值三项相对变化）"
            "与prem_change_state（溢价率两项绝对差），禁止另写第三套阈值——同一张卡上下口径不一致＝同一件事给出两种说法；排序 key 要同时携带 code，"
            "sorted 元组比到 list 会 TypeError；无率行必须沉底（rank 返回 -1）不得被当成最高值；历史读取只能走 _follow_history的 data_date 截断＋缓存（漏截断＝未来数据泄漏，"
            "逐组重读＝白烧 IO）；兜底组（无组主）不渲染该表，但历史读取失败必须如实披露不得静默消失；两端相减的合成量噪声主导（实测），禁止在表内加「净倾斜」"
            "列；★v0.1.9 起该表展示层改名，判据体（tri_state／prem_change_state 复用）逐字未动",
        "v0.1.9(预判警报器): 顶部温度卡与组卡必须共用 build_group_data 算好的同一份结论（verdict 五元组，含冷却后等级）。"
            "组卡若在 group_alert_card 内重算 alert_level，得到的是未冷却等级，于是顶部显示「观察」、组卡显示「防御升温」——同一组两种说法，"
            "正是本卡反复禁止的「同一件事两种口径」",
        "v0.1.9: 无归属兜底组（__other__，无组主保费）不是组主，不参与「温度」也不进高峰／拥挤分布——它 alert 恒为「证据不足」、peak／crowd 恒为「样本不足」"
            "，混进去会把全表温度压成「证据不足」并虚增样本不足计数；第四卡单独披露只数",
        "v0.1.9: 资金分类覆盖数必须按标的去重（遍历 cur.index 算一次）。逐组逐行累加会把挂多组的同一只行业基金算成两三只，覆盖数虚高到超过标的总数，"
            "与脚注「覆盖 22/23」对不上",
        "v0.1.9: 高峰／拥挤判据自读全历史仍必须走 _follow_history(date) 的 data_date 截断（防未来数据泄漏）；冷却里算前一交易日等级用 hist[hist.date<=d1] 再截一次，"
            "禁直接喂未截断的全量历史。跨组复用的组主序列按 (owner, 项) 缓存，逐行重算＝每行 5 次全表扫描白烧 IO",
        "v0.1.9: 分位判据与 60 日冷启动并存——本卡高峰用近 20 日滚动分位，脚注必须同时写明「60 日分位全线冷启动」与「高峰改用 20 日滚动分位」"
            "，两处口径不一致＝脚注与实际算法互相打脸（旧版此处写「不用历史分位」即此类矛盾）",
        "v0.1.9: 合规扫描必须区分结论性使用与否定式免责句——「不是仓位拥挤」「未兑现」「不是波动幅度」「不作确认」是方案第五／七节要求卡面写明的声明，"
            "无条件字符串匹配会把它们全判成违规从而逼出错误改写；扫描器须按词前窗口（不／非／未／只／而非）分档，只报结论性使用",
        "v0.1.9: 新样式走新常量 EXTRA_CSS_V11 并在 render 里三段拼接 CSS＋EXTRA_CSS＋EXTRA_CSS_V11（CSS 是多行常量，"
            "update_constant 只支持单行赋值）；折叠块 details.path 的 summary 须清 list-style 与 webkit 标记，"
            "否则原生三角与自定义箭头同时出现",
        "v0.1.9: summary_cards 用了 Counter，06c 顶部原无该导入——发布声明必须带 add_import（from collections import Counter）"
            "，漏则在隔离渲染时才 NameError，而 render 外层 fail-soft 会把整页降级成兜底壳，只从产物变小不容易发现",
        "v0.1.9: 结论标签一律不上涨跌色（警报卡边框只用 lv-alert／lv-warn／lv-calm 区分「需要留意／静默」，不编码方向）；颜色仍只编码「比昨日贵／便宜」",
        "v0.1.10(可读性): 组卡「今天」行的当前档位必须取 prof[lbl]['pct']（ratio_val_label/prem_state_label 同源）"
            "，禁另写一套比较；变化方向与当前档位相反时用「当前仍X」，档位缺值写（当前缺值），括号不得省略——「走贵」不等于已经很贵，漏档位即制造方向歧义",
        "v0.1.10: 卡②主标题禁写「样本不足」（方案明令），窗口不足组单独交代「窗口不足，暂不判定」；可判定计数＝组主数减窗口不足组数；__other__ 兜底组不得混入温度/高峰/拥挤/可判定任何统计（沿用 v0.1.9 红线）",
        "v0.1.10: group_alert_card 新增可选参 proxy_tags=None（向后兼容，render 传入用于证据行代理三档计数）"
            "；verdict 五元组仍必须由 build_group_data 传入（含冷却后等级），禁卡内重算——重算得未冷却等级，顶部与组卡两种说法",
        "v0.1.10: 「口径说明」折叠块复用 details.path 样式（无新 CSS 常量、无新 add_import，Counter 已在 v0.1.9 导入）"
            "；mix_n/mix_d 由 render 动态传入、阈值引用 PEAK_*/FUND_*/PROXY_* 同源常量，禁写死数字——数据刷新后写死即事实漂移（旧笔记 76/184 是 v1.1 规划期口径，"
            "现行 mix_pair 判据实测 15/92）",
        "v0.1.10: member_tags 方向只给侧别摘要（下跌侧升温/上涨侧升温/双向升温/双侧保费回落/预判未更新/缺值／无对照），代理行冠「组主："
            "」带（代理），禁逐项重复组卡走贵/走便宜；自身读数行（组主本人）不带代理；标签白字不上涨跌色",
        "v0.1.11(人话解读): plain_interpret 是纯解读层，verdict 五元组必须由 build_group_data 传入（含冷却后等级）"
            "，禁卡内重算 owner_alert_profile/apply_cooldown——重算得未冷却等级，与组卡两种说法；五项状态/档位取 prof[lbl]['state'/'pct']，"
            "states 仅作 prof 缺项时同源兜底",
        "v0.1.11: PCR/偏度/平值IV 状态必须复用 tri_state(gv,pv) 本体（与证据详情同一套判据函数），禁另写阈值；defense_warm＝dp_st=='up' and dp_tier=='正溢价'（下跌溢价走贵且正溢价才判防御升温）"
            "，solo/flat/na 一律不判升温",
        "v0.1.11: 动机句固定「可能是…这些只是推测，不是事实」，禁写「这说明大资金在…」；不输出方向结论、不作买卖信号；否定式免责句（不是…/不能读成…）"
            "允许；「看跌保险/看涨端/追着买看跌/加看跌保护」是产品名词允许，裸「看跌/看涨」当方向判断禁止（合规扫描按名词短语豁免＋否定式窗口豁免）",
        "v0.1.11: 数字全动态禁写死（含用户示例 1.40%/4.11亿份/+0.17%/2.0到2.4）；缺值如实「今天没有读到」、solo 标「无对照」"
            "不反推；墙位三态（钉区间/破CallWall/破PutWall）数字取 near_put_wall/near_call_wall 经 _as_float 格式化 {:.2f}，"
            "只陈述挂单结构事实必带「不是方向结论」",
        "v0.1.11: EXTRA_CSS_PLAIN 是模块级常量，发布工具无新增常量 op，随 plain_interpret 经 insert_function_after(anchor=group_alert_card) 一起落位（同 v0.1.7 EXTRA_CSS 做法）"
            "；render 样式拼接三段→四段 {CSS}{EXTRA_CSS}{EXTRA_CSS_V11}{EXTRA_CSS_PLAIN}，旧三段是其前缀子串，"
            "既有守护测试 test_betting_card_readability_v12 的三段锁仍命中无需改",
        "v0.1.11: fail-soft——plain_interpret 任何异常返回「未能生成」披露块绝不抛出（run 是 fail-soft，抛异常＝整张卡静默不生成日链照常绿）"
            "；__other__ 兜底组无组主保费可解释不生成解读块；解读块插入点＝alert 卡 L.append('</div>') 之后、<table> 之前，"
            "仅 gcode!='__other__' 且 gcode in cur.index 时调用",
        "v0.1.12(两融节): 判据必须沿用 06 日报 _margin_suffix 口径（d5<=-0.10 快速去杠杆/<0 去杠杆/>=0 加杠杆或未去杠杆，rb>=1.005 净偿还），禁另造死区或「基本持平」态（P0 拍板）；margin_balance 单位是元，显示须 /1e8 转亿元，直接当亿元显示＝读数放大一亿倍",
        "v0.1.12: ENABLE_06C_MARGIN_NARRATIVE 是模块级常量，发布工具无新增常量 op，随 build_06c_margin_narrative 经 insert_function_after(anchor=plain_interpret) 落位（同 EXTRA_CSS_PLAIN 做法）；回滚＝版本回退或发布常量=False 新版本，不承诺配置热切换；新节自带 try/except 异常只输出「本节暂不可用」，禁抛到外层（run fail-soft 抛出＝整卡静默降级）；缺值不反推不补齐，159915/159901 无逐标的两融如实写「今天没有读到两融」",
    ],
}


class CardSkip(Exception):
    """依赖不满足时抛出，由 run() 捕获转为 fail-soft 跳过（return 0）。"""


# ---------------------------------------------------------------- 取数

def _resolve_overlap_json() -> Path:
    """按候选顺序探测实测重叠数据文件，都不在则抛 CardSkip。"""
    for rel in OVERLAP_CANDIDATES:
        p = PROJECT_ROOT.joinpath(*rel)
        if p.exists():
            return p
    raise CardSkip(
        "缺少实测重叠数据文件，已探测："
        + "；".join(str(PROJECT_ROOT.joinpath(*r)) for r in OVERLAP_CANDIDATES))


def load_pair(data_date: Optional[str] = None):
    """读历史特征表，返回（当日数据、前一日数据、当日日期、前一日日期、总天数）。

    data_date 为空时取最新两日（原型行为）；指定时以该日为当日、其前一
    交易日为对照日，该日不在表中则抛 CardSkip（由 run 转跳过，不伪造数据）。
    """
    hist = PROJECT_ROOT.joinpath(*FEATURES_REL)
    if not hist.exists():
        raise CardSkip(f"缺少历史特征表：{hist}")
    h = pd.read_parquet(hist)
    if h.empty:
        raise CardSkip("历史特征表为空")
    h["date"] = h["date"].astype(str)
    ds = sorted(h["date"].unique())
    if len(ds) < 2:
        raise CardSkip(f"历史不足 2 个交易日（实得 {len(ds)}），无法计算变化")
    if data_date:
        if data_date not in ds:
            raise CardSkip(
                f"指定数据日 {data_date} 不在历史特征表中（表内最新 {ds[-1]}）")
        i = ds.index(data_date)
        if i == 0:
            raise CardSkip(f"指定数据日 {data_date} 是表内首日，无前一日可对照")
        cur_d, prev_d = ds[i], ds[i - 1]
    else:
        cur_d, prev_d = ds[-1], ds[-2]
    return (h[h.date == cur_d].set_index("code"),
            h[h.date == prev_d].set_index("code"),
            cur_d, prev_d, len(ds))


def load_overlap() -> dict:
    """读实测重叠数据文件（由工作区 _tmp_build_overlap3.py 产出）。"""
    p = _resolve_overlap_json()
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        raise CardSkip(f"实测重叠数据文件读取失败（{type(e).__name__}）: {p}")


def load_index_names() -> dict:
    """读行业指数代码 → 中文指数名（来自抓取元数据，权威字段，不凭记忆填）。"""
    out = dict(BROAD_INDEX_NAME)
    if not META_JSON.exists():
        return out
    try:
        meta = json.loads(META_JSON.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return out
    for _etf, info in meta.items():
        code = str(info.get("idx_code") or "").strip()
        name = str(info.get("idx_name") or "").strip()
        if code and name:
            out[code] = name
    return out


def idx_label(code: str, names: dict) -> str:
    """指数显示标签：中文名＋代码（代码保留为可核验标识）。"""
    nm = names.get(code)
    return f"{nm}（{code}）" if nm else f"指数 {code}"


# ---------------------------------------------------------------- 三态

def _as_float(v):
    """把值转成 float；None／NaN／不可解析一律返回 None（＝真没有该读数）。"""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if pd.isna(f):
        return None
    return f

def tri_state(cur, prev, dead=DEAD_ZONE):
    """返回（显示文本、状态），状态取值：升、降、平、无对照、无数据。

    语义：**变贵／上涨＝升、变便宜／下跌＝降、不上不下＝平**。

    ★两种缺数据必须分开（v0.1.1 批7）：
    - **当日**就没读数 → "na"，显示「—」（真无数据，绝不伪造）；
    - 当日有读数、只是**对照日**缺 → "solo"，照常给出当日水平读数。

    原先两者一律归 "na"，把当日真实读数一起丢掉了：到期日当天近月合约全部
    到期、近月桶被 03 的到期日闸主动跳过，于是次日解读卡的两列押注整片空白
    ——明明当日有值（实测 20261224 有 6 只标的、510050 认沽 IV 0.13387），
    读者却什么也看不到，每月白丢信息。
    """
    c = _as_float(cur)
    if c is None:
        return "—", "na"
    p = _as_float(prev)
    if p is None:
        return f"{c:.4f}", "solo"
    if p == 0:
        return f"{c:.4f}", "flat"
    rel = (c - p) / abs(p)
    if rel > dead:
        return f"{c:.4f}", "up"
    if rel < -dead:
        return f"{c:.4f}", "down"
    return f"{c:.4f}", "flat"


def price_state(chg):
    """现货现价三态：涨＝升（红）、跌＝降（绿）、平＝平（白）。"""
    if chg is None:
        return "—", "na"
    try:
        v = float(chg)
    except (TypeError, ValueError):
        return "—", "na"
    if pd.isna(v):
        return "—", "na"
    if v > 0:
        return f"{v:+.2f}%", "up"
    if v < 0:
        return f"{v:+.2f}%", "down"
    return f"{v:+.2f}%", "flat"


ARROW = {"up": "↑", "down": "↓", "flat": "", "solo": "", "na": ""}


# ---------------------------------------------------------------- 分组

def build_groups(cur, ov_payload, idx_names):
    """以有期权映射的宽基指数基金为组主，行业基金按实测覆盖率挂入（可多组）。

    归组规则：
    - 行业基金与该宽基的实测覆盖率（行业成分被宽基覆盖的比例）达到门槛才列入该组；
    - 组内按覆盖率降序排列；
    - 覆盖率最高的宽基标为「主关联」，其余标为「次关联」；
    - 与所有宽基覆盖率均低于门槛的标的进「无实测重叠依据」组。

    返回：[(组代码, {组名, 依据, 成员列表:[(代码, 依据文本, 覆盖率, 是否主关联)]})]
    """
    overlap = ov_payload.get("overlap", {})
    ind_etf_idx = ov_payload.get("ind_etf_idx", {})
    broad_etf_idx = ov_payload.get("broad_etf_idx", {})
    broad_n = ov_payload.get("broad_cons_n", {})
    ind_n = ov_payload.get("industry_cons_n", {})
    cn_partial = " ".join(ov_payload.get("cn_partial", []))

    all_codes = list(cur.index)
    has_opt = {c for c in all_codes if int(cur.loc[c].get("has_option") or 0) == 1}

    # 组主：有期权映射的宽基指数基金（按固定顺序稳定排列）
    groups = {}
    for etf in BROAD_INDEX:
        if etf not in has_opt or etf not in cur.index:
            continue
        n = broad_n.get(etf, 0)
        idx = broad_etf_idx.get(etf, BROAD_INDEX.get(etf, "?"))
        note = "（★成分为接口分页上限，非全量）" if idx == "399330" and 0 < n < 100 else ""
        groups[etf] = {
            "name": str(cur.loc[etf].get("name") or etf),
            "basis": f"组主指数 {idx_label(idx, idx_names)}，实测成分 {n} 只{note}",
            "members": [],
        }

    assigned = set(groups.keys())
    orphans = []
    for code in all_codes:
        if code in assigned:
            continue
        row = overlap.get(code) or {}
        cand = sorted(
            [(b, v.get("cov_of_industry", 0)) for b, v in row.items()
             if b in groups and v.get("cov_of_industry", 0) >= MIN_COV],
            key=lambda kv: kv[1], reverse=True)
        if not cand:
            orphans.append(code)
            continue
        n = ind_n.get(code, 0)
        idx = ind_etf_idx.get(code, "?")
        partial = "（★成分为接口分页上限，覆盖率为下界）" if code in cn_partial else ""
        for rank, (b, cov) in enumerate(cand):
            is_main = (rank == 0)
            basis = (f"实测：跟踪 {idx_label(idx, idx_names)}，成分 {n} 只{partial}；"
                     f"其中 <b>{cov:.1%}</b> 落在本组指数成分内")
            groups[b]["members"].append((code, basis, cov, is_main))

    # 组内成员按覆盖率降序
    for g in groups.values():
        g["members"].sort(key=lambda m: m[2], reverse=True)
        if g["members"]:
            top = g["members"][0]
            nm = str(cur.loc[top[0]].get("name") or top[0]) if top[0] in cur.index else top[0]
            g["basis"] += (f"；挂 {len(g['members'])} 只行业基金，"
                           f"最高重叠 {nm} {top[2]:.1%}")
        else:
            g["basis"] += f"；暂无行业基金达到 {MIN_COV:.0%} 重叠门槛"

    out = [(c, g) for c, g in groups.items()]
    if orphans:
        out.append(("__other__", {
            "name": "无实测重叠依据 / 指数基准 / 非权益",
            "basis": f"以下标的无行业指数成分数据，或与任何宽基组主重叠均低于 "
                     f"{MIN_COV:.0%}，未归入分组",
            "members": [(c, "无实测成分重叠依据", 0.0, False) for c in orphans],
        }))
    return out


# ---------------------------------------------------------------- 渲染

CSS = """
body{background:#0e1116;color:#d5dae2;font-family:"Microsoft YaHei",Segoe UI,sans-serif;
     margin:0;padding:24px;font-size:14px;line-height:1.6}
h1{font-size:20px;margin:0 0 4px}
.meta{color:#8a93a3;font-size:12px;margin-bottom:18px}
.meta b{color:#b6bfcc;font-weight:600}
.group{background:#151a22;border:1px solid #232b38;border-radius:8px;
       margin-bottom:16px;overflow:hidden}
.ghead{padding:10px 14px;background:#1b222d;border-bottom:1px solid #232b38}
.ghead .gt{font-size:15px;font-weight:600;color:#e8edf5}
.ghead .gb{font-size:11.5px;color:#7f8899;margin-top:3px}
table{width:100%;border-collapse:collapse}
th{text-align:left;font-size:11.5px;color:#8a93a3;font-weight:500;
   padding:7px 12px;border-bottom:1px solid #212936;white-space:nowrap}
td{padding:9px 12px;border-bottom:1px solid #1b222d;vertical-align:top}
tr:last-child td{border-bottom:none}
tr.owner{background:#171d27}
tr.member td:first-child{padding-left:26px}
.nm{color:#e8edf5;font-weight:600;white-space:nowrap}
.cd{color:#6f7889;font-size:11.5px;margin-left:5px}
.num{font-variant-numeric:tabular-nums;white-space:nowrap;font-size:13.5px}
/* 押注：认沽＝绿系、认购＝红系；持平一律白字优先 */
.put-up{color:#2ec27e}.put-down{color:#5fd6a0}
.call-up{color:#ff5d5d}.call-down{color:#ff9a9a}
.flat{color:#ffffff}
.na{color:#4d5666}
/* 现货价／份额：A股红涨绿跌 */
.px-up{color:#ff5d5d}.px-down{color:#2ec27e}.px-flat{color:#ffffff}
.ar{font-size:12px;margin-left:2px}
.sub{color:#6f7889;font-size:11.5px}
.basis{color:#6f7889;font-size:11px;line-height:1.5;margin-top:2px}
.tag{display:inline-block;padding:1px 7px;border-radius:9px;font-size:11px;
     border:1px solid #2c3648;color:#9aa4b5;background:#171d27}
.tag-main{border-color:#3a5f8a;color:#8ab4ff;background:#16233a;margin-right:5px}
.tag-sec{border-color:#4a4230;color:#d8b46a;background:#2a2418;margin-right:5px}
.warn{color:#e0a83c}
details{margin-top:6px}
summary{cursor:pointer;color:#7f8899;font-size:11.5px;outline:none}
summary:hover{color:#b6bfcc}
.dtl{font-size:12px;color:#9aa4b5;padding:7px 0 2px;line-height:1.85}
.dtl span{margin-right:16px;white-space:nowrap}
.dtl b{color:#c3ccd9;font-weight:600}
.legend{background:#151a22;border:1px solid #232b38;border-radius:8px;
        padding:12px 14px;margin-bottom:18px;font-size:12px;color:#8a93a3}
.legend b{color:#b6bfcc}
.legend .k{display:inline-block;margin-right:20px;white-space:nowrap}
.foot{color:#6f7889;font-size:11.5px;margin-top:20px;border-top:1px solid #212936;
      padding-top:12px;line-height:1.9}
"""


def cell_bet(cur_v, prev_v, side):
    """押注单元格：数字 + 三态箭头 + 颜色。side 取值「认沽」或「认购」样式前缀。

    ★"solo"（当日有值、对照日缺）走白字＋「无对照」小标：本卡颜色编码的是
    「比昨日贵／便宜」，无对照时该比较不成立，上红绿色等于凭空造出一个方向。
    """
    txt, st = tri_state(cur_v, prev_v)
    if st == "na":
        return f'<td class="num na">{txt}</td>'
    if st == "solo":
        return (f'<td class="num flat">{txt}'
                f'<span class="sub"> 无对照</span></td>')
    cls = "flat" if st == "flat" else f"{side}-{st}"
    return (f'<td class="num {cls}">{txt}'
            f'<span class="ar">{ARROW[st]}</span></td>')


def cell_px(v, st, fmt):
    """现货现价／份额单元格：数字 + 涨跌箭头 + 红绿白配色。

    ★"solo" 与持平同色（白）且无箭头——现价配色编码涨跌，无对照时不成立。
    这里的 st 可能来自 price_state（无 solo）也可能来自 tri_state（有 solo），
    字典必须覆盖全部状态，漏一个即 KeyError 让整张卡 fail-soft 跳过。
    """
    if st == "na":
        return f'<td class="num na">{v}</td>'
    cls = {"up": "px-up", "down": "px-down", "flat": "px-flat",
           "solo": "px-flat"}[st]
    return (f'<td class="num {cls}">{fmt(v)}'
            f'<span class="ar">{ARROW[st]}</span></td>')


def render(cur, prev, date, prev_date, ov_payload, idx_names, n_days):
    """拼装整页：默认只给结论（顶部四卡＋组卡＋成员标签串），原数据折叠。

    v1.2：图例缩到三条＋观察定义；统计口径移「口径说明」折叠块；组卡证据行
    传入代理三档计数。主表结构、折叠区、路径表、脚注一律不动。
    v1.3：组主 alert 卡后、成员表格前插入默认展开的人话解读块（纯解读层，
    只消费 build_group_data 的结论，不改任何判定）；样式三段→四段。
    n_days＝历史特征表实测交易日数（脚注用，不写死）。
    """
    L = []
    L.append("<!DOCTYPE html><html lang=zh-CN><head><meta charset=utf-8>")
    L.append("<title>期权防御预判警报卡 " + date + "</title><style>"
             f"{CSS}{EXTRA_CSS}{EXTRA_CSS_V11}{EXTRA_CSS_PLAIN}</style></head><body>")
    L.append(f"<h1>期权防御预判警报器 · {date}</h1>")
    L.append(f'<div class="meta">数据日 <b>{date}</b>（对照前一日 <b>{prev_date}</b>）'
             f' ｜ 标的 <b>{len(cur)}</b> 只 ｜ 分组依据 <b>实测成分股重叠覆盖率</b>'
             ' ｜ 本卡是<b>预判层</b>：用已发生的期权定价痕迹反推边际定价者对'
             '未来风险的付价，假设层多于事实层，不验证现货跟随、不输出方向结论、'
             '不作买卖信号</div>')

    try:
        follow_hist = _follow_history(date)
    except Exception:                           # noqa: BLE001
        follow_hist = None
    groups = build_groups(cur, ov_payload, idx_names)
    gdata, own_codes, proxy_codes = build_group_data(
        cur, prev, groups, idx_names, follow_hist)

    fund_cnt = Counter()
    for code in cur.index:
        fund_cnt[fund_class(cur.loc[code].get("share"),
                            prev.loc[code].get("share")
                            if code in prev.index else None,
                            cur.loc[code].get("mainnet"))] += 1
    mix_n = sum(gd["mix_n"] for gd in gdata)
    mix_d = sum(gd["mix_d"] for gd in gdata)
    L.append(summary_cards(gdata, len(cur), own_codes, proxy_codes,
                           fund_cnt, mix_n, mix_d))

    L.append('<div class="legend"><b>读法（三条就够）</b>'
             '<span class="k"><b>走贵／走便宜＝比昨日变化</b>，不等于当前贵／便宜，'
             '当前档位看括号；「—」＝当日无读数，「组主代理」＝用组主期权推断，'
             '不是成员自身期权</span>'
             '<span class="k"><b>观察＝有变化，但未达到升级条件</b>；不是没变化，'
             '也不是方向信号。升级条件：多项同向走贵＋自身读数／强代理＋资金或期限'
             '配合；否则只观察</span>'
             '<span class="k">历史路径只记录，不确认、不预测；警报是观察提示，'
             '不是买卖信号。五项公式、分位阈值、拥挤维度、冷却与死区见下方'
             '「口径说明」与页脚</span></div>')
    L.append(_caliber_details(mix_n, mix_d))

    for gd in gdata:
        L.append('<div class="group"><div class="gtop"><div class="ghead">'
                 f'<div class="gt">{gd["gname"]}'
                 + (f'<span class="cd">{gd["gcode"]}</span>'
                    if gd["gcode"] != "__other__" else "")
                 + f'<span class="cd">（组内 {len(gd["rows"])} 只）</span></div>')
        L.append(f'<div class="gb">归组依据：实测成分股重叠覆盖率 ≥{MIN_COV:.0%}；'
                 '同一只行业基金可挂多组，覆盖率最高者标「主关联」。</div></div>')
        if gd["gcode"] != "__other__":
            mix_note = (f'本组「档位两端同现」{gd["mix_n"]}/{gd["mix_d"]} 格，'
                        '混合占比高，多数行仅作复盘'
                        if gd["mix_d"] and gd["mix_n"] * 2 >= gd["mix_d"] else "")
            L.append(group_alert_card(
                gd["gname"], gd["gcode"], gd["prof"], "自身读数",
                None, gd["states"], gd["fund"], len(gd["rows"]) - 1, mix_note,
                verdict=(gd["peak"], gd["crowd"], gd["dims"],
                         gd["alert"], gd["use"]),
                proxy_tags=gd["proxy_tags"]))
        else:
            L.append('<div class="alert lv-calm"><div class="at">无归属组'
                     '｜警报：证据不足</div><div class="ax">以下标的与任何宽基组主'
                     f'的重叠均低于 {MIN_COV:.0%}，无组主保费可作代理依据。</div>'
                     '<div class="au"><b>使用方式</b>：仅作复盘。</div></div>')
        L.append("</div>")

        # v1.3 人话解读块：alert 卡后、成员表格前，默认展开；仅组主组生成，
        # __other__ 兜底组无组主保费可解释，不生成。解读层不改任何判定。
        if gd["gcode"] != "__other__" and gd["gcode"] in cur.index:
            L.append(plain_interpret(
                date, gd["gname"], gd["gcode"], gd["prof"], gd["states"],
                gd["fund"], (gd["peak"], gd["crowd"], gd["dims"],
                             gd["alert"], gd["use"]),
                cur.loc[gd["gcode"]],
                prev.loc[gd["gcode"]] if gd["gcode"] in prev.index else None,
                gd["mix_n"], gd["mix_d"], gd["proxy_tags"]))

        L.append('<table><thead><tr><th>标的（组内）<br>'
                 '<span class="sub">名称＋代码＋数据来源</span></th>'
                 '<th>预判标签串（点击行内「证据详情」看原数据）</th>'
                 "</tr></thead><tbody>")
        for rd in gd["rows"]:
            badge = (f'<div class="basis">{rd["basis"]}</div>' if rd["basis"] else "")
            rel = ('<span class="tag tag-main">主关联</span>' if rd["is_main"]
                   else ('<span class="tag tag-sec">次关联</span>'
                         if rd["basis"] else ""))
            L.append(f'<tr class="{"owner" if rd["has_opt"] else "member"}">'
                     f'<td><span class="nm">{rd["name"]}</span>'
                     f'<span class="cd">{rd["code"]}</span>'
                     + ("" if rd["code"] != gd["gcode"] else
                        '<span class="tag tag-main">组主</span>')
                     + f'<br>{rel}{badge}</td>')
            p = prev.loc[rd["code"]] if rd["code"] in prev.index else None
            r = cur.loc[rd["code"]]
            L.append("<td>" + member_tags(rd["source"], rd["proxy"],
                                         rd["states"], rd["fund"])
                     + evidence_details(r, p, rd["has_opt"], rd["basis"])
                     + "</td></tr>")
        L.append("</tbody></table></div>")

        owner = None if gd["gcode"] == "__other__" else gd["gcode"]
        if owner and owner in cur.index:
            sub = [rd["code"] for rd in gd["rows"]]
            if follow_hist is None:
                L.append("<div class='band'><div class='bt'>"
                         "<span class='warn'>⚠ 本组历史路径背景本次未能生成"
                         "（全历史特征表读取失败），如实披露，"
                         "不以估算或占位数值填充。</span></div></div>")
            else:
                L.append(group_follow_table(
                    follow_hist, owner, sub,
                    {c: str(cur.loc[c].get("name") or c) for c in sub}, date))

    L.append(_footnote(ov_payload, groups, idx_names, n_days))
    L.append("</body></html>")
    return "\n".join(L)


# ---- 保费估值展示（v0.1.4 新增；口径见脚注「估值标签口径」）----
# ★落位说明：发布工具无新增常量 op（update_constant 只改既有常量），
#   故 RATIO_DEAD 随新函数经 insert_function_before 落位于此，非参数区。
RATIO_DEAD = 0.02     # IV/RV 比「接近合理」死区：[1-0.02, 1+0.02] 含边界


def ratio_val_label(v):
    """IV/RV 比 → 估值标签（纯文本，无颜色类）。

    三档：<1-RATIO_DEAD 偏便宜；>1+RATIO_DEAD 略贵；含边界之间 接近合理。
    缺值→「—」，绝不反推、不占位。标签是估值描述，不构成买卖建议
    （脚注披露）；颜色在本卡只编码「比昨日贵/便宜」，故标签一律不上色。
    """
    f = _as_float(v)
    if f is None:
        return "—"
    if f < 1 - RATIO_DEAD:
        return "偏便宜"
    if f > 1 + RATIO_DEAD:
        return "略贵"
    return "接近合理"

def cell_valuation(cur_v, prev_v):
    """主表估值列单元格（v0.1.5 整体保费，v0.1.6 复用于下跌/上涨方向保费）：
    比值读数＋日变化箭头＋三档标签。

    ★一律白字（num flat）：颜色在本卡只编码「比昨日贵/便宜」，估值标签是
    估值描述，不得上 put-*/call-*/px-* 涨跌色。solo（当日有值、对照日缺）
    标「无对照」且无箭头；na 显示「—」绝不反推。只取 tri_state 状态位
    （其文本固定 {:.4f}，此处保持 {:.2f} 格式）。
    """
    _, st = tri_state(cur_v, prev_v)
    if st == "na":
        return '<td class="num na">—</td>'
    f = _as_float(cur_v)
    mark = '<span class="sub"> 无对照</span>' if st == "solo" else ""
    return (f'<td class="num flat">{f:.2f}'
            f'<span class="ar">{ARROW[st]}</span>'
            f'<span class="sub">（{ratio_val_label(cur_v)}）</span>{mark}</td>')

# ---- 五指标估值区（v0.1.6：整体保费前移＋下跌/上涨方向保费与溢价率）----
# ★落位说明：发布工具无新增常量 op（update_constant 只改既有常量），
#   故 PREM_LABEL_DEAD/PREM_DEAD 随新函数经 insert_function_after 落位于此。
PREM_LABEL_DEAD = 0.02   # 溢价率标签死区：[-0.02, +0.02]（占RV）含边界＝近零
PREM_DEAD = 0.01         # 溢价率日变化死区：绝对差 ≤0.01（1个百分点占RV）无箭头


def dir_premium_ratio(iv_otm, hv):
    """方向保费比值＝近月虚值IV÷已实现波动率（年化）（v0.1.6）。

    DPR 传 near_otm_put_iv、UPR 传 near_otm_call_iv；分子分母均直取源列
    不反推，计算用全精度，展示两位小数（cell_valuation）。任一端缺值或
    分母 ≤0 → None（显示「—」，不计算、不贴标签）；绝不因对照日有值反推当日。
    """
    iv = _as_float(iv_otm)
    rv = _as_float(hv)
    if iv is None or rv is None or rv <= 0:
        return None
    return iv / rv


def dir_prem_rate(iv_otm, iv_atm, hv):
    """方向溢价率＝(近月虚值IV−近月平值IV)÷已实现波动率（年化）（v0.1.6）。

    DPrem 传 near_otm_put_iv、UPrem 传 near_otm_call_iv；与折叠区 pp 溢价
    同源（pp÷100÷RV），分母统一用 RV 与方向保费同尺度。三端任一缺值或
    分母 ≤0 → None；可正可负、可过零，绝不反推。
    """
    otm = _as_float(iv_otm)
    atm = _as_float(iv_atm)
    rv = _as_float(hv)
    if otm is None or atm is None or rv is None or rv <= 0:
        return None
    return (otm - atm) / rv


def prem_state_label(v):
    """溢价率 → 方向溢价状态标签（v0.1.6，纯文本不上色）。

    三档：>+PREM_LABEL_DEAD 正溢价；<−PREM_LABEL_DEAD 负溢价；
    含边界之间 近零。溢价率可正可负可过零，不得套用 0.98/1.02 贵贱标签。
    标签是估值描述，不构成买卖建议；缺值→「—」。
    """
    f = _as_float(v)
    if f is None:
        return "—"
    if f > PREM_LABEL_DEAD:
        return "正溢价"
    if f < -PREM_LABEL_DEAD:
        return "负溢价"
    return "近零"


def prem_change_state(cur, prev):
    """溢价率日变化状态（v0.1.6）：用**绝对差**，不用相对变化。

    溢价率可正可负、可过零，相对变化分母会爆炸或变号，故死区判据是
    Δ=cur−prev 与 ±PREM_DEAD 比较。状态词汇沿用 tri_state 五态
    （up/down/flat/solo/na）以复用 ARROW；当日缺→na，对照日缺→solo。
    对照日为 0 时绝对差仍成立（与 tri_state 的 p==0 归 flat 不同，刻意：
    绝对差判据不依赖分母，过零日照常判贵/便宜）。
    """
    c = _as_float(cur)
    if c is None:
        return "na"
    p = _as_float(prev)
    if p is None:
        return "solo"
    d = c - p
    if d > PREM_DEAD:
        return "up"
    if d < -PREM_DEAD:
        return "down"
    return "flat"


def cell_prem_rate(cur_v, prev_v):
    """主表「下跌/上涨方向溢价率」列单元格（v0.1.6）。

    展示占RV百分比一位小数（{:+.1%} RV）＋绝对差箭头（死区 PREM_DEAD）
    ＋三档状态标签（±PREM_LABEL_DEAD 含边界）。一律白字（num flat）：
    颜色只编码「比昨日贵/便宜」，状态标签不上涨跌色；solo 标「无对照」
    无箭头；na 显示「—」绝不反推。
    """
    st = prem_change_state(cur_v, prev_v)
    if st == "na":
        return '<td class="num na">—</td>'
    f = _as_float(cur_v)
    mark = '<span class="sub"> 无对照</span>' if st == "solo" else ""
    return (f'<td class="num flat">{f:+.1%} RV'
            f'<span class="ar">{ARROW[st]}</span>'
            f'<span class="sub">（{prem_state_label(cur_v)}）</span>{mark}</td>')

# ---- 防御预判警报器判据层（v0.1.9，方案 v1.1 第二、三节）----
# ★落位说明：发布工具无新增常量 op（update_constant 只支持单行赋值），
#   故本批新常量随新函数经 insert_function_after 一并落位于此
#   （同 v0.1.4 RATIO_DEAD / v0.1.6 PREM_* / v0.1.7 EXTRA_CSS 的做法）。
# ★定位：本层只把「已发生的定价痕迹」翻译成状态词，回答「市场正在为什么样的
#   未来风险预判付价」；假设层多于事实层。全部函数不判方向、不判见顶见底、
#   不给买卖建议；「拥挤」＝预判定价高位停留＋边际推进受阻＋退出缓慢的动态
#   堵塞状态，不是仓位拥挤、不是反向信号。
FUND_SHARE_DEAD = 0.001   # 资金分类·份额日变化死区（相对 0.1%，方案明写）
FUND_MAIN_DEAD = 0.05     # 资金分类·主力净比死区（mainnet 已是百分比单位）
PROXY_STRONG = 0.30       # 代理强度三档：覆盖率 >30% 强、15–30% 中、<15% 弱
PROXY_MID = 0.15
PEAK_LOOKBACK = 20        # 定价高峰窗口：近 20 个交易日（含当日）
PEAK_MIN_N = 5            # 窗口内有效观测 <5 → 样本不足，显示「—」不给分位
PEAK_MID_Q = 0.80         # 80–90% 分位：局部升温
PEAK_HI_Q = 0.90          # ≥90% 分位：高峰（高位停留的门槛）
PEAK_VHI_Q = 0.95         # ≥95% 分位：显著高峰
PEAK_STAY_N = 3           # 连续 ≥3 日停留在门槛上方才算「停留」


def proxy_strength(cov):
    """代理强度三档（方案 v1.1 第二节）：>30% 强、15–30% 中、<15% 弱。

    输入＝该成员与本组组主的实测成分重叠覆盖率（build_groups 已算出的第 3 项）。
    覆盖率本身就是「组主保费能代表成员多少」的直接度量，故用它分档，不再造
    第二种强度口径。缺值／非正 → None（＝无从判断，显示「—」，绝不猜成弱）。
    边界按方案区间含界处理：恰好 30% 记中、恰好 15% 记中。
    """
    f = _as_float(cov)
    if f is None or f <= 0:
        return None
    if f > PROXY_STRONG:
        return "强"
    if f >= PROXY_MID:
        return "中"
    return "弱"


def fund_class(share_cur, share_prev, mainnet):
    """资金分类：份额日变化 × 主力净比（方案 v1.1 第二节，死区写死）。

    变化侧**复用 tri_state 本体**、只把死区换成 FUND_SHARE_DEAD（0.1%），
    不另写一套比较逻辑；主力净比是当日快照，直接与 ±FUND_MAIN_DEAD 比。
    取值：配合（份额增且主力净流入，或份额减且主力净流出）／背离（反向）／
    无信号（任一侧未过死区）／缺值（任一端当日缺、或仅前日缺＝无对照）。
    「配合／背离」只描述两类资金痕迹是否同向，不含好坏与方向判断。
    """
    sh_txt, sh_st = tri_state(share_cur, share_prev, FUND_SHARE_DEAD)
    mn = _as_float(mainnet)
    if sh_st in ("na", "solo") or mn is None:
        return "缺值"
    if sh_st == "flat" or abs(mn) <= FUND_MAIN_DEAD:
        return "无信号"
    inflow = (sh_st == "up") == (mn > 0)
    return "配合" if inflow else "背离"


def _owner_states(cur_rec, prev_rec):
    """组主/单行五项保费的日变化态（up/down/flat/solo/na）列表。

    判据**逐字复用主表**：比值三项（整体／下跌保费／上涨保费）走 tri_state
    相对变化（死区 DEAD_ZONE），溢价率两项走 prem_change_state 绝对差
    （死区 PREM_DEAD）。本层与界面层都只调本函数，杜绝同一件事两种说法。
    """
    cur_v = _owner_metrics(cur_rec)
    prev_v = _owner_metrics(prev_rec) if prev_rec is not None else None
    out = []
    for k in range(5):
        pv = prev_v[k] if prev_v is not None else None
        out.append(tri_state(cur_v[k], pv)[1] if k < 3
                   else prem_change_state(cur_v[k], pv))
    return out


def _owner_series(hist, owner, k):
    """组主第 k 项保费的历史日度序列 [(date, 值)]，升序、缺值剔除。

    ★hist 必须是 _follow_history(data_date) 的产物（已按数据日截断）。
    缺值剔除＝不反推；剔除后的序列就是「可算分位的真实观测集」，样本天数
    按剔除后的长度计，不用日历天数充数（方案「样本不足」口径）。
    """
    o = hist[hist["code"] == owner].sort_values("date")
    out = []
    for rec in o.to_dict("records"):
        v = _owner_metrics(rec)[k]
        if v is not None:
            out.append((str(rec.get("date")), v))
    return out


def _pct_rank(win, cur):
    """当前值在窗口（含自身）内的百分位＝小于等于它的观测占比。

    用秩不用插值：样本只有几十个观测，插值会把噪声抹成平滑曲线，读起来
    像是更精细的证据，实际不是。样本 0 → None。
    """
    n = len(win)
    if n == 0:
        return None
    le = sum(1 for v in win if v <= cur)
    return le / n


def _roll_pctiles(series, lookback=PEAK_LOOKBACK):
    """逐日「当日值在此前 lookback 个观测（含当日）内的百分位」。

    返回 [(date, 值, 百分位, 窗口内观测数)]。窗口只向历史方向取，不含未来观测。
    """
    out = []
    for i, (d, v) in enumerate(series):
        win = [x for _d, x in series[max(0, i - lookback + 1): i + 1]]
        out.append((d, v, _pct_rank(win, v), len(win)))
    return out


def _stay_len(pl, q_gate):
    """从当日往回数，连续多少日百分位 ≥ q_gate（含当日；不足即真实天数）。"""
    n = 0
    for _d, _v, q, _w in reversed(pl):
        if q is not None and q >= q_gate:
            n += 1
        else:
            break
    return n


def _recent_had_high(pl, q_gate, back=PEAK_STAY_N):
    """近 back 个历史观测（不含当日）里是否出现过 ≥ q_gate 的高位。"""
    return any(q is not None and q >= q_gate
               for _d, _v, q, _w in pl[-1 - back: -1])


def _exit_lag(pl):
    """历史「高位段 → 回落到 80% 分位下方」事件的天数序列（未完成的记 None）。

    返回 (已完成天数列表, 当前是否仍处高位, 当前高位已持续天数)。
    退出快慢需要「上一次回落花了几天」作参照，参照不足时调用方必须显式
    降级为「无法判定」，不得用单次观测冒充趋势。
    """
    done, i, n = [], 0, len(pl)
    while i < n:
        q = pl[i][2]
        if q is not None and q >= PEAK_HI_Q:
            j = i
            while j < n and pl[j][2] is not None and pl[j][2] >= PEAK_MID_Q:
                j += 1
            done.append(j - i if j < n else None)
            i = j
        else:
            i += 1
    cur_hi = bool(pl) and pl[-1][2] is not None and pl[-1][2] >= PEAK_HI_Q
    return done, cur_hi, (_stay_len(pl, PEAK_MID_Q) if cur_hi else 0)


def _crowd_flags(series, pl):
    """拥挤四维（方案 v1.1 第三节 4）：高位停留／边际钝化／推进受阻／退出缓慢。

    每维取值 True／False／None（None＝证据不足无法判定，绝不默认成立）。
    - 高位停留：连续 ≥PEAK_STAY_N 日 ≥90% 分位；
    - 边际钝化：百分位不再上行（当日 ≤ 前日）＝继续走贵的推进力减弱；
    - 推进受阻：保费仍走贵但当日变动幅度比前一日更小（幅度收窄）；
      需要前一日确为走贵，否则无从比较；
    - 退出缓慢：回落参照 ≥2 次且本次高位停留天数超过历史已完成回落的天数
      均值；参照不足 → None。
    """
    out = {"高位停留": None, "边际钝化": None, "推进受阻": None,
           "退出缓慢": None}
    if len(pl) < 2:
        out["边际钝化"] = None
    else:
        q1, q0 = pl[-1][2], pl[-2][2]
        if q1 is None or q0 is None:
            out["边际钝化"] = None
        else:
            out["边际钝化"] = q1 <= q0
    out["高位停留"] = _stay_len(pl, PEAK_HI_Q) >= PEAK_STAY_N
    d1 = abs(series[-1][1] - series[-2][1]) if len(series) >= 2 else None
    d0 = abs(series[-2][1] - series[-3][1]) if len(series) >= 3 else None
    if d1 is None or d0 is None:
        out["推进受阻"] = None
    else:
        out["推进受阻"] = d1 < d0
    done, cur_hi, stay = _exit_lag(pl)
    fin = [x for x in done if x is not None]
    if len(fin) < 2:
        out["退出缓慢"] = None
    elif cur_hi:
        out["退出缓慢"] = stay > (sum(fin) / len(fin))
    else:
        out["退出缓慢"] = fin[-1] > (sum(fin[:-1]) / len(fin[:-1]))
    return out


def _window_ok(pl):
    """近 PEAK_LOOKBACK 日窗口内观测是否够数（不满窗口→分位不可比）。

    ★必须要求**满窗**而不是「有 5 个观测就算」：实测 5 个组主各有 34 个观测
    （满窗 20），而 159901 只有 14 个——用 14 个观测算出的 90% 分位与用 20 个
    观测算出的 90% 分位不是同一把尺子，摆在同一张卡上等于用两个口径给结论。
    不满窗一律「样本不足」显示「—」，不用不足窗口的值冒充可比读数。
    """
    return bool(pl) and pl[-1][3] is not None and pl[-1][3] >= PEAK_LOOKBACK


def peak_state(series):
    """定价高峰状态（方案 v1.1 第三节 3）：近 20 日分位，样本不足显示「—」。

    返回 (状态, 当日百分位)。状态取值：无高峰／局部升温／高峰／显著高峰／
    高峰停留／高峰回落／样本不足。
    ★高峰只表示「拐点风险预判升温」，方向由哪类保费主导决定（见 pred_type），
      本函数不输出顶部底部结论，也不输出方向。
    """
    if len(series) < PEAK_MIN_N:
        return "样本不足", None
    pl = _roll_pctiles(series)
    q = pl[-1][2]
    if q is None or not _window_ok(pl):
        return "样本不足", None
    if q < PEAK_MID_Q:
        return ("高峰回落" if _recent_had_high(pl, PEAK_HI_Q) else "无高峰"), q
    if (_stay_len(pl, PEAK_HI_Q) >= PEAK_STAY_N
            and _stay_len(pl, PEAK_VHI_Q) >= PEAK_STAY_N):
        return "高峰停留", q
    if q >= PEAK_VHI_Q:
        return "显著高峰", q
    if q >= PEAK_HI_Q:
        return "高峰", q
    return "局部升温", q


def crowd_state(series, proxy=None):
    """预判拥挤状态（方案 v1.1 第三节 4 核心修订）。

    返回 (状态, 已成立维度列表)。**不是仓位拥挤、不是「很多人看跌」、
    不是反向信号**；描述的是某类未来状态的定价在边际上推不动、退不快。
    显著拥挤需 ≥95% 分位连续停留 + 推进受阻 + 退出缓慢（三者都得是 True，
    None 不算成立）；预判拥挤需 ≥90% 连续停留 + 边际钝化。
    样本 <PEAK_MIN_N 或代理弱（弱代理的分位不代表该标的自身定价）→ 样本不足。
    """
    if len(series) < PEAK_MIN_N or proxy == "弱":
        return "样本不足", []
    pl = _roll_pctiles(series)
    q = pl[-1][2]
    if q is None or not _window_ok(pl):
        return "样本不足", []
    fl = _crowd_flags(series, pl)
    dims = [k for k, v in fl.items() if v is True]
    if (q >= PEAK_VHI_Q
            and _stay_len(pl, PEAK_VHI_Q) >= PEAK_STAY_N
            and fl.get("推进受阻") is True and fl.get("退出缓慢") is True):
        return "显著拥挤", dims
    if (q >= PEAK_HI_Q and _stay_len(pl, PEAK_HI_Q) >= PEAK_STAY_N
            and fl.get("边际钝化") is True):
        return "预判拥挤", dims
    if q < PEAK_MID_Q and _recent_had_high(pl, PEAK_HI_Q):
        return "拥挤松动", dims
    if q >= PEAK_MID_Q:
        return "局部升温", dims
    return "无拥挤", dims


def pred_type(tiers, states):
    """预判类型（方案 v1.1 第三节 4 末）：方向由哪类保费主导，未定时必须写明。

    tiers／states＝五项（整体保费／下跌保费／上涨保费／下跌溢价／上涨溢价）
    的档位与日变化态。档位为「略贵／正溢价」记为该项处于高位付费状态，
    日变化为 up 记为正在加付。下跌端（下跌保费＋下跌溢价）主导 → 下行尾部；
    上涨端主导 → 上行尾部；双端同高 → 双向波动；只有整体保费高而两侧方向
    溢价近零 → 方向未定（波动预判，不映射方向）。都不高 → 无。
    """
    hot = [t in ("略贵", "正溢价") for t in tiers]
    down = hot[1] or hot[3]
    up = hot[2] or hot[4]
    if down and up:
        return "双向波动"
    if down:
        return "下行尾部"
    if up:
        return "上行尾部"
    if hot[0]:
        return "方向未定"
    return "无"


def alert_level(peak, crowd, states, source, proxy, n_sample):
    """警报等级（方案 v1.1 第三节 5，按优先级自上而下取第一个成立项）。

    返回 (等级, 使用方式)。优先级：证据不足 > 显著拥挤 > 预判拥挤 >
    防御升温 > 观察 > 拥挤松动 > 静默。
    证据不足＝无自身读数且代理弱，或样本 <PEAK_MIN_N（此时不升级任何警报）。
    上涨侧的「防御升温」文案是「上涨敞口预判升温」，不叫看涨（由句式层落地）。
    """
    if (source == "无读数" and proxy == "弱") or n_sample < PEAK_MIN_N:
        return "证据不足", "仅作复盘"
    if crowd == "显著拥挤" and source in ("自身读数", "组主代理·强"):
        return "显著拥挤", "触发检查清单"
    if crowd == "预判拥挤":
        return "预判拥挤", "触发检查清单"
    dn = states[1] == "up" or states[3] == "up"
    up = states[2] == "up" or states[4] == "up"
    both = states[0] == "up" and dn
    if dn or up or both:
        return "防御升温", "观察"
    if any(s == "up" for s in states):
        return "观察", "观察"
    if crowd in ("拥挤松动", "高峰回落") or peak == "高峰回落":
        return "拥挤松动", "观察"
    return "静默", "静默"


def owner_alert_profile(hist, cur_rec, prev_rec, source, proxy):
    """把五项保费的判据打包成一组结论（结论层与折叠区共用同一入口）。

    返回 {项名: {peak, peak_q, crowd, crowd_dims, pct, state, tier}}，
    项名与 _FOLLOW_COLS 逐字一致，保证卡片上下用的是同一套词、同一个数。
    任何一项历史读取失败只让该项为 None，不牵连其余四项。
    """
    owner = str(cur_rec.get("code") or "")
    tiers = _owner_tiers(cur_rec)
    states = _owner_states(cur_rec, prev_rec)
    out = {}
    n_obs = []
    for k, lbl in enumerate(_FOLLOW_COLS):
        try:
            ser = _owner_series(hist, owner, k) if hist is not None else []
            pk, pq = peak_state(ser)
            cw, dims = crowd_state(ser, proxy)
        except Exception:                       # noqa: BLE001
            pk, pq, cw, dims = "样本不足", None, "样本不足", []
        n_obs.append(len(ser))
        out[lbl] = {"peak": pk, "peak_q": pq, "crowd": cw, "crowd_dims": dims,
                    "pct": tiers[k], "state": states[k], "dir": k}
    out["_n_obs"] = n_obs
    return out

# ---- 防御预判警报器界面层（v0.1.9，方案 v1.1 第四、五节）----
# ★定位：默认只给结论（顶部四卡＋每组警报卡＋成员标签串），原数据全部折叠到
#   「证据详情」。结论层与折叠区**调用同一套判据函数**，不另写第二套阈值。
# ★文案红线：结论层禁出现方向判断词与「确认／兑现／跟随率／仓位拥挤」；
#   持平一律叫「预判未更新」；「拥挤」必须带「预判」二字。
EXTRA_CSS_V11 = """
/* v0.1.9 结论卡：默认视图，原数据折叠 */
.cards{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:16px}
.card{flex:1 1 240px;background:#151a22;border:1px solid #232b38;
      border-radius:8px;padding:11px 13px}
.card .ct{font-size:11px;color:#7f8899;margin-bottom:5px}
.card .cl{font-size:15px;font-weight:600;color:#e8edf5;margin-bottom:5px}
.card .cx{font-size:12px;color:#b6bfcc;line-height:1.7}
.card .ce{font-size:11px;color:#7f8899;margin-top:6px;line-height:1.6}
.lv-alert{border-color:#7a3b3b}
.lv-warn{border-color:#6a5a2e}
.lv-calm{border-color:#2c3648}
.alert{background:#171d27;border-left:3px solid #3a5f8a;padding:9px 13px;
       margin:0 0 8px}
.alert .at{font-size:14px;font-weight:600;color:#e8edf5}
.alert .ax{font-size:12.5px;color:#c3ccd9;margin-top:4px;line-height:1.75}
.alert .ah{font-size:11.5px;color:#9aa4b5;margin-top:4px;line-height:1.7}
.alert .au{font-size:11.5px;color:#8a93a3;margin-top:4px}
.tg{display:inline-block;padding:1px 7px;border-radius:9px;font-size:11px;
    border:1px solid #2c3648;color:#b6bfcc;background:#171d27;margin:1px 4px 1px 0}
.tg-src{border-color:#3a5f8a;color:#8ab4ff;background:#16233a}
.tg-na{color:#6f7889}
.ev{margin-top:6px}
.ev table{margin:6px 0}
/* v0.1.9 历史路径背景折叠块（原「组内跟随度」默认展开，改折叠后需样式） */
details.path{margin-top:6px}
details.path>summary{cursor:pointer;font-size:12px;color:#8ab4ff;
                     padding:4px 0;list-style:none}
details.path>summary::-webkit-details-marker{display:none}
details.path>summary::before{content:"▸ ";color:#5c6a80}
details.path[open]>summary::before{content:"▾ "}
details.path[open]>summary{color:#b6bfcc}
"""

# 警报等级 → 卡片强调边框类（只区分「需要留意／静默」，不编码方向）
_ALERT_CLS = {"显著拥挤": "lv-alert", "预判拥挤": "lv-alert",
              "防御升温": "lv-warn", "拥挤松动": "lv-warn", "观察": "lv-warn",
              "证据不足": "lv-calm", "静默": "lv-calm"}
# 警报等级优先级（方案第三节 5：数值小＝优先级高，取组内最热项时用）
_ALERT_ORDER = ("证据不足", "显著拥挤", "预判拥挤", "防御升温", "观察",
                "拥挤松动", "静默")
# 保费变化态 → 结论层用词（持平叫「预判未更新」，不叫跟随）
_STATE_WORD = {"up": "走贵", "down": "走便宜", "flat": "预判未更新",
               "solo": "无对照", "na": "缺值"}
_PREM_CN = ("整体保费", "下跌保护保费", "上涨敞口保费",
            "下跌尾部额外定价", "上涨尾部额外定价")
_SRC_LABEL = {"自身读数": "自身读数", "组主代理": "组主代理",
              "无读数": "无读数"}
# 计数串固定呈现顺序（按语义热度排，不用字典序——字典序会把「强10」排到
# 「中12、弱24」后面，验收清单要求按强／中／弱逐档核对）
_FUND_ORDER = ("配合", "背离", "无信号", "缺值")
_PEAK_ORDER = ("显著高峰", "高峰停留", "高峰", "高峰回落", "局部升温",
               "样本不足", "无高峰")
_CROWD_ORDER = ("显著拥挤", "预判拥挤", "拥挤松动", "局部升温", "无拥挤",
                "样本不足")
_PROXY_ORDER = ("强", "中", "弱", "缺")


def _ordered(cnt, order):
    """把计数按给定语义顺序拼成「标签N」串；计数为 0 的档不硬凑。"""
    return "、".join(f"{k}{cnt[k]}" for k in order if cnt.get(k)) or "无"


def evidence_grade(source, proxy):
    """证据强度四档（方案第四节卡片第四张＋成员标签末位）。

    自身读数＝证据充分；组主代理按代理强度分档（强／中＝证据中等，
    弱＝证据偏弱）；无读数＝证据不足。代理为 None（无从判断）时按「证据
    偏弱」处理，不当成强证据，也不静默省略。
    """
    if source == "自身读数":
        return "证据充分"
    if source == "无读数":
        return "证据不足"
    if proxy == "强":
        return "证据充分"
    if proxy in ("中",):
        return "证据中等"
    return "证据偏弱"


def member_tags(source, proxy, states, fund):
    """成员行标签串（v1.2 第四节）：来源·代理｜资金｜组主方向(一次)｜证据。

    成员无自身期权，方向标签必须冠「组主」并带「代理」，且不重复组卡「今天」
    行的逐项走贵/走便宜——只给侧别升温摘要，当前档位看组卡。自身读数行（组主
    本人）不带代理。白字不上色，不含方向结论与买卖语义。
    """
    src = _SRC_LABEL.get(source, source)
    tg = [f'<span class="tg tg-src">{src}'
          + (f'·代理{proxy}' if proxy else "") + "</span>"]
    tg.append(f'<span class="tg">资金{fund}</span>')
    dn = states[1] == "up" or states[3] == "up"
    up = states[2] == "up" or states[4] == "up"
    if dn and up:
        side = "双向升温"
    elif dn:
        side = "下跌侧升温"
    elif up:
        side = "上涨侧升温"
    elif states[1] == "down" and states[2] == "down":
        side = "双侧保费回落"
    elif all(s in ("na", "solo") for s in states):
        side = "缺值／无对照"
    else:
        side = "预判未更新"
    if source == "组主代理":
        pw = f"组主：{side}（代理）"
    elif source == "无读数":
        pw = "无保费读数"
    else:
        pw = side
    tg.append(f'<span class="tg">{pw}</span>')
    g = evidence_grade(source, proxy)
    tg.append(f'<span class="tg{" tg-na" if g in ("证据不足", "证据偏弱") else ""}">'
              f'{g}</span>')
    return "".join(tg)


def _ev_cells(r, p, has_opt):
    """折叠区数值行：复用主表单元格函数本体，口径与旧版逐字一致。

    ★不另写格式化：cell_px/cell_mainnet/cell_bet 是既有同源实现，结论层与
      折叠区共用它们，才不会出现「同一个数两种说法」。
    """
    def gv(f):
        """取当日字段值。"""
        return r.get(f)

    def pv(f):
        """取前一日字段值（无前一日数据时返回空）。"""
        return p.get(f) if p is not None else None

    close = gv("close")
    _ct, chg_st = price_state(gv("chg"))
    _st, sh_st = tri_state(gv("share"), pv("share"), SHARE_DEAD)
    out = []
    if close is None or pd.isna(close):
        out.append('<td class="num na">—</td>')
    else:
        out.append(cell_px(f"{float(close):.3f}", chg_st,
                           lambda v: f'{v} <span class="sub">{_ct}</span>'))
    sh_cur = gv("share")
    if sh_cur is None or pd.isna(sh_cur):
        out.append('<td class="num na">—</td>')
    else:
        delta = ""
        try:
            if pv("share") is not None and not pd.isna(pv("share")):
                delta = f"{float(sh_cur) - float(pv('share')):+.2f}亿份"
        except (TypeError, ValueError):
            delta = ""
        out.append(cell_px(f"{float(sh_cur):.2f}亿", sh_st,
                           lambda v, d=delta: f'{v} <span class="sub">{d}</span>'))
    out.append(cell_mainnet(gv("mainnet")))
    if has_opt:
        out.append(cell_bet(gv("near_otm_put_iv"), pv("near_otm_put_iv"), "put"))
        out.append(cell_bet(gv("near_otm_call_iv"), pv("near_otm_call_iv"), "call"))
    else:
        out.append('<td class="num na">—</td><td class="num na">—</td>')
    return "".join(out)


def evidence_details(r, p, has_opt, basis):
    """「证据详情」折叠区：原五项保费／现货／份额／主力净比／押注／重叠率／公式。

    折叠不等于删除——读数、档位、公式全部留着，只是不占默认视图。
    v0.1.9 定稿补全：v0.1.7 的组主五项估值汇总条（premium_band）位置从组头
    移入本折叠区，判据、缺值「—」、前日缺「无对照」与白字纪律一字未动；
    成员行无自身期权故不出条（组主是本组唯一保费来源）。
    """
    head = ('<tr><th>现货现价<br><span class="sub">价格涨跌</span></th>'
            '<th>份额变化</th>'
            '<th>主力净比<br><span class="sub">主力净额÷自由流通市值</span></th>'
            '<th>下跌恐慌押注<br><span class="sub">近月虚值认沽隐含波动率</span></th>'
            '<th>上涨押注<br><span class="sub">近月虚值认购隐含波动率</span></th></tr>')
    return ('<details class="ev"><summary>展开证据详情（原保费读数／现货／份额'
            '／主力净比／押注／重叠依据）</summary>'
            f'<div class="dtl">{basis}</div>'
            + (premium_band(r, p) if has_opt else "")
            + f'<table><thead>{head}</thead><tbody><tr>'
            + _ev_cells(r, p, has_opt) + "</tr></tbody></table>"
            + _other_info(r, p, has_opt) + "</details>")


def _prem_line(prof):
    """五项保费的结论句片段：把「哪一项在走贵／处于高位」说成一句人话。"""
    hot = [_PREM_CN[k] for k, lbl in enumerate(_FOLLOW_COLS)
           if prof[lbl]["pct"] in ("略贵", "正溢价")]
    add = [_PREM_CN[k] for k, lbl in enumerate(_FOLLOW_COLS)
           if prof[lbl]["state"] == "up"]
    pause = [_PREM_CN[k] for k, lbl in enumerate(_FOLLOW_COLS)
             if prof[lbl]["state"] == "flat"]
    bits = []
    if add:
        bits.append("、".join(add) + "在走贵")
    if hot:
        bits.append("、".join(hot) + "处于偏高的绝对水平")
    if pause:
        bits.append("、".join(pause) + "预判未更新（防御定价暂停）")
    return "；".join(bits) or "五项保费均无明显变化"


def _dim_line(dims):
    """拥挤维度披露：只说已成立的可观测维度，未成立的不写。"""
    return "、".join(dims) if dims else "未见高位停留／边际钝化／推进受阻／退出缓慢"


def peak_crowd_line(prof):
    """定价高峰与拥挤状态的一句人话（结论卡第二张与组卡共用）。"""
    pk = [prof[lbl]["peak"] for lbl in _FOLLOW_COLS]
    cw = [prof[lbl]["crowd"] for lbl in _FOLLOW_COLS]
    def pick(seq, order):
        """按优先级取最热的一项状态。"""
        for o in order:
            if o in seq:
                return o
        return seq[0]
    p = pick(pk, ("高峰停留", "显著高峰", "高峰", "高峰回落", "局部升温",
                  "样本不足", "无高峰"))
    c = pick(cw, ("显著拥挤", "预判拥挤", "拥挤松动", "样本不足", "局部升温",
                  "无拥挤"))
    dims = sorted({d for lbl in _FOLLOW_COLS
                   for d in prof[lbl]["crowd_dims"]},
                  key=lambda x: ("高位停留", "边际钝化", "推进受阻",
                                 "退出缓慢").index(x))
    return p, c, dims

def _chg_phrase(prof, k):
    """第 k 项的变化短语：走贵/走便宜后必须跟当前档位（v1.2 第三节规则）。

    档位取 prof[lbl]["pct"]（ratio_val_label/prem_state_label 同源），不另写
    比较。变化方向与当前档位相反时用「当前仍X」，消除「走贵＝已经很贵」歧义。
    """
    lbl = _FOLLOW_COLS[k]
    st = prof[lbl]["state"]
    tier = prof[lbl]["pct"]
    name = _PREM_CN[k]
    if st == "up":
        w = "走贵"
    elif st == "down":
        w = "走便宜"
    elif st == "flat":
        return f"{name}预判未更新"
    elif st == "solo":
        return f"{name}无对照"
    else:
        return f"{name}缺值"
    if tier in ("—", None, ""):
        return f"{name}{w}（当前缺值）"
    still = ((st == "up" and tier in ("偏便宜", "负溢价"))
             or (st == "down" and tier in ("略贵", "正溢价")))
    return f"{name}{w}（当前{'仍' if still else ''}{tier}）"


def _today_line(prof):
    """「今天」行：只写变化（v1.2 第三节）。走贵/走便宜逐项带当前档位；
    未变化项汇总一句，不逐项罗列，避免一段话塞太多。"""
    chg = [_chg_phrase(prof, k) for k in range(5)
           if prof[_FOLLOW_COLS[k]]["state"] in ("up", "down")]
    n_flat = sum(1 for k in range(5)
                 if prof[_FOLLOW_COLS[k]]["state"] == "flat")
    n_na = sum(1 for k in range(5)
               if prof[_FOLLOW_COLS[k]]["state"] in ("na", "solo"))
    bits = []
    if chg:
        bits.append("，".join(chg))
    if n_flat:
        bits.append(f"其余{n_flat}项预判未更新" if chg
                    else f"{n_flat}项预判未更新（防御定价暂停）")
    if n_na:
        bits.append(f"{n_na}项缺值／无对照")
    return "；".join(bits) or "五项保费均无明显变化（预判未更新）"


def _now_line(prof, pk, cw):
    """「现在」行：只写水平（v1.2 第三节）。五项按档位归组一句，不再堆
    「处于偏高的绝对水平」；高峰/拥挤放句尾，样本不足写「窗口不足暂不判定」。"""
    groups = {}
    for k in range(5):
        t = prof[_FOLLOW_COLS[k]]["pct"] or "—"
        groups.setdefault(t, []).append(_PREM_CN[k])
    order = ("略贵", "正溢价", "接近合理", "近零", "偏便宜", "负溢价", "—")
    bits = []
    for t in order:
        if t in groups:
            names = "、".join(groups[t])
            bits.append(f"{names}缺值" if t == "—" else f"{names}{t}")
    if pk == "样本不足" and cw == "样本不足":
        tail = "分位窗口不足，高峰／拥挤暂不判定"
    elif pk == "无高峰" and cw == "无拥挤":
        tail = "无高峰、无拥挤"
    else:
        pk_w = "窗口不足暂不判定" if pk == "样本不足" else pk
        cw_w = "窗口不足暂不判定" if cw == "样本不足" else cw
        tail = f"高峰：{pk_w}；预判拥挤：{cw_w}"
    return "，".join(bits) + "；" + tail


def _why_line(al, use, states, fund, pk, cw):
    """「为什么」行（v1.2 第三/七节）：写真实升级条件，不自由发挥。

    冷却观察（use 带「24小时」）写冷却原因；普通观察写「有变化但未达升级
    条件」；理由全部基于实测 states/fund，不照抄方案例文。尾句保留合规声明。
    """
    if al == "观察" and "24小时" in str(use):
        return ("有变化，但同类型警报昨日已触发，24小时内不升级；"
                "不是没变化，也不是方向信号。未兑现，不构成方向判断")
    if al == "观察":
        return (f"有变化，但资金{fund}，未达到「防御升温／预判拥挤」的升级条件"
                "（需多项同向走贵＋自身读数／强代理＋资金或期限配合）；"
                "不是没变化，也不是方向信号。未兑现，不构成方向判断")
    if al == "静默":
        return "五项保费均无明显变化，未触发任何升级条件；不构成方向判断"
    if al == "证据不足":
        return ("分位窗口不足或代理偏弱，本组结论仅作背景，不升级警报；"
                "未兑现，不构成方向判断")
    if al == "防御升温":
        return (f"保费同向走贵且证据达标，资金{fund}；触发检查清单，"
                "这是预判温度提示，不是方向判断，也不是买卖信号")
    if al in ("预判拥挤", "显著拥挤"):
        return ("高分位连续停留、边际推进受阻、退出缓慢，触发检查清单；"
                "「拥挤」是预判定价的动态堵塞状态，不是仓位拥挤、不是反向信号，"
                "未兑现，不构成方向判断")
    if al == "拥挤松动":
        return ("从高位回落或持平后走便宜，先观察；不是反向信号，"
                "未兑现，不构成方向判断")
    return f"{al}；未兑现，不构成方向判断"


def _caliber_details(mix_n, mix_d):
    """「口径说明」折叠块（v1.2 第二/五节）：统计口径移出默认视图。

    数字全动态实测（mix_n/mix_d 由 render 传入），不写死；阈值引用同源常量，
    不另写第三套。复用 details.path 样式，默认闭合，不占默认视图。
    """
    return ('<details class="path"><summary>口径说明（折叠·统计口径与阈值，'
            '默认不看）</summary><div class="bt">'
            f'① 证据混合：组×成员「方向侧」配对共 {mix_d} 格，'
            f'档位两端同现（一高一低、证据互相抵消）{mix_n} 格，归「仅作复盘」；'
            '任一端缺值不计入分母。'
            f'② 分位窗口：近 {PEAK_LOOKBACK} 日分位，'
            f'{PEAK_MID_Q:.0%}–{PEAK_HI_Q:.0%} 局部升温、≥{PEAK_HI_Q:.0%} 高峰、'
            f'≥{PEAK_VHI_Q:.0%} 显著高峰；连续 ≥{PEAK_STAY_N} 日高峰为高峰停留；'
            f'观测不足 {PEAK_LOOKBACK} 日按「样本不足」降级，只降级不失效。'
            '③ 预判拥挤＝高位停留＋边际钝化＋推进受阻＋退出缓慢的动态堵塞状态，'
            '不是仓位拥挤、不是反向信号；四维观测口径见页脚。'
            '④ 冷却：同标的同类型警报连续触发，24 小时内降级为「观察」（不升级）。'
            f'⑤ 资金死区：份额日变化 {FUND_SHARE_DEAD:.1%}、'
            f'主力净比 {FUND_MAIN_DEAD:.2f} 个百分点；缺值显示「—」，不补齐。'
            f'⑥ 代理强度：重叠覆盖率 &gt;{PROXY_STRONG:.0%} 强、'
            f'{PROXY_MID:.0%}–{PROXY_STRONG:.0%} 中、&lt;{PROXY_MID:.0%} 弱；'
            '弱代理不升级警报。'
            '⑦ 五项保费公式、比值 0.98/1.02 档位与溢价正负近零规则见页脚'
            '「估值标签口径」，结论层与折叠区同源。'
            '</div></details>')


def group_alert_card(gname, gcode, prof, source, proxy, states, fund,
                     n_members, mix_note, verdict=None, proxy_tags=None):
    """组级结论卡（v1.2 第三节五行模板）：状态标题／今天＝变化／现在＝水平／
    为什么＝升级条件／证据＋下一步。

    判据不动：verdict＝(高峰,拥挤,维度,警报,使用方式) 由 build_group_data 统一
    算好（含 24 小时冷却），必须接收不重算；缺省退回自算（单测路径）。当前档位
    取 prof[lbl]["pct"]（与折叠区同源）。proxy_tags 可选，用于证据行代理三档计数。
    """
    try:
        if verdict:
            pk, cw, dims, al, use = verdict
        else:
            pk, cw, dims = peak_crowd_line(prof)
            n_obs = prof.get("_n_obs") or []
            n_sample = min(n_obs) if n_obs else 0
            al, use = alert_level(pk, cw, states, source, proxy, n_sample)
        n_obs = prof.get("_n_obs") or []
        n_sample = min(n_obs) if n_obs else 0
        pt = pred_type([prof[lbl]["pct"] for lbl in _FOLLOW_COLS], states)
        side = ("下行尾部" if pt == "下行尾部" else
                "上行尾部" if pt == "上行尾部" else
                "双向波动" if pt == "双向波动" else "方向未定")
        status = al + (("（不升级）" if al in ("观察", "静默", "证据不足") else
                        "（触发检查清单）" if al in ("防御升温", "预判拥挤",
                                                    "显著拥挤") else ""))
        if al in ("防御升温", "预判拥挤", "显著拥挤"):
            status = f"{al}·{side}" + ("（触发检查清单）"
                                       if al in ("预判拥挤", "显著拥挤")
                                       else "（观察）")
        why_tag = ("为什么只是观察" if al in ("观察", "证据不足") else
                   "为什么静默" if al == "静默" else "为什么触发")
        L = [f'<div class="alert {_ALERT_CLS.get(al, "lv-calm")}">']
        L.append(f'<div class="at">{gname}（{gcode}）｜状态：{status}</div>')
        L.append(f'<div class="ax"><b>今天</b>：{_today_line(prof)}。</div>')
        L.append(f'<div class="ax"><b>现在</b>：{_now_line(prof, pk, cw)}。</div>')
        L.append(f'<div class="ah"><b>{why_tag}</b>：'
                 f'{_why_line(al, use, states, fund, pk, cw)}。</div>')
        pc = ""
        if proxy_tags:
            cnt = Counter(t or "缺" for t in proxy_tags)
            pc = ("；代理" + _ordered(cnt, _PROXY_ORDER))
        if n_sample >= PEAK_LOOKBACK:
            win = f"分位窗口{n_sample}日，五项可算"
        else:
            win = (f"分位窗口{n_sample}日，不足满窗{PEAK_LOOKBACK}日，"
                   "高峰／拥挤暂不判定")
        ev = (f'<b>证据</b>：{_SRC_LABEL.get(source, source)}'
              + (f'·代理{proxy}' if proxy else "")
              + f'；成员{n_members}只{pc}；资金{fund}；{win}。')
        if mix_note:
            ev += f"<br>{mix_note}"
        nxt = use
        if al in ("预判拥挤", "显著拥挤"):
            nxt += "，不把拥挤当反向信号"
        elif al in ("观察", "防御升温", "拥挤松动"):
            nxt += "，不把单日变化当方向依据"
        L.append(f'<div class="au">{ev}<br><b>下一步</b>：{nxt}。</div></div>')
        return "".join(L)
    except Exception as e:                      # noqa: BLE001
        return (f'<div class="alert lv-calm"><div class="at">{gname}（{gcode}）'
                '<span class="warn">⚠ 本组警报结论本次未能生成'
                f'（{type(e).__name__}）</span></div>'
                "<div class='ax'>如实披露，不以估算或占位结论填充；"
                "原始读数见下方证据详情。</div></div>")

EXTRA_CSS_PLAIN = """
/* v0.1.11 人话解读块：浅底色＋左侧色条，与 alert 区分 */
details.plain{margin:0 0 10px;background:#1c2430;border-left:3px solid #5f8a7a;
              border-radius:0 6px 6px 0;padding:8px 13px}
details.plain>summary{cursor:pointer;font-size:13px;font-weight:600;
                      color:#cfe3d8;list-style:none}
details.plain>summary::-webkit-details-marker{display:none}
details.plain>summary::before{content:"▾ ";color:#5f8a7a}
details.plain .plain-body{font-size:12.5px;color:#c3ccd9;line-height:1.8;
                          margin-top:6px}
details.plain .plain-body p{margin:6px 0}
"""


def plain_interpret(date, gname, gcode, prof, states, fund, verdict, r, p,
                    mix_n=0, mix_d=0, proxy_tags=None):
    """组主人话解读块（v1.3 五段式，默认展开）：把当天数据讲成市场故事。

    ★纯解读层：verdict＝(高峰,拥挤,维度,警报,使用方式) 必须由 build_group_data
    传入（含冷却后等级），禁重算；五项状态/档位取 prof[lbl]['state'/'pct']，
    states 仅作 prof 缺项时的同源兜底；PCR/偏度/平值IV 复用 tri_state 本体
    （与证据详情同一套判据函数，不另写阈值）。
    ★文案红线：动机只写「可能是…只是推测，不是事实」；不输出方向结论、
    不作买卖信号；否定式免责句允许；「看跌保险/看涨端/追着买看跌」是产品
    名词，裸「看跌/看涨」当方向判断禁止。数字全动态（份额亿份/主力百分点/
    现货百分比），缺值如实「今天没有读到」，solo 标「无对照」不反推。
    ★fail-soft：任何异常返回「未能生成」披露块，绝不抛出（run 是 fail-soft，
    抛异常＝整张卡静默不生成）。
    """
    try:
        pk, cw, dims, al, use = verdict
        prof = prof or {}

        def it(k):
            d = prof.get(_FOLLOW_COLS[k]) or {}
            st_ = d.get("state") or (
                states[k] if states and k < len(states) else "na")
            return st_, d.get("pct", "—")

        def gv(k):
            return r.get(k)

        def pv(k):
            return p.get(k) if p is not None else None

        def st(k):
            return tri_state(gv(k), pv(k))[1]

        def wall_txt(v):
            f = _as_float(v)
            return None if f is None else f"{f:.2f}"

        ho = _as_float(gv("has_option"))
        has_opt = ho is not None and ho == 1
        chg_v = _as_float(gv("chg"))
        share_c, share_p = _as_float(gv("share")), _as_float(pv("share"))
        mn = _as_float(gv("mainnet"))
        o_st, o_tier = it(0)
        d_st, d_tier = it(1)
        dp_st, dp_tier = it(3)
        up_st, up_tier = it(4)
        pcr_st, vol_st = st("near_pcr"), st("near_pcr_vol")
        skew_st = st("near_skew")
        atm_st = st("near_atm_iv")
        ws = gv("near_wall_state")
        defense_warm = dp_st == "up" and dp_tier == "正溢价"

        # ── 段1 时间地点主角 ──
        p1 = (f"{date}，{gname}（{gcode}）这个组，"
              + ("组主自己读到期权数据。" if has_opt else
                 "组主今天没有自身期权读数，下面只按已有读数解释。"))

        # ── 段2 今天发生了什么（现货/份额/主力＋普通/看跌/更远端保险）──
        s1 = []
        if chg_v is None:
            s1.append("今天没有读到现货涨跌")
        elif chg_v > 0:
            s1.append(f"当天现货涨{abs(chg_v):.2f}%")
        elif chg_v < 0:
            s1.append(f"当天现货跌{abs(chg_v):.2f}%")
        else:
            s1.append("当天现货基本持平")
        if share_c is not None and share_p is not None:
            dshare = share_c - share_p
            sh_st = tri_state(share_c, share_p, FUND_SHARE_DEAD)[1]
            if sh_st == "up":
                s1.append(f"份额多了{abs(dshare):.2f}亿份")
            elif sh_st == "down":
                s1.append(f"份额少了{abs(dshare):.2f}亿份")
            else:
                s1.append("份额与昨天基本持平")
        else:
            s1.append("今天没有读到份额对照")
        if mn is None:
            s1.append("主力净比无读数")
        else:
            s1.append(f"主力净比{mn:+.2f}%")
        fund_word = {"配合": "资金面算配合", "背离": "资金面出现背离",
                     "无信号": "资金面没有明显信号",
                     "缺值": "资金读数缺值"}.get(fund, "资金读数缺值")
        sent1 = "，".join(s1) + "，" + fund_word + "。"

        def chg_suffix(st_):
            return {"up": "，比昨天贵", "down": "，比昨天便宜",
                    "flat": "，预判未更新",
                    "solo": "（今天有读数、无对照）", "na": ""}.get(st_, "")

        o_base = {"偏便宜": "普通保险不贵",
                  "接近合理": "普通保险定价接近合理",
                  "略贵": "普通保险略贵"}.get(o_tier)
        s2 = ("今天没有读到普通保险" if o_base is None
              else o_base + chg_suffix(o_st))
        d_base = {"偏便宜": "看跌保险绝对也不贵",
                  "接近合理": "看跌保险绝对定价接近合理",
                  "略贵": "看跌保险绝对定价略贵"}.get(d_tier)
        s2 += ("；今天没有读到看跌保险" if d_base is None
               else "；" + d_base + chg_suffix(d_st)) + "。"
        if dp_st == "up":
            if dp_tier == "正溢价":
                s3 = "但更远端的看跌保险相对变贵，额外要价在变大"
            elif dp_tier == "近零":
                s3 = "更远端看跌保险的额外要价微微变大"
            else:
                s3 = "更远端看跌保险的相对定价在回升，但仍处于折价"
        elif dp_st == "down":
            s3 = "更远端看跌保险的额外要价在收窄"
        elif dp_st == "flat":
            s3 = "更远端看跌保险的额外要价与昨天基本持平（预判未更新）"
        elif dp_st == "solo":
            s3 = "更远端看跌保险今天有读数、无对照"
        else:
            s3 = "今天没有读到更远端看跌溢价"
        if up_st == "up" and up_tier == "近零":
            s3 += "，看涨端也微微变贵，不是单边押跌"
        elif up_st == "up":
            s3 += "，看涨端的额外要价也在变大"
        elif up_st == "down":
            s3 += "，看涨端的额外要价在收窄"
        elif up_st == "flat":
            s3 += "，看涨端预判未更新"
        elif up_st == "solo":
            s3 += "，看涨端今天有读数、无对照"
        else:
            s3 += "，今天没有读到看涨端溢价"
        p2 = sent1 + s2 + s3 + "。"

        # ── 段3 这些现象代表什么（每句只在对应状态成立时输出）──
        mean = []
        if defense_warm:
            mean.append("有人愿意为「跌得比大家当前预期更深」多掏钱，"
                        "深度下跌的防御需求在升温")
        elif dp_st == "up":
            mean.append("更远端看跌端的要价微微变大，防御痕迹存在但不强")
        if atm_st == "down" and o_tier == "偏便宜":
            mean.append("普通未来涨跌预期在降，最近实际涨跌很猛，"
                        "所以普通保险显得便宜")
        elif atm_st == "up":
            mean.append("普通未来涨跌预期在上升")
        if pcr_st == "up" and vol_st == "down":
            mean.append("存量上慢慢加看跌保护，当天没有追着买看跌")
        elif pcr_st == "up" and vol_st == "up":
            mean.append("存量与当天成交都在偏向看跌保护")
        elif pcr_st == "down" and vol_st == "up":
            mean.append("存量看跌保护在减少，但当天成交在追着买看跌")
        elif pcr_st == "down" and vol_st == "down":
            mean.append("存量与当天成交的看跌保护都在退")
        elif pcr_st == "up":
            mean.append("存量看跌持有量在增加")
        elif pcr_st == "down":
            mean.append("存量看跌持有量在减少")
        if skew_st == "down":
            mean.append("看跌相对看涨的贵度没有继续拉大")
        elif skew_st == "up":
            mean.append("看跌相对看涨的贵度在拉大")
        if ws == "钉区间":
            lo, hi = wall_txt(gv("near_put_wall")), wall_txt(gv("near_call_wall"))
            if lo and hi:
                mean.append(f"现货目前处在{lo}到{hi}的挂单密集区里，"
                            "这是挂单结构，不是方向结论")
        elif ws == "破CallWall":
            hi = wall_txt(gv("near_call_wall"))
            if hi:
                mean.append(f"现货已突破挂单密集区上沿{hi}，"
                            "只陈述挂单结构事实，不是方向结论")
        elif ws == "破PutWall":
            lo = wall_txt(gv("near_put_wall"))
            if lo:
                mean.append(f"现货已跌破挂单密集区下沿{lo}，"
                            "只陈述挂单结构事实，不是方向结论")
        if fund == "配合":
            if (mn is not None and mn > 0 and share_c is not None
                    and share_p is not None and share_c > share_p):
                mean.append("份额和主力同向偏正，但不能证明大资金")
            else:
                mean.append("份额和主力同向偏负，资金在退，同样不能证明大资金意图")
        elif fund == "背离":
            mean.append("份额和主力方向相反，资金痕迹背离，读不出统一意图")
        if al in ("预判拥挤", "显著拥挤"):
            mean.append("多项保费预判处于高位且推进受阻"
                        "（预判拥挤，不是仓位拥挤，不是反向信号）")
        if dp_st == "up" and up_st == "up":
            mean.append("两边都有一点动作，信号混合")
        p3 = ("；".join(mean) if mean else
              "今天的读数读不出明显的防御升温痕迹，只记录变化") + "。"

        # ── 段4 可能是什么动机（只写「可能是」，按状态组合选）──
        motives = []
        if dp_st == "up":
            if chg_v is not None and chg_v > 0:
                motives.append("上涨后锁利润")
            motives += ["事件前买保险", "组合对冲", "卖保险的一方回补深跌风险"]
        if pcr_st == "up" and vol_st == "down":
            motives.append("存量慢慢加保护")
        if not motives:
            if o_st == "up" or atm_st == "up":
                motives.append("对未来涨跌预期上升而提前买普通保险")
            else:
                motives.append("常规仓位调整，读数里看不出明确防御动机")
        mtxt = (motives[0] if len(motives) == 1 else
                "、".join(motives[:-1]) + "，或者" + motives[-1])
        p4 = f"可能是{mtxt}。这些只是推测，不是事实。"

        # ── 段5 不能误读成什么＋接下来看什么（按状态组合动态选）──
        neg = ["以上只是当天定价痕迹的解释，不是方向判断，也不是买卖信号"]
        if defense_warm:
            why = []
            if o_tier == "偏便宜":
                why.append("普通保险不贵")
            if atm_st == "down":
                why.append("普通未来涨跌预期还在降")
            if up_st == "up" and up_tier == "近零":
                why.append("看涨端也微微变贵")
            s = "不能读成全面恐慌"
            if why:
                s += ("：" + "、".join(why)
                      + "，所以是防御需求升温、信号混合、两边都有一点动作")
            neg.append(s)
            neg.append("也不是风险情绪稳定、不是下跌可能性不高、"
                       "不是无方向震荡，更不能读成「大资金博反弹」")
        if al in ("观察", "静默", "证据不足"):
            reasons = []
            if "24小时内不升级" in str(use):
                reasons.append("同类型刚触发过")
            if mix_d and mix_n * 2 >= mix_d:
                reasons.append("证据混合（档位两端同现占比高）")
            if proxy_tags and any(t == "弱" for t in proxy_tags):
                reasons.append("部分成员代理证据偏弱")
            base = {"观察": "这组只是观察：有变化但未达到升级条件，不升级",
                    "静默": "这组静默：今天没有值得升级的变化",
                    "证据不足": "这组证据不足，仅作复盘"}.get(al, "")
            if reasons:
                base += "，因为" + "、".join(reasons)
            neg.append(base)
        obs = []
        if dp_st == "up":
            obs.append("更远端的看跌保险是否继续变贵")
        if pcr_st == "up":
            obs.append("看跌合约持有量是否继续增加")
        if pcr_st == "up" and vol_st == "down":
            obs.append("当天成交是否也开始追看跌")
        if ws == "钉区间":
            lo, hi = wall_txt(gv("near_put_wall")), wall_txt(gv("near_call_wall"))
            if lo and hi:
                obs.append(f"现货是否跌破{lo}到{hi}这个挂单密集区")
        elif ws in ("破CallWall", "破PutWall"):
            obs.append("现货是否回到挂单密集区之内")
        if atm_st == "down":
            obs.append("普通未来涨跌预期是否止跌")
        obs.append("上述变化是否连续多日持续（单日变化不构成升级依据）")
        obs = obs[:4]
        if len(obs) < 2:
            obs.append("资金面是否继续同向")
        obs_txt = "；".join(f"{'①②③④'[i]}{s}" for i, s in enumerate(obs))

        margin_html = ""
        if ENABLE_06C_MARGIN_NARRATIVE:
            margin_html = build_06c_margin_narrative(r)
        return ('<details class="plain" open>'
                '<summary>人话解读（默认展开）｜把当天数据讲成市场故事</summary>'
                '<div class="plain-body">'
                f"<p>{p1}</p>"
                f"<p><b>今天发生了什么</b>：{p2}</p>"
                f"<p><b>这代表</b>：{p3}</p>"
                f"<p><b>可能动机</b>：{p4}</p>"
                f"<p><b>不能误读成</b>：{'；'.join(neg)}。</p>"
                f"<p><b>接下来看</b>：{obs_txt}。</p>"
                f"{margin_html}"
                "</div></details>")
    except Exception as e:                      # noqa: BLE001
        return ('<details class="plain" open>'
                '<summary>人话解读（默认展开）｜把当天数据讲成市场故事</summary>'
                '<div class="plain-body"><p>⚠ 本组人话解读本次未能生成'
                f'（{type(e).__name__}），如实披露，不以估算或占位结论填充；'
                '原始读数见下方证据详情。</p></div></details>')

ENABLE_06C_MARGIN_NARRATIVE = True   # P1 两融人话节开关（模块级常量；翻转走发布链，不承诺配置热切换）


def build_06c_margin_narrative(r):
    """两融杠杆资金人话节（P1 纯展示，不参与 verdict/温度/升级/冷却）。

    判据沿用 06 日报 _margin_suffix（P0 拍板）：d5<=-0.10 快速去杠杆、
    <0 去杠杆、>=0 加杠杆或未去杠杆，无持平死区；rb>=1.005 标（净偿还）。
    缺值不反推：全缺写「今天没有读到两融，不推断」，部分缺写「无读数」，
    d5 缺不判三态。只陈述余额变化事实，不写因果（去杠杆压制价格已实测
    证伪）、不写方向；动机只写「可能是…只是推测」。自带 try/except，
    异常只输出「本节暂不可用」，绝不抛到外层（run 是 fail-soft，
    抛出＝整卡静默降级）。margin_balance 单位元，显示 /1e8 亿元。
    """
    try:
        bal = _as_float(r.get("margin_balance"))
        d5 = _as_float(r.get("margin_deleverage_5d"))
        rb = _as_float(r.get("margin_repay_buy_ratio"))
        if bal is None and d5 is None and rb is None:
            return "<p><b>两融杠杆资金</b>：今天没有读到两融，不推断。</p>"
        parts = []
        parts.append(f"两融余额{bal / 1e8:.2f}亿元" if bal is not None
                     else "两融余额无读数")
        word = None
        if d5 is not None:
            parts.append(f"5日变化{d5:+.1%}")
            if d5 <= -0.10:
                word = "快速去杠杆"
            elif d5 < 0:
                word = "去杠杆"
            else:
                word = "加杠杆或未去杠杆"
        else:
            parts.append("5日变化无读数")
        if rb is not None:
            parts.append(f"偿还买入比{rb:.2f}"
                         + ("（净偿还）" if rb >= 1.005 else ""))
        head = "，".join(parts)
        if word is not None:
            body = ("按06日报口径，杠杆资金在" + word + "。"
                    "这只说明杠杆资金余额在变，不能说明会压制价格，"
                    "也不能说明方向；可能是获利了结、风险偏好变化或被动调整，"
                    "只是推测。")
        else:
            body = "5日变化无读数，不判断杠杆资金动向，不推断。"
        return f"<p><b>两融杠杆资金</b>：{head}。{body}</p>"
    except Exception:                           # noqa: BLE001
        return ("<p><b>两融杠杆资金</b>：本节暂不可用，如实披露，"
                "不以估算或占位结论填充。</p>")


def summary_cards(groups_data, n_total, own_codes, proxy_codes, fund_cnt,
                  mix_n, mix_d):
    """顶部四张结论卡（v1.2 第二节人话化）：今天要不要升级／有没有高峰拥挤／
    资金配不配合／证据是自身还是代理。统计口径（92格、死区、阈值）移折叠。

    每卡只有：结论标签＋一句人话＋证据强度＋覆盖范围。覆盖计数是「多少只标的」
    不是行情数值，方案明写必须呈现。
    """
    try:
        gz = [gd for gd in groups_data if gd["gcode"] != "__other__"]
        n_other = len(groups_data) - len(gz)
        al_cnt = Counter()
        for gd in gz:
            al_cnt[gd["alert"]] += 1
        cand = [gd["alert"] for gd in gz if gd["alert"] != "证据不足"] \
            or [gd["alert"] for gd in gz]
        hot = min(cand, key=lambda a: _ALERT_ORDER.index(a), default="静默")
        n_own, n_proxy = len(own_codes), len(proxy_codes - own_codes)
        n_none = n_total - n_own - n_proxy
        f_cov = sum(v for k, v in fund_cnt.items() if k != "缺值")
        n_crowd = sum(1 for gd in gz
                      if gd["alert"] in ("预判拥挤", "显著拥挤"))
        L = ['<div class="cards">']

        # ① 今天要不要升级警报
        if hot in ("预判拥挤", "显著拥挤"):
            head1 = "今天有组主触发检查清单"
        elif hot == "防御升温":
            head1 = "今天有组主防御升温（先观察）"
        else:
            head1 = "今天不升级警报"
        al_str = "、".join(f"{al_cnt[k]} 个{k}" for k in _ALERT_ORDER
                           if al_cnt.get(k))
        cx1 = f"{len(gz)} 个组主：{al_str}；"
        cx1 += ("没有组主进入「预判拥挤／显著拥挤」。" if not n_crowd
                else f"{n_crowd} 个组主进入「{hot}」，触发检查清单。")
        cx1 += "温度取组内最热项，不是全表平均。"
        if n_other:
            cx1 += (f"另有无归属组 {n_other} 个（无组主保费可读），"
                    "不计入温度，见第四卡。")
        L.append('<div class="card ' + _ALERT_CLS.get(hot, "lv-calm") + '">'
                 '<div class="ct">① 今天要不要升级警报</div>'
                 f'<div class="cl">{head1}</div>'
                 f'<div class="cx">{cx1}</div>'
                 '<div class="ce">观察＝有变化但未达到升级条件，不是没变化，'
                 '也不是方向信号；组主均有自身读数，窗口不足者已降级。</div></div>')

        # ② 有没有高峰或拥挤（主标题禁写「样本不足」）
        pk_judge = [gd["peak"] for gd in gz if gd["peak"] != "样本不足"]
        cw_judge = [gd["crowd"] for gd in gz if gd["crowd"] != "样本不足"]
        n_na = sum(1 for gd in gz
                   if gd["peak"] == "样本不足" or gd["crowd"] == "样本不足")
        n_judge = len(gz) - n_na
        pk_hot = next((p for p in ("高峰停留", "显著高峰", "高峰", "高峰回落",
                                   "局部升温") if p in pk_judge), None)
        cw_hot = next((c for c in ("显著拥挤", "预判拥挤", "拥挤松动",
                                   "局部升温") if c in cw_judge), None)
        if pk_hot is None and cw_hot is None:
            head2 = f"可判定的 {n_judge} 个组主：无高峰、无拥挤"
        else:
            head2 = (f"可判定的 {n_judge} 个组主：高峰 {pk_hot or '无'}、"
                     f"拥挤 {cw_hot or '无'}")
        if n_na:
            head2 += f"；{n_na} 个组主窗口不足，暂不判定"
        L.append('<div class="card lv-calm">'
                 '<div class="ct">② 有没有高峰或拥挤</div>'
                 f'<div class="cl">{head2}</div>'
                 '<div class="cx">高峰只表示拐点风险预判升温，<b>方向未定</b>；'
                 '「拥挤」＝高位停留＋边际推进受阻＋退出缓慢，'
                 '<b>不是仓位拥挤、不是反向信号</b>。</div>'
                 '<div class="ce">判定窗口与阈值见「口径说明」。</div></div>')

        # ③ 资金配合（加一句人话）
        L.append('<div class="card lv-calm">'
                 '<div class="ct">③ 资金配合（份额日变化 × 主力净比）</div>'
                 f'<div class="cl">配合 {fund_cnt.get("配合", 0)}、'
                 f'背离 {fund_cnt.get("背离", 0)}、'
                 f'无信号 {fund_cnt.get("无信号", 0)}、'
                 f'缺值 {fund_cnt.get("缺值", 0)}'
                 f'（覆盖 {f_cov}/{n_total}）</div>'
                 '<div class="cx">只描述份额与主力净比是否同向，不含好坏；'
                 '缺值显示「—」，不补齐。</div>'
                 '<div class="ce">死区与公式见「口径说明」。</div></div>')

        # ④ 证据质量（自身还是代理）
        pcnt = Counter()
        for gd in groups_data:
            for t in gd["proxy_tags"]:
                pcnt[t or "缺"] += 1
        L.append('<div class="card lv-calm">'
                 '<div class="ct">④ 证据是自身读数还是代理</div>'
                 f'<div class="cl">自身期权读数 {n_own}/{n_total}；'
                 f'组主代理 {n_proxy}/{n_total}；无读数 {n_none}/{n_total}</div>'
                 f'<div class="cx">成员行写「组主代理」的，不是成员自身期权读数。'
                 f'代理强 {pcnt.get("强", 0)}、中 {pcnt.get("中", 0)}、'
                 f'弱 {pcnt.get("弱", 0)}；弱代理不升级警报。'
                 f'证据混合 {mix_n} 格，已归「仅作复盘」。</div>'
                 '<div class="ce">混合明细与代理阈值见「口径说明」。</div></div>')
        L.append("</div>")
        return "".join(L)
    except Exception as e:                      # noqa: BLE001
        return (f'<div class="card lv-calm"><div class="ct">顶部结论卡'
                f'<span class="warn">⚠ 本次未能生成（{type(e).__name__}）</span></div>'
                "<div class='cx'>如实披露，不以估算或占位结论填充。</div></div>")


def build_group_data(cur, prev, groups, idx_names, hist):
    """把每个组算成一条结论（顶部卡与组卡共用同一份，避免两处口径不同）。

    组主的分位用组主自身序列；成员无自身期权时沿用组主态并标代理强度。
    冷却（方案第三节末）：与前一交易日同标的同等级同预判类型时，今日降级为
    「观察」——只用 ≤前一交易日 的数据算前一日结论，不触碰未来。
    """
    out = []
    own_codes = {c for c in cur.index if int(cur.loc[c].get("has_option") or 0) == 1}
    proxy_codes = set()
    for gcode, g in groups:
        if gcode == "__other__":
            continue
        proxy_codes.update(m[0] for m in g["members"])
    for gcode, g in groups:
        owner = None if gcode == "__other__" else gcode
        rows = ([owner] if owner else []) + [m[0] for m in g["members"]]
        rows = [c for c in rows if c in cur.index]
        proxy_tags = [proxy_strength(m[2]) for m in g["members"]]
        # ★组主保费判据整组只算一次：组内成员没有自身期权时读的就是组主这一份，
        #   逐行重算既白烧 IO（每行 5 次全表扫描），又会把「成员行的名分」配到
        #   「组主的分位序列」上，等于同一件事两处两种说法。
        prof0 = owner_alert_profile(
            hist, {**cur.loc[owner].to_dict(), "code": owner},
            {**prev.loc[owner].to_dict(), "code": owner}
            if owner in prev.index else None, "自身读数", None) \
            if (owner and owner in cur.index) else {}
        tiers0 = [prof0[lbl]["pct"] for lbl in _FOLLOW_COLS] if prof0 else []
        states0 = (_owner_states(cur.loc[owner],
                                 prev.loc[owner] if owner in prev.index else None)
                   if (owner and owner in cur.index) else ["na"] * 5)
        mix_n = mix_d = 0
        rows_data = []
        for code in rows:
            r = cur.loc[code]
            p = prev.loc[code] if code in prev.index else None
            has_opt = int(r.get("has_option") or 0) == 1
            src = "自身读数" if has_opt else ("组主代理" if owner else "无读数")
            cov = next((m[2] for m in g["members"] if m[0] == code), None)
            px_str = proxy_strength(cov) if src == "组主代理" else None
            basis, is_main = g_member_basis(g, code)
            if owner and code != owner:      # 组主自身不构成代理配对
                mn, md = mix_pair(tiers0)
                mix_n += mn
                mix_d += md
            rows_data.append({
                "code": code, "name": str(r.get("name") or code),
                "source": src, "proxy": px_str,
                "states": (_owner_states(r, p) if has_opt else states0),
                "fund": fund_class(r.get("share"),
                                   prev.loc[code].get("share")
                                   if code in prev.index else None,
                                   r.get("mainnet")),
                "prof": prof0, "basis": basis, "is_main": is_main,
                "has_opt": has_opt})
        f0 = fund_class(cur.loc[owner].get("share"),
                        prev.loc[owner].get("share")
                        if owner and owner in prev.index else None,
                        cur.loc[owner].get("mainnet")) if owner else "缺值"
        pk, cw, dims = peak_crowd_line(prof0) if prof0 else ("样本不足",
                                                            "样本不足", [])
        al, use = alert_level(pk, cw, states0,
                              "自身读数" if owner else "无读数",
                              None, min(prof0.get("_n_obs") or [0]))
        al, use = apply_cooldown(hist, owner, gcode, al, use, pk, cw)
        out.append({"gcode": gcode, "gname": g["name"], "rows": rows_data,
                    "prof": prof0, "states": states0, "fund": f0,
                    "peak": pk, "crowd": cw, "dims": dims,
                    "alert": al, "use": use,
                    "proxy_tags": proxy_tags, "mix_n": mix_n, "mix_d": mix_d})
    return out, own_codes, proxy_codes


def g_member_basis(g, code):
    """取成员的重叠依据文本与是否主关联（折叠区用，口径同 build_groups）。"""
    for m in g["members"]:
        if m[0] == code:
            return m[1], m[3]
    return "", False


def mix_pair(tiers):
    """下跌端与上涨端的「档位两端同现」格数与总格数（方案第五节混合归仅作复盘）。

    同现＝下跌端与上涨端一个偏高一个偏低，证据互相抵消、给不出倾向。
    配对只取两组：（下跌保费, 下跌溢价）与（上涨保费, 上涨溢价）在同一侧
    不构成同现，跨侧才叫证据相反；任一端缺值不计入分母（不静默补齐）。
    分母口径＝组×保费项配对的「方向侧」格数，脚注必须写明，不写死绝对数。
    """
    hi = ("略贵", "正溢价")
    lo = ("偏便宜", "负溢价")
    n = d = 0
    for a, b in ((tiers[1], tiers[2]), (tiers[3], tiers[4])):
        if a == "—" or b == "—":
            continue
        d += 1
        if (a in hi and b in lo) or (a in lo and b in hi):
            n += 1
    return n, d


def apply_cooldown(hist, owner, gcode, al, use, pk, cw):
    """警报冷却（v1.2 第三节文案）：同标的同类型连续触发时今日降级为「观察」。

    判据不动：前一交易日等级用 ≤前一交易日 的历史重算（不用未来数据）。同类型＝
    同警报等级且同高峰/拥挤状态。静默／观察本来就在最低档，不重复降级。
    仅返回文案改人话：「同类型警报 24 小时内冷却」→「同类型24小时内不升级」。
    """
    if al in ("静默", "观察", "证据不足") or not owner:
        return al, use
    try:
        ds = sorted(hist["date"].unique())
        if len(ds) < 3:
            return al, use
        d1, d0 = ds[-2], ds[-3]
        c1 = hist[hist["date"] == d1].set_index("code")
        c0 = hist[hist["date"] == d0].set_index("code")
        if owner not in c1.index or owner not in c0.index:
            return al, use
        h1 = hist[hist["date"] <= d1]
        r1 = {**c1.loc[owner].to_dict(), "code": owner}
        r0 = {**c0.loc[owner].to_dict(), "code": owner}
        prof1 = owner_alert_profile(h1, r1, r0, "自身读数", None)
        pk1, cw1, _ = peak_crowd_line(prof1)
        st1 = _owner_states(r1, r0)
        al1, _u = alert_level(pk1, cw1, st1, "自身读数", None, PEAK_LOOKBACK)
        if al1 == al and pk1 == pk and cw1 == cw:
            return "观察", "观察（同类型24小时内不升级）"
    except Exception:                           # noqa: BLE001
        pass                                    # 冷却是降级器，失败不得弄坏结论
    return al, use

# ---- 组头条＋主力净比＋底部统计（v0.1.7）----
# ★落位说明：发布工具无新增常量 op（update_constant 只改既有常量），
#   故 EXTRA_CSS/FOLLOW_MIN_N 随新函数经 insert_function_after 落位于此。
# ★CSS .group 的 overflow:hidden 会废掉 position:sticky（祖先 overflow 非
#   visible 时 sticky 失效），必须覆盖为 visible；新样式经 render 拼接生效。
EXTRA_CSS = """
/* v0.1.7 组顶锁定：sticky 要求祖先无 overflow:hidden */
.group{overflow:visible}
.gtop{position:sticky;top:0;z-index:3;background:#1b222d;
      border-bottom:1px solid #232b38;border-radius:8px 8px 0 0}
.gtop .ghead{border-bottom:none}
.band{padding:0 14px 8px;background:#1b222d}
.band .bt{font-size:11px;color:#7f8899;padding:2px 0 4px}
.band th{padding:4px 12px;font-size:11px}
.band td{padding:5px 12px;border-bottom:none}
"""
FOLLOW_MIN_N = 5   # 组内跟随度表最小组主保费贵贱变化天数：不足显示「—」不给跟随率


def premium_band(r, p):
    """组头保费汇总条（v0.1.7）：五项估值单行小表，随 gtop 锁定组顶。

    复用 cell_valuation（整体保费＋下跌/上涨方向保费）与 cell_prem_rate
    （下跌/上涨方向溢价率），口径、缺值「—」、前日缺「无对照」、白字纪律
    与 v0.1.6 主表列完全一致，仅展示位置从行内列移入组头。r＝组主当日行，
    p＝组主前一日行（可为 None）；无组主的兜底组由 render 决定不调用本函数。
    """
    def gv(f):
        """取当日字段值。"""
        return r.get(f)

    def pv(f):
        """取前一日字段值（无前一日数据时返回空）。"""
        return p.get(f) if p is not None else None

    L = ['<div class="band"><div class="bt">组主保费汇总（估值五项·白字不上涨跌色）</div>',
         '<table><thead><tr>'
         '<th>整体保费贵贱<br><span class="sub">隐含与已实现波动率之比</span></th>'
         '<th>下跌方向保费<br><span class="sub">虚值认沽IV÷已实现波动率</span></th>'
         '<th>上涨方向保费<br><span class="sub">虚值认购IV÷已实现波动率</span></th>'
         '<th>下跌方向溢价率<br><span class="sub">（虚值认沽−平值）÷已实现波动率</span></th>'
         '<th>上涨方向溢价率<br><span class="sub">（虚值认购−平值）÷已实现波动率</span></th>'
         '</tr></thead><tbody><tr>']
    L.append(cell_valuation(gv("iv_hv_ratio"), pv("iv_hv_ratio")))
    L.append(cell_valuation(
        dir_premium_ratio(gv("near_otm_put_iv"), gv("hv")),
        dir_premium_ratio(pv("near_otm_put_iv"), pv("hv"))))
    L.append(cell_valuation(
        dir_premium_ratio(gv("near_otm_call_iv"), gv("hv")),
        dir_premium_ratio(pv("near_otm_call_iv"), pv("hv"))))
    L.append(cell_prem_rate(
        dir_prem_rate(gv("near_otm_put_iv"), gv("near_atm_iv"), gv("hv")),
        dir_prem_rate(pv("near_otm_put_iv"), pv("near_atm_iv"), pv("hv"))))
    L.append(cell_prem_rate(
        dir_prem_rate(gv("near_otm_call_iv"), gv("near_atm_iv"), gv("hv")),
        dir_prem_rate(pv("near_otm_call_iv"), pv("near_atm_iv"), pv("hv"))))
    L.append('</tr></tbody></table></div>')
    return "".join(L)


def cell_mainnet(v):
    """主力净比列单元格（v0.1.7）：官方口径＝主力净额÷自由流通市值×100。

    源列 mainnet 已是百分比单位，直显 {:+.2f}%；正＝净流入（红）、
    负＝净流出（绿）、零＝白，沿用 A股红涨绿跌配色语义（资金进＝红）。
    当日快照、无对照日概念，不上箭头；缺值→「—」不反推。
    """
    f = _as_float(v)
    if f is None:
        return '<td class="num na">—</td>'
    cls = "px-up" if f > 0 else ("px-down" if f < 0 else "px-flat")
    return f'<td class="num {cls}">{f:+.2f}%</td>'

_FOLLOW_COLS = ("整体保费", "下跌保费", "上涨保费", "下跌溢价", "上涨溢价")
# 档位词表与主表估值标签同源；前三项是比值三项、后两项是溢价率两项
_FOLLOW_TIER_ORDER = (("偏便宜", "接近合理", "略贵"),
                      ("偏便宜", "接近合理", "略贵"),
                      ("偏便宜", "接近合理", "略贵"),
                      ("负溢价", "近零", "正溢价"),
                      ("负溢价", "近零", "正溢价"))
_TIER_SHORT = {"偏便宜": "便宜", "接近合理": "合理", "略贵": "略贵",
               "负溢价": "负溢价", "近零": "近零", "正溢价": "正溢价", "—": "缺"}
_follow_history_cache = {}


def _owner_metrics(rec):
    """组主单行 → 五项保费日度值（缺值 None）；与主表/组头条同一套口径函数。"""
    def _num(k):
        return _as_float(rec.get(k))
    return [
        _num("iv_hv_ratio"),
        dir_premium_ratio(_num("near_otm_put_iv"), _num("hv")),
        dir_premium_ratio(_num("near_otm_call_iv"), _num("hv")),
        dir_prem_rate(_num("near_otm_put_iv"), _num("near_atm_iv"), _num("hv")),
        dir_prem_rate(_num("near_otm_call_iv"), _num("near_atm_iv"), _num("hv")),
    ]


def _owner_tiers(rec):
    """组主单行 → 五项保费的档位标签（贵一点还是贵了很多）；缺值「—」不反推。"""
    v = _owner_metrics(rec)
    return [ratio_val_label(v[0]), ratio_val_label(v[1]), ratio_val_label(v[2]),
            prem_state_label(v[3]), prem_state_label(v[4])]


def _owner_reading(rec):
    """组主单行 → 五项保费读数展示文本（比值两位小数／溢价率占RV百分比一位小数）。

    格式与主表、组头条逐字一致（cell_valuation 用 {:.2f}，cell_prem_rate 用
    {:+.1%} RV），表头显示的就是上方同一张表里那个数，不再造第三种格式。
    """
    v = _owner_metrics(rec)
    out = []
    for k in range(5):
        if v[k] is None:
            out.append("—")
        elif k < 3:
            out.append(f"{v[k]:.2f}")
        else:
            out.append(f"{v[k]:+.1%} RV")
    return out


def _follow_history(data_date):
    """全历史特征表按 data_date 截断并缓存（防未来数据泄漏；一次读取多组复用）。"""
    key = str(data_date)
    if key not in _follow_history_cache:
        h = pd.read_parquet(PROJECT_ROOT.joinpath(*FEATURES_REL))
        h["date"] = h["date"].astype(str)
        h["code"] = h["code"].astype(str)
        _follow_history_cache[key] = h[h["date"] <= key]
    return _follow_history_cache[key]


def _follow_events(hist, owner, code):
    """组内事件序列（五项各一列）：[(组主贵贱变化方向, 标的当日涨跌态, 判定时档位)]。

    事件＝组主该项保费与前一交易日相比「变贵」（up）或「变便宜」（down）：比值
    三项走 tri_state 相对变化、溢价率两项走 prem_change_state 绝对差，判据与主表
    各列逐字一致；持平不算一次变化、不计入。价格端＝该标的自身涨跌幅（price_state），
    故无自身期权的成员同样有事件，不受有没有期权对应影响。
    仅相邻交易日配对（中间断日不硬凑）；任一端缺值不配对、不反推。
    """
    o = hist[hist["code"] == owner].sort_values("date")
    m = hist[hist["code"] == code].sort_values("date")
    if len(o) < 2 or len(m) < 2:
        return [[] for _ in range(5)]
    orecs = o.to_dict("records")
    mrecs = m.to_dict("records")
    oval = [_owner_metrics(r) for r in orecs]
    otier = [_owner_tiers(r) for r in orecs]
    oidx = {str(r.get("date")): i for i, r in enumerate(orecs)}
    out = [[] for _ in range(5)]
    for i in range(1, len(mrecs)):
        d0 = str(mrecs[i - 1].get("date"))
        d1 = str(mrecs[i].get("date"))
        if d0 not in oidx or d1 not in oidx or oidx[d1] - oidx[d0] != 1:
            continue
        _pt, px = price_state(mrecs[i].get("chg"))
        if px == "na":
            continue
        j0, j1 = oidx[d0], oidx[d1]
        for k in range(5):
            if k < 3:
                st = tri_state(oval[j1][k], oval[j0][k])[1]
            else:
                st = prem_change_state(oval[j1][k], oval[j0][k])
            if st in ("up", "down"):
                out[k].append((st, px, otier[j1][k]))
    return out


def _follow_rate(evs):
    """（跟随率, 跟随天数, 变化天数, 档位分布）；变化天数<门槛→跟随率 None。

    跟随＝方向符合且趋势没有起来：保费变贵 → 标的下跌或持平记为跟随；保费变
    便宜 → 标的上涨或持平记为跟随。只数方向、不量幅度，不含未来推断。
    """
    n = len(evs)
    if n < FOLLOW_MIN_N:
        return None, 0, n, {}
    hit = 0
    tiers = {}
    for drc, px, tier in evs:
        if px in (("down", "flat") if drc == "up" else ("up", "flat")):
            hit += 1
        tiers[tier] = tiers.get(tier, 0) + 1
    return round(hit * 100 / n), hit, n, tiers


def _tier_text(tiers, k):
    """档位分布小字：按固定档序输出「略贵8·合理3·便宜1」，缺档不写。"""
    parts = [f"{_TIER_SHORT.get(t, t)}{tiers[t]}"
             for t in _FOLLOW_TIER_ORDER[k] if tiers.get(t)]
    missing = sum(v for t, v in tiers.items()
                  if t not in _FOLLOW_TIER_ORDER[k])
    if missing:
        parts.append(f"缺{missing}")
    return "·".join(parts)


def group_follow_table(hist, owner, rows, names, data_date):
    """历史路径背景表（v1.2 第六节）：summary 缩短一句话，展开后首行加
    「看占比，不看因果」；表结构与其余口径文本不动（测试锁定句保留）。

    表头＝组主五项保费当日读数＋档位；行＝组内每只标的。格＝同向占比＋档位
    分布小字。一律白字不上涨跌色；兜底组不渲染；整表默认折叠。
    ★标题与格内一律不出现「跟随率／命中率／确认率／兑现率」；持平不叫跟随。
    """
    try:
        cells = {c: [_follow_rate(e) for e in _follow_events(hist, owner, c)]
                 for c in rows}
        if not any(rate is not None for cs in cells.values()
                   for rate, _h, _n, _t in cs):
            return ("<div class='band'><div class='bt'>本组内组主保费发生贵贱变化的"
                    f"天数不足 {FOLLOW_MIN_N} 天，不给同向占比。</div></div>")

        head = hist[hist["code"] == owner]
        head = head[head["date"] == str(data_date)]
        if head.empty:
            raise ValueError("组主当日无历史行，表头保费读数无从取得")
        hrec = head.iloc[-1].to_dict()
        hread = _owner_reading(hrec)
        htier = _owner_tiers(hrec)

        order = sorted(((cells[c][0][0], c) for c in rows),
                       key=lambda t: (-1 if t[0] is None else -t[0],
                                      rows.index(t[1])))
        top = {}
        for rate, code in order:
            if rate is not None and len(top) < 3:
                top[code] = len(top) + 1

        L = ["<div class='band'>",
             "<details class='path'><summary>历史路径背景（折叠·仅记录）"
             f"｜组主 {owner} 保费变化后，成员价格曾同向／震荡／反向；"
             "不作确认、不作因果、不作警报依据。</summary>",
             f"<div class='bt'>看占比，不看因果；变化天数&lt;{FOLLOW_MIN_N} "
             "显示「—」。表头＝组主五项保费当日读数（数据截至 "
             f"{data_date}）；格内「<b>同向占比</b>」（＝历史路径背景占比）＝组主该项"
             "保费发生贵贱变化的当天，该标的价格同向的天数占比，"
             "<b>不是跟随率、不是命中率、不是确认率</b>。贵贱变化判据与折叠区各列"
             "一致（持平不算变化，持平阶段"
             "即「预判未更新期」的路径背景）；同向＝方向符合且趋势没有起来（保费"
             "变贵当日标的下跌或持平、变便宜当日标的上涨或持平），其中「变贵登记为"
             "下行保护需求抬升」是登记约定而非市场规律。只数方向不量幅度，"
             "是已发生天数的事实统计，<b>不作确认、不作因果、不作警报主依据</b>。"
             f"变化天数&lt;{FOLLOW_MIN_N}、任一端缺值→「—」，不反推、不伪造；"
             "小字为变化当天的保费档位分布。</div>",
             "<table><thead><tr><th>标的（组内）</th>"
             + "".join(f"<th>{lbl}<br><span class='sub'>{hread[k]} {htier[k]}</span></th>"
                       for k, lbl in enumerate(_FOLLOW_COLS))
             + "</tr></thead><tbody>"]
        for _r, code in order:
            cs = cells[code]
            mark = (f"<span class='tag'>整体保费列第{top[code]}位</span>"
                    if code in top else "")
            L.append(f"<tr class='member'><td><span class='nm'>"
                     f"{names.get(code, code)}</span>"
                     f"<span class='cd'>{code}</span>{mark}</td>")
            for k in range(5):
                rate, hit, n, tiers = cs[k]
                if rate is None:
                    L.append("<td class='num na'>—</td>")
                else:
                    L.append(f"<td class='num flat'>{rate}<span class='sub'>"
                             f"%·{hit}/{n}天<br>{_tier_text(tiers, k)}</span></td>")
            L.append("</tr>")
        L.append("</tbody></table></details></div>")
        return "".join(L)
    except Exception as e:                      # noqa: BLE001
        return ("<div class='band'><div class='bt'><span class='warn'>⚠ 本组"
                f"历史路径背景表本次未能生成（{type(e).__name__}），如实披露，"
                "不以估算或占位数值填充。</span></div></div>")


def _other_info(r, p, has_opt):
    """其它信息按价值依次后排（折叠，不铺开）。指标名一律中文。

    ★"solo"（当日有值、对照日缺）在折叠区也必须标注：该区的持平态同样是
    白字无箭头，不标就会与「持平」混为一谈，读者会误以为数值没变化。
    """
    def n(v, f="{:.4f}", na="—"):
        """数值格式化：空值或异常统一显示破折号。"""
        try:
            if v is None or pd.isna(v):
                return na
            return f.format(float(v))
        except (TypeError, ValueError):
            return na

    def mk(st):
        """无对照标注：仅 solo 态追加，其余返回空串。"""
        return '<span class="sub">（无对照）</span>' if st == "solo" else ""

    parts = []
    # 价值序：①偏度（尾部焦虑）②认沽认购比（方向押注）③伽马敞口／墙位（结构脆弱）
    #         ④隐含波动率水平与隐含已实现之比（波动率温度）⑤期限结构（时间压力）⑥流动性
    if has_opt:
        sk = r.get("near_skew")
        sk_p = p.get("near_skew") if p is not None else None
        sk_t, sk_s = tri_state(sk, sk_p)
        parts.append(f'<span>近月偏度 <b class="{_cls(sk_s)}">'
                     f'{sk_t}{ARROW[sk_s]}</b>{mk(sk_s)}</span>')

        for lbl, f in (("持仓认沽认购比", "near_pcr"), ("成交认沽认购比", "near_pcr_vol")):
            v, vv = r.get(f), (p.get(f) if p is not None else None)
            t, s = tri_state(v, vv)
            parts.append(f'<span>{lbl} <b class="{_cls(s)}">'
                         f'{t}{ARROW[s]}</b>{mk(s)}</span>')

        gex = r.get("near_gex")
        gex_txt = n(gex, "{:.2e}")
        flag = ""
        try:
            if gex is not None and not pd.isna(gex) and abs(float(gex)) < 1e-6:
                gex_txt = "异常（数值下溢）"
                flag = ' <span class="warn">⚠</span>'
        except (TypeError, ValueError):
            pass
        parts.append(f'<span>近月做市商伽马敞口 <b>{gex_txt}</b>{flag}</span>')

        ws = r.get("near_wall_state")
        if ws is not None and not pd.isna(ws):
            parts.append(f'<span>墙位状态 <b>{ws}</b>'
                         f'（下沿 {r.get("near_put_wall")}／上沿 {r.get("near_call_wall")}，'
                         f'距下沿 {n(r.get("dist_put_pct"), "{:+.2f}%")}／'
                         f'距上沿 {n(r.get("dist_call_pct"), "{:+.2f}%")}）</span>')

        # v0.1.4 保费估值展示：平值IV加日变化箭头（只取 tri_state
        # 状态位，其文本固定 {:.4f}，此处保持 {:.2%} 格式）；折叠区维持
        # 全白字纪律（_cls 不动），只加箭头不加涨跌色；solo 标「无对照」。
        atm_t, atm_s = tri_state(r.get("near_atm_iv"),
                                 p.get("near_atm_iv") if p is not None else None)
        parts.append(f'<span>近月平值隐含波动率 <b class="{_cls(atm_s)}">'
                     f'{n(r.get("near_atm_iv"), "{:.2%}")}{ARROW[atm_s]}</b>'
                     f'{mk(atm_s)}</span>')

        # v0.1.5：IV/RV 比＋估值标签＋日变化箭头已升主表「整体保费贵贱」列
        # （cell_valuation，v0.1.6 改名前移，v0.1.7 移入组顶汇总条），
        # 折叠区不再重复；hv/溢价/平值IV 仍留此处。

        parts.append(f'<span>已实现波动率（年化） '
                     f'<b>{n(r.get("hv"), "{:.2%}")}</b></span>')

        # 溢价＝虚值IV−平值IV，源列是小数须×100 成百分点；任一端缺值→「—」
        # 不反推；只给读数，不下「局部偏贵」结论（无数值阈值依据，不编造）。
        atm_f = _as_float(r.get("near_atm_iv"))
        for lbl, fld in (("认沽溢价（虚值认沽−平值）", "near_otm_put_iv"),
                         ("认购溢价（虚值认购−平值）", "near_otm_call_iv")):
            otm_f = _as_float(r.get(fld))
            prem = ("—" if (atm_f is None or otm_f is None)
                    else f"{(otm_f - atm_f) * 100:+.2f}pp")
            parts.append(f'<span>{lbl} <b>{prem}</b></span>')
        parts.append(f'<span>期限结构斜率 <b>{n(r.get("term_slope_iv"), "{:+.4f}")}</b>'
                     f'（近月减远月）</span>')
        dp = r.get("divergence_pattern")
        if dp is not None and not pd.isna(dp) and str(dp).strip():
            parts.append(f'<span>近远月背离形态 <b>{dp}</b>（未验证）</span>')
    else:
        parts.append('<span class="sub">无自身期权：以上押注列不适用，'
                     '本行仅显示现货、份额与主力净比；期权侧请看组主</span>')

    # 全标的通用：资金与成交
    parts.append(f'<span>量比 <b>{n(r.get("volratio"), "{:.2f}")}</b>'
                 f'｜成交额 <b>{n(r.get("amount"), "{:,.0f}")}</b> 万元</span>')
    return ('<details><summary>展开 ' + str(len(parts)) + ' 项</summary>'
            '<div class="dtl">' + "".join(parts) + '</div></details>')


def _cls(st):
    """折叠区内数值的配色：一律白字（持平语义），无数据用灰色。

    ★必须覆盖 tri_state 的全部状态（含 solo），漏一个即 KeyError。
    """
    return {"up": "flat", "down": "flat", "flat": "flat",
            "solo": "flat", "na": "na"}[st]


def _footnote(ov_payload, groups, idx_names, n_days):
    """页脚：分组口径、数据来源与缺口、各组规模、口径沿革、预判层不适用声明。

    样本天数与行业基金只数一律取实测值，不写死（原型写死致数据刷新后事实漂移）。
    ★v0.1.9 同步点：旧版此处写「不用历史分位」，而高峰／拥挤判据已改用近 20 日
      滚动分位，两处必须一致，否则脚注与卡内实际口径互相矛盾。
    """
    ind_n = ov_payload.get("industry_cons_n", {})
    n_ind = len(ov_payload.get("ind_etf_idx", {})) or len(ind_n)
    ov_date = str(ov_payload.get("date") or "").strip()

    L = ['<div class="foot">']
    L.append("<b>分组口径</b><br>")
    L.append("1. <b>组主＝有期权映射的宽基指数基金</b>，<b>成员＝行业指数基金</b>；"
             "归组依据是<b>实测成分股重叠覆盖率</b>"
             "（行业指数成分股中落在该宽基指数成分内的比例）。<br>")
    L.append(f"2. 覆盖率 ≥{MIN_COV:.0%} 即挂入该宽基组；同一只行业基金可同时挂入多个组，"
             "覆盖率最高的组标「主关联」，其余标「次关联」。"
             "<b>覆盖率同时决定代理强度</b>："
             f"&gt;{PROXY_STRONG:.0%} 强、{PROXY_MID:.0%}～{PROXY_STRONG:.0%} 中、"
             f"&lt;{PROXY_MID:.0%} 弱；弱代理只作背景，不升级警报。<br>")
    L.append("3. <b>宽基彼此的重叠不是分组依据</b>，本卡只呈现"
             "「宽基组主 ← 行业基金成员」一种关联关系。<br><br>")

    L.append("<b>行业成分数据来源与缺口</b><br>")
    L.append(f"参与归组的行业基金实测 <b>{n_ind}</b> 只，成分来源分三类："
             "中证指数体系取自中证指数官网成分权重文件；"
             "创业板指数取自本地人工维护的成分文件（100 只）；"
             "深证100指数与国证生物医药指数取自国证指数成分查询接口。")
    if ov_date:
        L.append(f"<br>重叠数据实测日 <b>{ov_date}</b>。")
    L.append("<br>")
    for x in ov_payload.get("cn_partial", []):
        L.append(f'<span class="warn">⚠ {x}（接口分页上限，覆盖率为下界口径，'
                 f'真实覆盖率只会更高）</span><br>')
    L.append("<br>")

    L.append("<b>各组主成分规模（实测）</b><br>")
    for etf, g in groups:
        if etf == "__other__":
            continue
        n = ov_payload.get("broad_cons_n", {}).get(etf, 0)
        idx = ov_payload.get("broad_etf_idx", {}).get(etf, "?")
        L.append(f"&nbsp;&nbsp;{g['name']}（{etf}）→ {idx_label(idx, idx_names)}，"
                 f"成分 {n} 只，挂 {len(g['members'])} 只行业基金<br>")
    L.append("<br>")

    L.append("<b>附注：宽基彼此的重叠</b><br>")
    L.append("宽基与宽基之间同样存在成分重叠（例如上证50指数成分全部落在沪深300指数内、"
             "创业板指数与中证500指数有交集），但这属于宽基之间的包含关系，"
             "<b>不是本卡的分组依据</b>，故不在分组中展示。<br>")
    L.append("<br>")

    L.append("<b>「无对照」与「—」的区别</b><br>")
    L.append("标 <b>无对照</b> 的格子＝<b>当日读数真实存在，只是前一交易日没有该字段</b>，"
             "故只给当日水平、不判「比昨日贵／便宜」，也不上涨跌色。"
             "最常见成因是<b>到期日</b>：近月合约当日全部到期，近月桶被到期日闸"
             "（剩余期限中位数 &lt;0.005 年）主动跳过，次日便无对照可比。<br>"
             "而 <b>—</b> 表示<b>当日就没有该读数</b>，两者不可混同。"
             "<b>结论标签里的「样本不足」也用「—」呈现，不以估算补齐。</b><br>")
    L.append("<br>")

    L.append("<b>不适用声明（预判层）</b><br>")
    L.append("本卡是<b>预判层</b>：用已发生的期权定价痕迹反推边际定价者对未来风险的"
             "付价，<b>假设层多于事实层</b>。回答「市场为哪些风险付了多少钱、比昨日贵"
             "还是便宜、这类预判定价是否高位停留」，<b>不回答涨跌方向、不验证现货"
             "跟随、不构成买卖建议</b>。<br>")
    L.append("「<b>预判拥挤</b>」＝预判定价高位停留＋边际推进受阻＋退出缓慢的动态"
             "堵塞状态，<b>不是仓位拥挤、不是交易拥挤、不是反向信号</b>；"
             "「<b>定价高峰</b>」只表示拐点风险预判升温，<b>方向未定</b>，"
             "不输出顶部底部结论。二者均为待验证假设，<b>未兑现</b>。<br>")
    L.append(f"历史特征表实测样本 <b>{n_days}</b> 个交易日。<b>60 日分位判据全线冷启动</b>"
             "（样本远未到窗口阈值），故本卡的<b>定价高峰／预判拥挤改用近 "
             f"{PEAK_LOOKBACK} 日滚动分位</b>，且窗口内有效观测 &lt;{PEAK_MIN_N} 日"
             "者一律标「样本不足」并显「—」，不套用长窗口分位；"
             "<b>贵贱与日变化仍只用绝对水平与日变化</b>，两者口径不同不可混用。<br>")
    L.append("<b>估值标签口径（v0.1.4 新增，v0.1.5 升主表列，v0.1.6 五指标并排，"
             "v0.1.9 随证据详情折叠）</b><br>")
    L.append(f"「整体保费贵贱」（原「保费贵贱」，v0.1.6 改名，v0.1.7 起随五项估值移入组顶汇总条，"
             "口径不变）＝近月平值隐含波动率 ÷ 已实现波动率（年化）。估值标签三档："
             f"比值 &lt;{1 - RATIO_DEAD:.2f} 偏便宜、&gt;{1 + RATIO_DEAD:.2f} 略贵、"
             "其间（含边界）接近合理；缺值显示「—」。"
             "<b>标签是估值描述，不构成买卖建议</b>；颜色仍只编码「比昨日贵／便宜」，"
             "标签不上涨跌色。<b>比值型字段用上述 0.98／1.02 两档；溢价率不套用该比值"
             "阈值，走下方正溢价／近零／负溢价规则</b>——结论卡与折叠区调用同一套函数，"
             "不另写第二套阈值。<br>")
    L.append("「整体保费贵贱」读数（两位小数）＋日变化箭头＋估值标签自 v0.1.9 起"
             "随五项估值一并收进每组「证据详情」折叠区（原组顶常驻条取消），"
             "仅有自身期权的组主评估；一律白字不上涨跌色，「无对照」语义同上。<br>")
    L.append("「下跌方向保费」＝近月虚值认沽IV ÷ 已实现波动率（年化），"
             "「上涨方向保费」＝近月虚值认购IV ÷ 已实现波动率（年化）"
             "（v0.1.6 新增）：为下跌保护／上涨敞口付的绝对保费相对已实现波动率的倍数，"
             "三档标签、日变化箭头（相对变化 1% 死区）与白字纪律同整体保费；"
             "分子或分母缺值显示「—」、前一日缺值标「无对照」。"
             "注意整体保费分子是平值IV、方向保费分子是虚值IV，口径不同不可互替。<br>")
    L.append("「下跌方向溢价率」＝（近月虚值认沽IV − 近月平值IV）÷ 已实现波动率（年化），"
             "「上涨方向溢价率」＝（近月虚值认购IV − 近月平值IV）÷ 已实现波动率（年化）"
             "（v0.1.6 新增）：方向侧相对平值的额外要价占已实现波动率的比例，"
             "与折叠区「认沽／认购溢价（pp）」同源（pp÷100÷RV），分母统一用 RV。"
             "展示为占RV百分比（一位小数）；可正可负可过零，故不套用贵贱标签，"
             f"状态三档：&gt;+{PREM_LABEL_DEAD:.0%} RV 正溢价、"
             f"&lt;−{PREM_LABEL_DEAD:.0%} RV 负溢价、其间（含边界）近零；"
             f"日变化用<b>绝对差</b>（不用相对变化），死区 {PREM_DEAD:.2f}"
             f"（即 {PREM_DEAD:.0%} RV），超出才上箭头。±2% RV 标签阈值与 0.01 绝对差"
             "死区为 v0.1.6 定稿口径，调整须走发布流程改常量。"
             "三端任一缺值显示「—」、前一日缺值标「无对照」。<br>")
    L.append("<b>结论层用词（v0.1.9 登记约定）</b>：下跌侧保费走贵叫「下跌保护保费走贵」、"
             "上涨侧叫「上涨敞口保费走贵」，<b>均非情绪与方向判断</b>；持平叫「预判未更新"
             "／防御定价暂停」，不叫跟随；方向溢价是「方向尾部额外定价（偏斜）」，"
             "<b>不是波动幅度</b>，幅度另看平值隐含波动率、已实现波动率、墙位。<br>")
    L.append("「已实现波动率（年化）」直接取特征表源列（采集口径），不做反推；"
             "「认沽溢价／认购溢价」＝近月虚值认沽（认购）IV − 近月平值IV，"
             "以百分点（pp）计，任一端缺值显示「—」，只给读数、不下局部贵贱结论。<br>")
    L.append("<br>")

    L.append("「主力净比」（v0.1.7 新增，v0.1.9 起随证据详情折叠）＝主力净额 ÷ "
             "自由流通市值 ×100，直接取特征表源列（官方口径），单位为%；正＝净流入（红）、"
             "负＝净流出（绿）、零＝白，沿用 A股红涨绿跌配色；当日快照、"
             "无对照日概念故不上箭头，缺值显示「—」。<br>")
    L.append(f"<b>资金配合口径（v0.1.9 新增）</b>：份额日变化（相对死区 "
             f"{FUND_SHARE_DEAD:.1%}）× 主力净比（绝对死区 {FUND_MAIN_DEAD:.2f} 个百分点）"
             "两类痕迹同向＝配合、反向＝背离、任一侧未过死区＝无信号、字段缺＝"
             "「—」；按<b>标的去重</b>统计覆盖，同一只基金挂多组不重复计数。"
             "「配合／背离」只描述两类资金痕迹是否同向，<b>不含好坏与方向</b>。<br>")
    L.append("<b>历史路径背景表口径（v0.1.9 由上一版同位置的组内路径统计表改名而来，"
             "该表本身是 v0.1.8 替代 v0.1.7 底部统计模块时所建）</b><br>")
    L.append("<b>表头＝组主五项保费当日读数＋档位</b>（组内唯一保费来源），"
             "<b>行＝组内每只标的</b>（含无自身期权的行业成员）。"
             "事件＝组主该项保费与前一交易日相比<b>变贵</b>或<b>变便宜</b>；"
             "判据<b>与折叠区各列逐字一致</b>（整体／下跌／上涨保费走相对变化"
             f"±DEAD_ZONE＝1%，下跌／上涨溢价率走绝对差±PREM_DEAD＝1个百分点），"
             "<b>持平不算一次变化、不计入</b>；持平阶段的路径即「预判未更新期路径背景」。"
             "档位（偏便宜／接近合理／略贵；负溢价／近零／正溢价）表达「贵一点还是"
             "贵了很多」，进格内小字分布。同日口径（变化当日看标的价格），"
             "仅相邻交易日配对。<br>")
    L.append("<b>同向路径的登记约定</b>：方向符合且<b>趋势没有起来</b>即记一次同向——"
             "保费变贵当日标的下跌或持平；保费变便宜当日标的上涨或持平。"
             "<b>「变贵登记为下行保护需求抬升」是登记约定</b>（把愿花更多钱买保护"
             "登记为避险情绪抬升），不代表市场必然下跌，也不是方向判断。格内百分比＝"
             "同向天数÷变化天数，<b>只数方向、不量幅度</b>；小字分数「同向/变化"
             f"天数」为分母，变化天数&lt;{FOLLOW_MIN_N} 或任一端缺值→「—」，"
             "不反推、不伪造。<b>这是已发生天数的事实统计，不作确认、不作因果、"
             "不作警报主依据，不构成买卖建议</b>；表内异常只如实披露。<br>")
    L.append("<b>为什么五项分列而不合并（v0.1.8 实测依据）</b><br>")
    L.append("把下跌／上涨两端相减当单一「净倾斜」用会失真：实测 46 只可算标的中"
             " 59% 的五项读数方向不完全一致，且日变动层面认沽保费与认购保费"
             "<b>同涨同跌</b>（六组主两端日变动相关 r＝+0.34~+0.79，n=30），"
             "两端共享「波动率水位」这一共同因子，此消彼长体现在<b>水平值的"
             "相对高低</b>而非日变动；两端相减的合成量以噪声为主（实测同组两"
             "标的倾斜读数 −87 对总体 −51、−27 对总体 −72，量级与方向均不可靠），"
             "故本表<b>不作两端相减</b>，五项分列照常呈现，读总体时以"
             "「整体保费」列为锚、其余四项为分项参考。<br>")
    L.append("死区阈值（押注 "
             f"{DEAD_ZONE:.0%}、份额 {SHARE_DEAD:.1%}）、颜色语义、"
             f"归组门槛（{MIN_COV:.0%}）、价值排序<b>沿用原型原值，定为本卡既定口径</b>；"
             "如需调整须走发布流程改阈值常量，不在卡内临时变更。<br>")
    L.append("</div>")
    return "".join(L)


# ---------------------------------------------------------------- 入口

CARD_STATUS_REL = ("data", "card_status.json")
MIN_HTML_BYTES = 1024   # 产物非空下限：防「写盘成功但内容是空壳」蒙混过关


def _write_card_status(
    status: str,
    *,
    data_date: str = "",
    stage: str = "",
    reason: str = "",
    exc_type: str = "",
    targets: Optional[List[Path]] = None,
    nbytes: int = 0,
) -> Optional[Path]:
    """把本次运行结果落到 data/card_status.json，供体检/发布后验证读取。

    ★为什么需要它：run() 必须 return 0（run_one_date 见非零退出即 break，
    日报都出不来），所以失败无法通过退出码传递。此前失败只 print [跳过]
    就蒸发——整张卡静默不生成而日链照常绿、体检 8/8。账本把「失败」变成
    可被检测的持久化状态。

    status: ok / skipped / failed
      ok      产物已落盘且非空
      skipped 设计内跳过（CardSkip：缺依赖/对照日无数据），不报警
      failed  真失败（代码异常/写盘失败/产物空壳），体检必须报警

    自身任何异常只 print 警告，绝不影响主流程（记账不该有能力弄坏产物）。
    """
    try:
        payload = {
            "status": status,
            "data_date": data_date,
            "stage": stage,
            "reason": reason,
            "exception_type": exc_type,
            "targets": [str(t) for t in (targets or [])],
            "bytes": int(nbytes),
            "generated_at": pd.Timestamp.now().isoformat(timespec="seconds"),
            "script_version": SCRIPT_VERSION,
        }
        p = PROJECT_ROOT.joinpath(*CARD_STATUS_REL)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return p
    except Exception as e:                      # noqa: BLE001
        print(f"[警告] 解读卡状态账本写入失败（不影响产物）: {e}")
        return None

def run(data_date: Optional[str] = None, output_dir: Optional[str] = None) -> int:
    """生成解读卡。任何异常都不中断日链（return 0），但失败会落状态账本。

    ★链保护与可观测性分工：return 0 必须保留（run_one_date 见非零退出即
    break，日报都出不来）；但「代码异常」记 failed 让体检报警、「设计内
    跳过」记 skipped 只提示——此前两者都只 print [跳过] 就蒸发，语义混同
    正是静默失败的根因。

    output_dir 指定时**只**写该目录（验证隔离，防写穿真实日报目录），且
    **不写状态账本**：验证跑不得把生产状态覆盖成验证态。
    """
    isolated = bool(output_dir)
    ddate = (data_date or "").strip()

    def _rec(status: str, **kw) -> None:
        if isolated:
            return
        _write_card_status(status, data_date=ddate, **kw)

    try:
        cur, prev, date, prev_date, n_days = load_pair(ddate or None)
        ov_payload = load_overlap()
        idx_names = load_index_names()
        html = render(cur, prev, date, prev_date, ov_payload, idx_names, n_days)
    except CardSkip as e:
        print(f"[跳过] 期权押注解读卡未生成：{e}")
        _rec("skipped", stage="load", reason=str(e))
        return 0
    except Exception as e:                      # noqa: BLE001
        print(f"[失败] 期权押注解读卡生成失败（{type(e).__name__}）: {e}")
        _rec("failed", stage="render", reason=str(e), exc_type=type(e).__name__)
        return 0

    fname = OUT_NAME_TPL.format(date=date)
    try:
        if output_dir:
            targets = [Path(output_dir) / fname]
        else:
            targets = [
                get_latest_reports_dir(PROJECT_ROOT) / fname,
                get_reports_dir(PROJECT_ROOT) / fname,
            ]
        for t in targets:
            t.parent.mkdir(parents=True, exist_ok=True)
            t.write_text(html, encoding="utf-8")
            print(f"[OK] 期权押注解读卡 -> {t}")
    except Exception as e:                      # noqa: BLE001
        print(f"[失败] 期权押注解读卡写盘失败（{type(e).__name__}）: {e}")
        _rec("failed", stage="write", reason=str(e), exc_type=type(e).__name__)
        return 0

    # ★产物非空校验：写盘「成功」不等于有内容。空壳 HTML 会骗过一切只看
    # 退出码或文件存在性的检查，必须量到字节数才算数。不达标只记 failed，
    # 绝不生成占位内容凑数（不伪造）。
    nbytes = len(html.encode("utf-8"))
    # ★磁盘字节必须实读：原实现 landed 只判 exists()，文件在但被写空/写截断
    #   时仍记 ok——把「渲染有内容」当成「磁盘有内容」，等于没校验落盘。
    #   判据用 >= 不用 ==：Windows 文本模式写入把 LF 转 CRLF，磁盘字节恒大于
    #   渲染字节（实测账本 61154 vs 磁盘 61641，差 487＝换行个数，非缺陷）。
    #   账本 bytes 仍记渲染字节，口径不变（测试与体检都按此比对）。
    disk = {t: (t.stat().st_size if t.exists() else 0) for t in targets}
    landed = [t for t in targets if disk[t] >= max(nbytes, MIN_HTML_BYTES)]
    if nbytes < MIN_HTML_BYTES or len(landed) != len(targets):
        short = "、".join(
            f"{t.name} 磁盘 {disk[t]}B" for t in targets
            if disk[t] < max(nbytes, MIN_HTML_BYTES)
        )
        msg = (f"渲染 {nbytes} 字节（下限 {MIN_HTML_BYTES}）、"
               f"落盘 {len(landed)}/{len(targets)}"
               + (f"；不达标：{short}" if short else ""))
        print(f"[失败] 解读卡产物不完整：{msg}")
        _rec("failed", stage="size_check", reason=msg, targets=targets, nbytes=nbytes)
        return 0

    # ★组主摘要只是日志装饰，绝不允许它有断链能力：此前这段在所有 try 之外，
    # build_groups 抛异常会穿透到 sys.exit 非零 → run_one_date break →
    # 整条日链断、主日报都出不来（正是 pitfall 明令禁止的后果）。
    try:
        groups = build_groups(cur, ov_payload, idx_names)
        for gcode, g in groups:
            print(f"  组主 {gcode} {g['name']}: 成员 {len(g['members'])} 只 "
                  + "、".join(m[0] for m in g["members"]))
    except Exception as e:                      # noqa: BLE001
        print(f"[警告] 组主摘要打印失败（产物已生成，不影响）: "
              f"{type(e).__name__}: {e}")

    _rec("ok", stage="done", targets=landed, nbytes=nbytes)
    return 0


def main() -> int:
    """命令行入口：run_all 会对每个脚本传 --date，故必须接受该参数。"""
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:                       # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(description="生成期权押注解读卡 HTML")
    ap.add_argument("--date", default=None,
                    help="数据日 YYYYMMDD，默认取历史特征表最新日")
    ap.add_argument("--output-dir", default=None,
                    help="输出目录（验证隔离用）；指定时只写该目录")
    a = ap.parse_args()
    d = (a.date or "").strip() or None
    return run(d, a.output_dir)


if __name__ == "__main__":
    sys.exit(main())
