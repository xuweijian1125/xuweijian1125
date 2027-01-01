# -*- coding: utf-8 -*-
"""人话解读卡 v1.3 守护测试（06c v0.1.11）。

锁三件事：
A. plain_interpret 五段式结构与文案红线（动机只写「可能是」、否定式免责、
   缺值不反推、solo 不反推、数字全动态、裸方向词禁止）；
B. 数据驱动：不同 prof/states/读数 → 不同故事（禁写死 159915 示例数字）；
C. 判定层零改动：判据函数源码与 v0.3.55 发布副本逐字一致，
   解读层不得重算警报（禁调 owner_alert_profile/build_group_data/apply_cooldown）。
"""
from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
OLD_RELEASE = SCRIPTS_DIR / "releases" / "v0.3.55" / "code" / "06c_betting_card.py"

# 判定层函数清单：v1.3 只许新增解读层，这些函数体必须与 v0.3.55 逐字一致
LOCKED_FUNCS = [
    "tri_state", "price_state", "fund_class", "ratio_val_label",
    "prem_state_label", "prem_change_state", "dir_premium_ratio",
    "dir_prem_rate", "_owner_metrics", "_owner_tiers",
    "owner_alert_profile", "build_group_data", "apply_cooldown",
    "group_alert_card", "build_groups", "summary_cards",
    "member_tags", "evidence_details",
]

FOLLOW_LABELS = ("整体保费", "下跌保费", "上涨保费", "下跌溢价", "上涨溢价")

# 产品名词短语（方案第五节允许）；命中点落在短语内部不算裸方向结论
NOUN_PHRASES = ("看跌保险", "看涨端", "追着买看跌", "追看跌", "加看跌保护",
                "看跌保护", "看跌持有量", "看跌合约", "看跌端", "看跌相对看涨",
                "买看跌", "押跌")
NEG = ("不", "非", "未", "禁", "≠", "而非", "别")


