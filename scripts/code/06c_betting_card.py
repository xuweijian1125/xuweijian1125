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

SCRIPT_VERSION = "0.1.8"

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common.paths import get_latest_reports_dir, get_reports_dir  # noqa: E402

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
        "run", "_write_card_status", "_resolve_overlap_json", "load_pair",
        "load_overlap", "load_index_names", "idx_label", "_as_float",
        "tri_state", "price_state", "build_groups", "cell_bet", "cell_px",
        "render", "_other_info", "_cls", "_footnote", "ratio_val_label",
        "cell_valuation", "dir_premium_ratio", "dir_prem_rate",
        "prem_state_label", "prem_change_state", "cell_prem_rate",
        "premium_band", "cell_mainnet", "_owner_metrics",
        "_owner_tiers", "_owner_reading", "_follow_history",
        "_follow_events", "_follow_rate", "_tier_text",
        "group_follow_table",
    ],
    "preserved_features": [
        "只呈现风险定价痕迹，不含方向判断/买卖建议/价格预测",
        "组主＝有期权映射的宽基指数基金、成员＝行业指数基金，按实测覆盖率归组",
        "下跌恐慌押注＝近月虚值认沽 IV（绿系）、上涨押注＝近月虚值认购 IV（红系）",
        "三态箭头（变贵↑/变便宜↓/死区内白字无箭头），现货与份额 A股红涨绿跌",
        "当日缺数据一律显示破折号，绝不用 0 占位",
        "当日有值而对照日缺＝「无对照」白字水平读数，不判涨跌也不上色（不伪造方向）",
        "全链 fail-soft：任何异常都 return 0 不中断日链，但失败落 "
        "data/card_status.json（status=failed）供体检报警；设计内跳过记 skipped、"
        "代码异常记 failed，两者语义分开",
        "脚注披露分组口径、数据来源与缺口、各组规模、宽基互相关说明、"
        "「无对照」与「—」的区别、不适用声明",
        "v0.1.4 折叠区估值展示：已实现波动率（年化）源列直显、认沽/认购溢价"
        "（虚值−平值，pp）、IV/RV 三档估值标签（RATIO_DEAD=0.02 含边界）、"
        "平值IV与比值日变化箭头（折叠区白字纪律不变）",
        "v0.1.5 主表「保费贵贱」列：IV/RV 比值＋日变化箭头＋三档估值标签，"
        "仅有自身期权的组主评估、一律白字；折叠区去除重复比值项，"
        "hv/溢价/平值IV 读数仍留折叠区",
        "v0.1.6 五指标估值列：「保费贵贱」改名「整体保费贵贱」并移至全表首列"
        "（口径不变＝平值IV÷RV）；新增下跌/上涨方向保费（虚值IV÷RV，复用"
        "cell_valuation 三档标签与相对变化1%死区）与下跌/上涨方向溢价率"
        "（(虚值−平值)÷RV，占RV百分比一位小数、状态三档±PREM_LABEL_DEAD=0.02"
        "含边界、日变化用绝对差死区PREM_DEAD=0.01）；五列一律白字、仅有自身"
        "期权的组主评估、缺值「—」不反推、前日缺「无对照」；主表共11列",
        "v0.1.7 排版改版＋统计模块：五项估值从主表列移入每组组头汇总条"
        "（premium_band，sticky 锁定组顶；__other__ 兜底组无组主不出条）；"
        "主表 7 列新序：标的→现货现价（价格涨跌）→份额变化→主力净比→"
        "下跌恐慌押注→上涨押注→其它信息；主力净比＝mainnet 源列直显"
        "（cell_mainnet，正红负绿零白、当日快照无箭头）；卡片底部新增"
        "follow_stats_table 统计模块：六组主×五项指标 Δ保费（绝对差）与"
        "价格涨跌的同日/次日 Pearson 相关＋配对数，n<FOLLOW_MIN_N=5 显「—」，"
        "池化行合并六组主；只读观测、相关≠因果、不构成买卖建议"
        "（v0.1.7 发布记录，该底部模块已被 v0.1.8 组内表替代）",
        "v0.1.8 组内跟随度表＝事实计数统计（非相关性）：表头＝组主五项保费"
        "当日读数＋档位，行＝组内全部标的（含无期权成员，不受有没有期权"
        "对应影响，价格端取标的自身涨跌幅）；事件＝组主保费发生贵贱变化"
        "（判据复用 tri_state/prem_change_state，持平不计入），跟随＝方向"
        "符合且趋势没有起来（变贵算看跌为登记约定）；格＝跟随天数÷变化天数"
        "百分比＋档位分布小字；行按整体保费列降序＋前三标记；一律白字；"
        "变化天数<5 与兜底组不出数；实测依据写入脚注；不构成因果与买卖建议",
    ],
    "known_pitfalls": [
        "严禁加入方向/看多/看空/崩溃价/安全垫/买卖/抄底等含投资建议语义的词",
        "严禁重新引入因果检验编号、样本需求、效应值口径（能力线已整体移除）",
        "项目根必须 env 优先：__file__.parents[1] 在 releases/<版本>/code/ 下指错根",
        "必须吃下 --date：run_all 对每个脚本都传，不接则 argparse 报错断整条链",
        "异常必须 return 0：run_one_date 见非零退出即 break，日报都出不来",
        "--output-dir 指定时只写该目录，不得同时写日报目录（验证隔离，防写穿）",
        "v0.1.0(批5): 由工作区原型正式化；脚注样本天数与行业指数只数改为动态实测，"
        "原写死的「33 个交易日」「14 只行业指数」在数据刷新后即为事实漂移",
        "刻意不进 run_backfill.SCRIPT_ORDER：三处测试锁死该清单（10 项/06 家族三项）",
        "v0.1.1(批7): tri_state 新增 solo 态。★给 tri_state 加任何新状态，必须同步"
        "四处消费者 ARROW / cell_bet / cell_px / _cls——后两处是字典下标取值，"
        "漏一个即 KeyError，而 run() 是 fail-soft，结果是整张卡静默不生成",
        "solo 一律白字、禁止上 put-*/call-*/px-* 涨跌色：颜色在本卡编码的是"
        "「比昨日贵／便宜」，无对照时上色＝凭空造方向，与「不伪造」原则冲突",
        "solo 与 na 的分界只看**当日**有没有值：当日缺即 na（哪怕对照日有值），"
        "绝不能因为对照日有值就反推出一个当日读数",
        "v0.1.2(批8-C前置): run() 末尾的组主摘要打印必须留在 try 内——此前它在"
        "所有 try 之外，build_groups 抛异常会穿透到 sys.exit 非零，run_one_date "
        "见非零即 break，整条日链断、主日报都出不来",
        "状态账本只在非隔离模式写：--output-dir 验证跑必须跳过 _write_card_status，"
        "否则生产状态被验证态覆盖，体检读到假结果",
        "_write_card_status 自身异常只 print 警告、绝不抛：记账不该有能力弄坏产物",
        "产物非空下限 MIN_HTML_BYTES=1024：写盘成功不等于有内容，空壳 HTML 会骗过"
        "只看退出码或文件存在性的检查；不达标只记 failed，绝不生成占位内容凑数",
        "v0.1.4(估值展示): 溢价源列是小数须×100 再显示 pp，否则 +0.03pp 假读数；"
        "tri_state 返回文本固定 {:.4f}，IV 展示只取状态位自配 {:.2%} 格式；"
        "估值标签纯文本禁上 put-*/call-* 涨跌色（颜色只编码比昨日贵/便宜）",
        "v0.1.5(主表列): 主表加列必须同步 thead 与行内两分支（有/无自身期权"
        "各出一个 td），漏一个即整表列错位；cell_valuation 是 tri_state 的又一"
        "消费者，新增状态须同步它（ARROW 下标取值，漏即 KeyError 而 fail-soft "
        "静默丢卡）",
        "v0.1.6(五指标估值列): 主表11列，加列/移列必须同步 thead 与行内两分支"
        "（有/无自身期权各出五个 td），漏一个即整表列错位；溢价率可正可负可过零，"
        "日变化必须用绝对差（prem_change_state），禁套相对变化（分母过零爆炸/变号），"
        "也禁套 0.98/1.02 贵贱标签；整体保费分子是平值IV、方向保费分子是虚值IV，"
        "脚注必须披露口径差异不可互替；prem_change_state 沿用五态词汇复用 ARROW，"
        "新增状态须同步全部消费者（漏即 KeyError 而 fail-soft 静默丢卡）",
        "v0.1.7(组头条＋统计): CSS .group 的 overflow:hidden 会废掉 sticky，"
        "EXTRA_CSS 必须覆盖为 visible（CSS 是多行常量，update_constant 只支持"
        "单行赋值，故新样式走 EXTRA_CSS 常量随新函数块落位＋render 拼接）；"
        "主表 7 列，移列/删列必须同步 thead 与行内各分支出齐 td；组头条复用 "
        "cell_valuation/cell_prem_rate，缺值与无对照语义同主表；统计模块自读"
        "全历史且必须按 data_date 截断（防未来数据泄漏），异常只如实披露不伪造，"
        "措辞只用相关性/跟随观测，禁因果检验术语与方向结论",
        "v0.1.8(组内跟随度表): 表结构写死 6 列（表头 1+5、行内 1+5 个 td），"
        "漏一个即整表错位；跟随率禁上涨跌色（颜色只编码比昨日贵/便宜）、"
        "禁写高低好坏；「变贵算看跌」是登记约定，脚注必须写明不是方向判断；"
        "贵贱变化判据必须复用主表的 tri_state（比值三项相对变化）与"
        "prem_change_state（溢价率两项绝对差），禁止另写第三套阈值——"
        "同一张卡上下口径不一致＝同一件事给出两种说法；排序 key 要同时"
        "携带 code，sorted 元组比到 list 会 TypeError；无率行必须沉底"
        "（rank 返回 -1）不得被当成最高值；历史读取只能走 _follow_history"
        "的 data_date 截断＋缓存（漏截断＝未来数据泄漏，逐组重读＝白烧 IO）；"
        "兜底组（无组主）不渲染该表，但历史读取失败必须如实披露不得静默"
        "消失；两端相减的合成量噪声主导（实测），禁止在表内加「净倾斜」列",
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
    """拼装整页网页内容。n_days＝历史特征表实测交易日数（脚注用，不写死）。"""
    L = []
    L.append("<!DOCTYPE html><html lang=zh-CN><head><meta charset=utf-8>")
    L.append(f"<title>期权押注解读卡 {date}</title><style>{CSS}{EXTRA_CSS}</style></head><body>")
    L.append(f"<h1>期权押注解读卡 · {date}</h1>")
    L.append(f'<div class="meta">数据日 <b>{date}</b>（对照前一日 <b>{prev_date}</b>）'
             f' ｜ 标的 <b>{len(cur)}</b> 只 ｜ 有自身期权 <b>{int((cur.has_option == 1).sum())}</b> 只'
             f' ｜ 分组依据 <b>实测成分股重叠覆盖率</b>'
             f' ｜ 仅呈现定价痕迹，不含方向判断与买卖建议</div>')

    # 读法图例
    L.append('<div class="legend">')
    L.append('<b>读法</b>')
    L.append('<span class="k"><span class="put-up">■</span> 下跌恐慌押注'
             '（近月虚值认沽隐含波动率）＝市场为下跌保护付的价</span>')
    L.append('<span class="k"><span class="call-up">■</span> 上涨押注'
             '（近月虚值认购隐含波动率）＝市场为上涨敞口付的价</span>')
    L.append('<span class="k"><span class="ar">↑</span> 变贵 '
             '<span class="ar">↓</span> 变便宜 '
             '<span class="flat">白字无箭头</span> 不上不下'
             f'（相对变化 ≤{DEAD_ZONE:.0%}）</span>')
    L.append('<span class="k">现货现价 / 份额：<span class="px-up">红↑涨</span> '
             '<span class="px-down">绿↓跌</span> <span class="px-flat">白＝平</span>'
             '（A股红涨绿跌）</span>')
    L.append('<span class="k">分组：组主＝有期权映射的宽基指数基金，'
             '成员＝行业指数基金，按实测成分股重叠覆盖率归入</span>')
    L.append('<span class="k">估值五项（整体保费／下跌・上涨方向保费／'
             '下跌・上涨方向溢价率）在每组顶部汇总条（锁定组顶），一律白字不上涨跌色；'
             '方向保费箭头按相对变化（死区同上），方向溢价率箭头按<b>绝对差</b>'
             f'（死区 {PREM_DEAD:.2f}，即1个百分点占RV）</span>')
    L.append('<span class="k">组内跟随度表：百分比＝组主保费发生贵贱变化的当天，标的价格跟随（方向符合且趋势没有起来）的天数占比</span>')
    L.append('<span class="k">主力净比＝主力净额÷自由流通市值（官方口径）：'
             '<span class="px-up">红＝净流入</span> '
             '<span class="px-down">绿＝净流出</span>，当日快照无对照</span>')
    L.append('</div>')

    groups = build_groups(cur, ov_payload, idx_names)

    # 组内跟随度表（v0.1.8）：全历史按本卡数据日截断，一次读取多组复用
    try:
        follow_hist = _follow_history(date)
    except Exception:                           # noqa: BLE001
        follow_hist = None

    for gcode, g in groups:
        owner = None if gcode == "__other__" else gcode
        L.append('<div class="group">')
        L.append('<div class="gtop">')
        L.append(f'<div class="ghead"><div class="gt">{g["name"]}'
                 + (f'<span class="cd">{gcode}</span>' if owner else "")
                 + f'<span class="cd">（组内 {len(g["members"]) + (1 if owner else 0)} 只）</span></div>')
        if g.get("basis"):
            L.append(f'<div class="gb">{g["basis"]}</div>')
        L.append('</div>')
        # 组头保费汇总条（v0.1.7）：五项估值锁定组顶；兜底组无组主不出条
        if owner is not None and owner in cur.index:
            r0 = cur.loc[owner]
            p0 = prev.loc[owner] if owner in prev.index else None
            L.append(premium_band(r0, p0))
        L.append('</div>')

        L.append('<table><thead><tr>'
                 '<th>标的</th>'
                 '<th>现货现价<br><span class="sub">价格涨跌</span></th>'
                 '<th>份额变化</th>'
                 '<th>主力净比<br><span class="sub">主力净额÷自由流通市值</span></th>'
                 '<th>下跌恐慌押注<br><span class="sub">近月虚值认沽隐含波动率</span></th>'
                 '<th>上涨押注<br><span class="sub">近月虚值认购隐含波动率</span></th>'
                 '<th>其它信息（按价值后排）</th>'
                 '</tr></thead><tbody>')

        rows = ([owner] if owner else []) + [m[0] for m in g["members"]]
        mbasis = {m[0]: (m[1], m[3]) for m in g["members"]}
        for code in rows:
            if code not in cur.index:
                continue
            r = cur.loc[code]
            p = prev.loc[code] if code in prev.index else None

            def gv(f):
                """取当日字段值。"""
                return r.get(f)

            def pv(f):
                """取前一日字段值（无前一日数据时返回空）。"""
                return p.get(f) if p is not None else None

            is_owner = (code == owner)
            nm = str(r.get("name") or code)
            has_opt = int(r.get("has_option") or 0) == 1

            close = gv("close")
            chg_txt, chg_st = price_state(gv("chg"))
            sh_txt, sh_st = tri_state(gv("share"), pv("share"), SHARE_DEAD)

            L.append(f'<tr class="{"owner" if is_owner else "member"}">')

            badge = ('<span class="tag">有自身期权</span>' if has_opt
                     else '<span class="tag">无自身期权·看组主</span>')
            bs = ""
            if code in mbasis:
                btxt, is_main = mbasis[code]
                rel = ('<span class="tag tag-main">主关联</span>' if is_main
                       else '<span class="tag tag-sec">次关联</span>')
                bs = f'<div class="basis">{rel} {btxt}</div>'
            L.append(f'<td><span class="nm">{nm}</span>'
                     f'<span class="cd">{code}</span><br>{badge}{bs}</td>')

            # 现价单元格：数字用收盘价，箭头与颜色用涨跌幅
            if close is None or pd.isna(close):
                L.append('<td class="num na">—</td>')
            else:
                L.append(cell_px(f"{float(close):.3f}", chg_st,
                                 lambda v: f'{v} <span class="sub">{chg_txt}</span>'))

            # 份额单元格：数字用当日份额，副文本用份额增减
            sh_cur = gv("share")
            if sh_cur is None or pd.isna(sh_cur):
                L.append('<td class="num na">—</td>')
            else:
                delta = ""
                try:
                    if pv("share") is not None and not pd.isna(pv("share")):
                        delta = f"{float(sh_cur) - float(pv('share')):+.2f}亿份"
                except (TypeError, ValueError):
                    delta = ""
                L.append(cell_px(f"{float(sh_cur):.2f}亿", sh_st,
                                 lambda v, d=delta: f'{v} <span class="sub">{d}</span>'))

            # 主力净比列（v0.1.7）：官方口径当日快照，正＝净流入红、负＝净流出绿
            L.append(cell_mainnet(gv("mainnet")))

            # 押注两列（v0.1.7 列序后移：价格→份额→主力净比→押注）
            if has_opt:
                L.append(cell_bet(gv("near_otm_put_iv"), pv("near_otm_put_iv"), "put"))
                L.append(cell_bet(gv("near_otm_call_iv"), pv("near_otm_call_iv"), "call"))
            else:
                L.append('<td class="num na">—</td><td class="num na">—</td>')

            L.append("<td>" + _other_info(r, p, has_opt) + "</td>")
            L.append("</tr>")

        L.append("</tbody></table></div>")

        # 组内跟随度表（v0.1.8）：紧跟本组主表之后；兜底组无组主保费序列＝无统计
        # 对象不渲染；历史读不到＝异常，如实披露，不得静默消失被当成无异常。
        if owner and owner in cur.index:
            if follow_hist is None:
                L.append("<div class='band'><div class='bt'>"
                         "<span class='warn'>⚠ 本组跟随度表本次未能生成"
                         "（全历史特征表读取失败），如实披露，"
                         "不以估算或占位数值填充。</span></div></div>")
            else:
                sub = [c for c in rows if c in cur.index]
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
    """组内跟随度表（v0.1.8）：显示逻辑同上方标的组，表头＝组主五项保费数据。

    表头＝组主五项保费当日读数＋档位；行＝组内每只标的（含无自身期权的成员）。
    格＝跟随率（跟随天数÷组主该项保费发生贵贱变化的天数）＋档位分布小字。
    行按「整体保费」列跟随率降序、无率者沉底，并标出该列组内前三。一律白字，
    不上涨跌色；兜底组（无组主）不渲染，变化天数不足或异常只如实披露，
    不以估算或占位数值填充。
    """
    try:
        cells = {c: [_follow_rate(e) for e in _follow_events(hist, owner, c)]
                 for c in rows}
        if not any(rate is not None for cs in cells.values()
                   for rate, _h, _n, _t in cs):
            return ("<div class='band'><div class='bt'>本组内组主保费发生贵贱变化的"
                    f"天数不足 {FOLLOW_MIN_N} 天，不给跟随率。</div></div>")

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
             "<div class='bt'>组内跟随度（白字不上涨跌色）｜"
             f"表头＝组主 {owner} 五项保费当日读数（数据截至 {data_date}）；"
             "格内百分比＝组主该项保费发生贵贱变化的当天，该标的价格跟随的天数占比。"
             "贵贱变化判据与上方主表各列一致（持平不算变化）；跟随＝方向符合且趋势"
             "没有起来（变贵当日标的下跌或持平、变便宜当日上涨或持平），"
             "「变贵算看跌」是登记约定而非市场规律。只数方向不量幅度，"
             "是已发生天数的事实统计，不构成因果结论与买卖建议。"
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
        L.append("</tbody></table></div>")
        return "".join(L)
    except Exception as e:                      # noqa: BLE001
        return ("<div class='band'><div class='bt'><span class='warn'>⚠ 本组"
                f"跟随度表本次未能生成（{type(e).__name__}），如实披露，"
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
    """页脚：分组口径、数据来源与缺口、各组规模、宽基互相关说明、不适用声明。

    样本天数与行业基金只数一律取实测值，不写死（原型写死致数据刷新后事实漂移）。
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
             "覆盖率最高的组标「主关联」，其余标「次关联」。<br>")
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
             "而 <b>—</b> 表示<b>当日就没有该读数</b>，两者不可混同。<br>")
    L.append("<br>")

    L.append("<b>不适用声明</b><br>")
    L.append("本卡为<b>风险定价痕迹的读数</b>，回答「市场为哪些风险付了多少钱、"
             "比昨日贵还是便宜」，<b>不回答涨跌方向、不构成买卖建议</b>。<br>")
    L.append(f"历史特征表实测样本 <b>{n_days}</b> 个交易日，"
             "<b>分位判据全线冷启动</b>（分位窗口阈值 60 日），"
             "故本卡只用<b>绝对水平与日变化</b>，不用历史分位。<br>")
    L.append("<b>估值标签口径（v0.1.4 新增，v0.1.5 升主表列，v0.1.6 五指标并排）</b><br>")
    L.append(f"「整体保费贵贱」（原「保费贵贱」，v0.1.6 改名，v0.1.7 起随五项估值移入组顶汇总条，口径不变）"
             f"＝近月平值隐含波动率 ÷ 已实现波动率（年化）。估值标签三档：比值 &lt;{1 - RATIO_DEAD:.2f} 偏便宜、"
             f"&gt;{1 + RATIO_DEAD:.2f} 略贵、其间（含边界）接近合理；"
             f"缺值显示「—」。<b>标签是估值描述，不构成买卖建议</b>；"
             "颜色仍只编码「比昨日贵／便宜」，标签不上涨跌色。<br>")
    L.append("「整体保费贵贱」读数（两位小数）＋日变化箭头＋估值标签自 v0.1.7 起"
             "在每组顶部汇总条展示（锁定组顶，随滚动常驻），"
             "仅有自身期权的组主评估；一律白字不上涨跌色，"
             "「无对照」语义同上。<br>")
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
             f"状态三档：&gt;+{PREM_LABEL_DEAD:.0%} RV 正溢价、&lt;−{PREM_LABEL_DEAD:.0%} RV 负溢价、"
             "其间（含边界）近零；日变化用<b>绝对差</b>（不用相对变化），"
             f"死区 {PREM_DEAD:.2f}（即 {PREM_DEAD:.0%} RV），超出才上箭头。"
             "±2% RV 标签阈值与 0.01 绝对差死区为 v0.1.6 新口径（已确认上线），"
             "调整须走发布流程改常量。三端任一缺值显示「—」、前一日缺值标「无对照」。<br>")
    L.append("「已实现波动率（年化）」直接取特征表源列（采集口径），"
             "不做反推；「认沽溢价／认购溢价」＝近月虚值认沽（认购）IV − "
             "近月平值IV，以百分点（pp）计，任一端缺值显示「—」，"
             "只给读数、不下局部贵贱结论。<br>")
    L.append("<br>")

    L.append("「主力净比」（v0.1.7 新增列）＝主力净额 ÷ 自由流通市值 ×100，"
             "直接取特征表源列（官方口径），单位为%；正＝净流入（红）、"
             "负＝净流出（绿）、零＝白，沿用 A股红涨绿跌配色；当日快照、"
             "无对照日概念故不上箭头，缺值显示「—」。<br>")
    L.append("<b>组内跟随度表口径（v0.1.8，替代 v0.1.7 底部统计模块）</b><br>")
    L.append("显示逻辑与上方标的组一致：<b>表头＝组主五项保费当日读数＋档位</b>"
             "（组内唯一保费来源），<b>行＝组内每只标的</b>（含无自身期权的行业成员）。"
             "事件＝组主该项保费与前一交易日相比<b>变贵</b>或<b>变便宜</b>；"
             "判据<b>与主表各列逐字一致</b>（整体／下跌／上涨保费走相对变化"
             "±DEAD_ZONE＝1%，下跌／上涨溢价率走绝对差±PREM_DEAD＝1个百分点），"
             "<b>持平不算一次变化、不计入</b>。档位（偏便宜／接近合理／略贵；"
             "负溢价／近零／正溢价）表达「贵一点还是贵了很多」，进格内小字分布。"
             "同日口径（变化当日看标的价格），仅相邻交易日配对。<br>")
    L.append("<b>跟随的判定</b>：方向符合且<b>趋势没有起来</b>即记一次跟随——"
             "保费变贵当日标的下跌或持平；保费变便宜当日标的上涨或持平。"
             "<b>「变贵算看跌」是登记约定</b>（把愿花更多钱买保护登记为避险"
             "情绪抬升），不代表市场必然下跌，也不是方向判断。格内百分比＝"
             "跟随天数÷变化天数，<b>只数方向、不量幅度</b>；小字分数「跟随/变化"
             f"天数」为分母，变化天数&lt;{FOLLOW_MIN_N} 或任一端缺值→「—」，"
             "不反推、不伪造。<b>这是已发生天数的事实统计，不构成因果结论，"
             "不构成买卖建议</b>；表内异常只如实披露。<br>")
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
             f"归组门槛（{MIN_COV:.0%}）、价值排序<b>沿用原型原值，已确认为本卡既定口径</b>；"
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