def _strip_tags(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", html))


def _bare_direction_hits(text: str) -> list[str]:
    """裸「看跌/看涨」命中（名词短语与否定式窗口豁免）。"""
    hits = []
    for w in ("看跌", "看涨"):
        for mt in re.finditer(w, text):
            i = mt.start()
            lo = max(0, i - 6)
            win_full = text[lo:i + len(w) + 6]
            rel = i - lo
            in_noun = any(ph in win_full and
                          win_full.find(ph) <= rel < win_full.find(ph) + len(ph)
                          for ph in NOUN_PHRASES)
            win_neg = text[max(0, i - 10):i]
            if not in_noun and not any(n in win_neg for n in NEG):
                hits.append(text[max(0, i - 20):i + 20])
    return hits


def _mk_prof(o=("down", "偏便宜"), d=("down", "偏便宜"),
             c=("flat", "接近合理"), dp=("up", "正溢价"),
             up=("up", "近零")) -> dict:
    """prof 夹具：it() 消费 state 与 pct（pct 存档位词，与生产一致）。"""
    out = {}
    for lbl, (st, tier) in zip(FOLLOW_LABELS, (o, d, c, dp, up)):
        out[lbl] = {"state": st, "pct": tier, "tier": tier,
                    "peak": None, "peak_q": None,
                    "crowd": False, "crowd_dims": []}
    return out


def _mk_row(chg=1.4, share=686.86, mainnet=0.17, has_option=1,
            pcr=0.72, vol=0.70, skew=0.10, atm=0.30,
            ws="钉区间", put_wall=2.0, call_wall=2.4) -> dict:
    return {"chg": chg, "share": share, "mainnet": mainnet,
            "has_option": has_option, "near_pcr": pcr, "near_pcr_vol": vol,
            "near_skew": skew, "near_atm_iv": atm, "near_wall_state": ws,
            "near_put_wall": put_wall, "near_call_wall": call_wall}


def _mk_prev(share=682.75, pcr=0.70, vol=0.72, skew=0.12, atm=0.32) -> dict:
    return {"share": share, "near_pcr": pcr, "near_pcr_vol": vol,
            "near_skew": skew, "near_atm_iv": atm}


VERDICT_OBS = ("高", False, 2, "观察", "观察（同类型24小时内不升级）")
_UNSET = object()  # 区分「未传参用默认」与「显式传 None 测缺值/fail-soft」


def _call(mod, prof=_UNSET, states=_UNSET, fund="配合", verdict=_UNSET,
          r=_UNSET, p=_UNSET, mix_n=0, mix_d=0, proxy_tags=None,
          gname="创业板ETF易方达", gcode="159915"):
    return mod.plain_interpret(
        "20261231", gname, gcode,
        _mk_prof() if prof is _UNSET else prof,
        ("down", "down", "flat", "up", "up") if states is _UNSET else states,
        fund, VERDICT_OBS if verdict is _UNSET else verdict,
        _mk_row() if r is _UNSET else r,
        _mk_prev() if p is _UNSET else p,
        mix_n, mix_d, proxy_tags)


@pytest.fixture
def mod(script_loader):
    return script_loader("06c_betting_card.py")


# ── A 组：五段式结构与文案红线 ──────────────────────────────────────

def test_five_sections_present(mod):
    html = _call(mod)
    text = _strip_tags(html)
    for label in ("今天发生了什么", "这代表", "可能动机", "不能误读成", "接下来看"):
        assert label in text, f"缺段：{label}"
    assert "20261231" in text and "159915" in text and "创业板ETF易方达" in text
    assert "组主自己读到期权数据" in text


def test_default_open_and_plain_class(mod):
    html = _call(mod)
    assert html.startswith('<details class="plain" open>')
    assert "人话解读（默认展开）｜把当天数据讲成市场故事" in html
    assert 'class="plain-body"' in html


def test_motive_only_possibility(mod):
    text = _strip_tags(_call(mod))
    assert "可能是" in text
    assert "这些只是推测，不是事实" in text
    assert "这说明大资金" not in text


def test_defense_warm_key_sentences(mod):
    text = _strip_tags(_call(mod))
    assert "多掏钱" in text
    assert "防御需求在升温" in text
    assert "不能读成全面恐慌" in text
    for neg in ("不是风险情绪稳定", "不是下跌可能性不高", "不是无方向震荡"):
        assert neg in text
    assert "大资金博反弹" in text  # 只允许出现在「不能读成」否定句里
    assert "不能读成「大资金博反弹」" in text


def test_disclaimer_always_first(mod):
    text = _strip_tags(_call(mod))
    assert "不是方向判断，也不是买卖信号" in text


def test_no_bare_direction_words(mod):
    for kwargs in ({}, {"prof": _mk_prof(dp=("down", "近零"),
                                         up=("down", "近零"))},
                   {"r": _mk_row(ws="破PutWall"), "fund": "背离"},
                   {"r": {}, "p": None}):
        text = _strip_tags(_call(mod, **kwargs))
        hits = _bare_direction_hits(text)
        assert not hits, f"裸方向结论：{hits}"


def test_no_jargon_stack(mod):
    text = _strip_tags(_call(mod))
    for term in ("PCR", "IV", "偏度", "GEX", "伽马", "分位", "虚值", "平值"):
        assert term not in text, f"术语泄漏：{term}"


def test_observation_conditions_2_to_4(mod):
    text = _strip_tags(_call(mod))
    seg = text.split("接下来看")[1]
    marks = re.findall(r"[①②③④]", seg)
    assert 2 <= len(marks) <= 4
    assert marks == list("①②③④")[:len(marks)]


def test_crowd_wording(mod):
    v = ("高", True, 3, "预判拥挤", "仅作复盘")
    text = _strip_tags(_call(mod, verdict=v))
    assert "预判拥挤" in text
    assert "不是仓位拥挤" in text


def test_cooldown_reason(mod):
    text = _strip_tags(_call(mod))
    assert "这组只是观察" in text
    assert "同类型刚触发过" in text


def test_mix_and_weak_proxy_reasons(mod):
    text = _strip_tags(_call(mod, mix_n=5, mix_d=8, proxy_tags=["弱", "强"]))
    assert "证据混合" in text
    assert "代理证据偏弱" in text


def test_silent_group(mod):
    v = ("低", False, 0, "静默", "仅作复盘")
    text = _strip_tags(_call(mod, verdict=v))
    assert "这组静默" in text


# ── B 组：缺值不反推 / solo / 数字动态 / 数据驱动 ───────────────────

def test_missing_values_no_backfill(mod):
    text = _strip_tags(_call(mod, prof={}, states=(), r={}, p=None))
    assert "今天没有读到现货涨跌" in text
    assert "今天没有读到份额对照" in text
    assert "主力净比无读数" in text
    assert "今天没有读到普通保险" in text
    assert "今天没有读到更远端看跌溢价" in text
    # 缺值不得凭空出现示例数字
    assert "4.11" not in text and "1.40%" not in text


def test_solo_no_backfill(mod):
    prof = _mk_prof(dp=("solo", "正溢价"))
    text = _strip_tags(_call(mod, prof=prof, p=None))
    assert "无对照" in text
    assert "防御需求在升温" not in text  # solo 不构成升温判定


def test_flat_wording(mod):
    prof = _mk_prof(o=("flat", "偏便宜"), dp=("flat", "正溢价"))
    text = _strip_tags(_call(mod, prof=prof))
    assert "预判未更新" in text


def test_numbers_dynamic(mod):
    text = _strip_tags(_call(mod))
    assert "涨1.40%" in text and "多了4.11亿份" in text and "+0.17%" in text
    # 换一组数字，文案必须跟着变（禁写死示例）
    r2 = _mk_row(chg=-2.345, share=100.0, mainnet=-0.88)
    p2 = _mk_prev(share=101.5)
    text2 = _strip_tags(_call(mod, r=r2, p=p2, fund="背离"))
    assert "跌2.35%" in text2 and "少了1.50亿份" in text2 and "-0.88%" in text2
    assert "涨1.40%" not in text2
    assert "资金面出现背离" in text2


def test_stories_differ_by_data(mod):
    """同模板、结论随数据变化：升温组 vs 收窄组故事必须不同。"""
    warm = _strip_tags(_call(mod))
    cool_prof = _mk_prof(o=("up", "略贵"), d=("up", "略贵"),
                         dp=("down", "正溢价"), up=("down", "近零"))
    cool = _strip_tags(_call(mod, prof=cool_prof,
                             r=_mk_row(pcr=0.70, vol=0.72, atm=0.34),
                             p=_mk_prev(pcr=0.72, vol=0.70, atm=0.32)))
    assert warm != cool
    assert "防御需求在升温" in warm and "防御需求在升温" not in cool
    assert "额外要价在收窄" in cool
    assert "不能读成全面恐慌" not in cool  # 非升温组不套恐慌免责模板


def test_wall_three_states(mod):
    t_in = _strip_tags(_call(mod))
    assert "2.00到2.40" in t_in and "挂单密集区" in t_in
    t_up = _strip_tags(_call(mod, r=_mk_row(ws="破CallWall")))
    assert "突破挂单密集区上沿2.40" in t_up
    t_dn = _strip_tags(_call(mod, r=_mk_row(ws="破PutWall")))
    assert "跌破挂单密集区下沿6.50" not in t_dn  # 数字必须来自输入而非写死
    assert "跌破挂单密集区下沿2.00" in t_dn
    for t in (t_in, t_up, t_dn):
        assert "不是方向结论" in t


def test_no_option_owner_wording(mod):
    text = _strip_tags(_call(mod, r=_mk_row(has_option=0)))
    assert "没有自身期权读数" in text


def test_fail_soft_bad_verdict(mod):
    html = _call(mod, verdict=None)
    assert "未能生成" in html
    assert html.startswith('<details class="plain" open>')


def test_fail_soft_bad_row(mod):
    html = _call(mod, r=None)
    assert "未能生成" in html


def test_fail_soft_never_raises(mod):
    for bad in ({"verdict": ("x",)}, {"prof": {1: 2}}, {"r": object()}):
        html = _call(mod, **bad)  # 不抛异常即合格
        assert isinstance(html, str) and html


# ── C 组：判定层零改动（源码锁）─────────────────────────────────────

def _func_sources(path: Path) -> dict[str, str]:
    src = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(src)
    out = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            seg = ast.get_source_segment(src, node)
            if seg is not None:
                out[node.name] = seg
    return out


def test_decision_layer_unchanged_vs_v0355():
    if not OLD_RELEASE.exists():
        pytest.skip("v0.3.55 发布副本不在场（回滚场景），跳过源码对账")
    old = _func_sources(OLD_RELEASE)
    new = _func_sources(SCRIPTS_DIR / "code" / "06c_betting_card.py")
    for fn in LOCKED_FUNCS:
        assert fn in old, f"基线缺函数：{fn}"
        assert fn in new, f"新版缺函数：{fn}"
        assert new[fn] == old[fn], f"判定层函数被改动：{fn}"


def test_interpret_does_not_recompute(mod):
    src = inspect.getsource(mod.plain_interpret)
    for forbidden in ("owner_alert_profile(", "build_group_data(",
                      "apply_cooldown(", "group_alert_card("):
        assert forbidden not in src, f"解读层重算判定：{forbidden}"


def test_render_wires_plain_block(mod):
    src = inspect.getsource(mod.render)
    assert "{CSS}{EXTRA_CSS}{EXTRA_CSS_V11}{EXTRA_CSS_PLAIN}" in src
    assert "plain_interpret(" in src
    # 仅组主组生成，__other__ 不生成；插入点在 alert 之后、<table> 之前
    assert 'gd["gcode"] != "__other__" and gd["gcode"] in cur.index' in src
    i_plain = src.index("plain_interpret(")
    i_table = src.index("<table><thead>")
    i_alert = src.index("group_alert_card(")
    assert i_alert < i_plain < i_table


def test_extra_css_plain_present(mod):
    assert hasattr(mod, "EXTRA_CSS_PLAIN")
    assert "details.plain" in mod.EXTRA_CSS_PLAIN
    assert "border-left" in mod.EXTRA_CSS_PLAIN