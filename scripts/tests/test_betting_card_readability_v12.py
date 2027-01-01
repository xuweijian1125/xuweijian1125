"""06c 可读性改版 v1.2（v0.1.10）守护测试：四卡人话化／组卡五行／成员标签／
口径折叠／冷却文案。

本轮只动界面与文案层，判据与数据层零触碰，故守护重点是「表述不变量」：
1. 走贵/走便宜后必带（当前档位），档位取 prof[lbl]["pct"] 同源；反向用「当前仍X」，
   缺档位写（当前缺值）——「走贵」不等于已经很贵，漏括号即制造方向歧义。
2. 卡②主标题禁写「样本不足」；窗口不足单独交代「暂不判定」；__other__ 兜底组
   不得混入温度/高峰/拥挤/可判定统计。
3. 组卡 verdict 必须由外部传入不重算（重算得未冷却等级，顶部与组卡两种说法）；
   proxy_tags 可选参向后兼容。
4. 成员方向标签冠「组主：」带（代理），只给侧别摘要；白字不上涨跌色。
5. 口径折叠块数字全动态（mix_n/mix_d 传入、阈值引用同源常量），禁写死。
6. 冷却仅文案改人话「同类型24小时内不升级」，判据体不动（低档/短历史原样返回）。
7. fail-soft：任何坏输入不得抛异常（run 恒 return 0，抛异常＝整张卡静默不生成）。

只调用纯函数、不跑 run()，不触碰任何真实产物。
"""
from __future__ import annotations

import pandas as pd
import pytest

SCRIPT = "06c_betting_card.py"

DIRECTION_COLORS = ("put-up", "put-down", "call-up", "call-down",
                    "px-up", "px-down")


@pytest.fixture
def mod(script_loader):
    return script_loader(SCRIPT)


def _prof(mod, states=None, tiers=None, n_obs=None):
    """组卡/今天/现在行的最小夹具：五项 state＋pct，可选窗口样本数。"""
    st = states if states is not None else ["flat"] * 5
    ti = tiers if tiers is not None else ["接近合理"] * 5
    p = {lbl: {"state": st[k], "pct": ti[k], "peak": "无高峰",
               "crowd": "无拥挤"}
         for k, lbl in enumerate(mod._FOLLOW_COLS)}
    if n_obs is not None:
        p["_n_obs"] = n_obs
    return p


# ------------------------------------------------- _chg_phrase：档位必带

def test_chg_phrase_up_down_must_carry_current_tier(mod):
    p = _prof(mod, ["up", "down", "flat", "solo", "na"],
              ["略贵", "偏便宜", "接近合理", "近零", "—"])
    assert mod._chg_phrase(p, 0) == "整体保费走贵（当前略贵）"
    assert mod._chg_phrase(p, 1) == "下跌保护保费走便宜（当前偏便宜）"


def test_chg_phrase_opposite_direction_uses_still(mod):
    """变化方向与当前档位相反：走贵但仍偏便宜／走便宜但仍略贵。"""
    p = _prof(mod, ["up", "down", "up", "down", "flat"],
              ["偏便宜", "略贵", "负溢价", "正溢价", "接近合理"])
    assert mod._chg_phrase(p, 0) == "整体保费走贵（当前仍偏便宜）"
    assert mod._chg_phrase(p, 1) == "下跌保护保费走便宜（当前仍略贵）"
    assert mod._chg_phrase(p, 2) == "上涨敞口保费走贵（当前仍负溢价）"
    assert mod._chg_phrase(p, 3) == "下跌尾部额外定价走便宜（当前仍正溢价）"


@pytest.mark.parametrize("tier", ["—", None, ""])
def test_chg_phrase_missing_tier_explicit(mod, tier):
    p = _prof(mod, ["up"] + ["flat"] * 4, [tier] + ["接近合理"] * 4)
    assert mod._chg_phrase(p, 0) == "整体保费走贵（当前缺值）"


def test_chg_phrase_non_direction_states_no_paren(mod):
    p = _prof(mod, ["flat", "solo", "na", "flat", "flat"])
    assert mod._chg_phrase(p, 0) == "整体保费预判未更新"
    assert mod._chg_phrase(p, 1) == "下跌保护保费无对照"
    assert mod._chg_phrase(p, 2) == "上涨敞口保费缺值"


def test_chg_phrase_tier_from_prof_pct_same_source(mod, code_dir):
    """档位必须读 prof[lbl]['pct']（与折叠区同源），禁另写比较。"""
    src = (code_dir / SCRIPT).read_text(encoding="utf-8")
    assert 'tier = prof[lbl]["pct"]' in src


# ------------------------------------------------- _today_line / _now_line

def test_today_line_all_flat_single_sentence(mod):
    out = mod._today_line(_prof(mod))
    assert out == "5项预判未更新（防御定价暂停）"


def test_today_line_changed_items_carry_tier_flat_summarized(mod):
    p = _prof(mod, ["up", "flat", "flat", "na", "solo"],
              ["略贵", "接近合理", "接近合理", "—", "近零"])
    out = mod._today_line(p)
    assert "整体保费走贵（当前略贵）" in out
    assert "其余2项预判未更新" in out
    assert "2项缺值／无对照" in out
    # 未变化项不得逐项罗列
    assert "下跌保护保费预判未更新" not in out


def test_now_line_insufficient_window_no_verdict(mod):
    out = mod._now_line(_prof(mod), "样本不足", "样本不足")
    assert "分位窗口不足，高峰／拥挤暂不判定" in out
    assert "样本不足" not in out


def test_now_line_no_peak_no_crowd(mod):
    out = mod._now_line(_prof(mod), "无高峰", "无拥挤")
    assert out.endswith("无高峰、无拥挤")


def test_now_line_partial_insufficient_window(mod):
    out = mod._now_line(_prof(mod), "样本不足", "预判拥挤")
    assert "高峰：窗口不足暂不判定" in out
    assert "预判拥挤：预判拥挤" in out


# ------------------------------------------------- _why_line：升级条件人话

def test_why_line_cooldown_observation(mod):
    out = mod._why_line("观察", "观察（同类型24小时内不升级）",
                        ["up"] * 5, "配合", "高峰", "预判拥挤")
    assert "同类型警报昨日已触发，24小时内不升级" in out
    assert "不是没变化，也不是方向信号" in out
    assert "不构成方向判断" in out


def test_why_line_plain_observation_states_upgrade_conditions(mod):
    out = mod._why_line("观察", "继续观察", ["up"] * 5, "无信号",
                        "无高峰", "无拥挤")
    assert "资金无信号" in out
    assert "未达到「防御升温／预判拥挤」的升级条件" in out
    assert "不构成方向判断" in out


def test_why_line_crowd_disclaimer(mod):
    for al in ("预判拥挤", "显著拥挤"):
        out = mod._why_line(al, "触发检查清单", ["flat"] * 5, "配合",
                            "高峰停留", al)
        assert "不是仓位拥挤、不是反向信号" in out
        assert "不构成方向判断" in out


def test_why_line_every_level_has_compliance_tail(mod):
    """合规尾句按语义校验：防御升温分支的定稿文案是「不是方向判断，
    也不是买卖信号」，与「不构成方向判断」同义——锁字面会把正确代码判失败。"""
    for al in ("证据不足", "显著拥挤", "预判拥挤", "防御升温", "观察",
               "拥挤松动", "静默"):
        out = mod._why_line(al, "使用方式", ["flat"] * 5, "无信号",
                            "无高峰", "无拥挤")
        assert ("不构成方向判断" in out
                or ("不是方向判断" in out and "不是买卖信号" in out)), \
            f"{al} 缺合规尾句"


# ------------------------------------------------- _caliber_details：动态口径

def test_caliber_details_numbers_dynamic_not_hardcoded(mod):
    out = mod._caliber_details(15, 92)
    assert "共 92 格" in out and "15 格" in out
    out2 = mod._caliber_details(3, 10)
    assert "共 10 格" in out2 and "3 格" in out2
    # 旧规划期口径不得写死
    assert "184" not in out and "76 格" not in out


def test_caliber_details_thresholds_from_constants(mod):
    out = mod._caliber_details(0, 0)
    assert f"近 {mod.PEAK_LOOKBACK} 日分位" in out
    assert f"{mod.PEAK_HI_Q:.0%}" in out and f"{mod.PEAK_VHI_Q:.0%}" in out
    assert f"{mod.PROXY_STRONG:.0%}" in out and f"{mod.PROXY_MID:.0%}" in out
    assert f"{mod.FUND_SHARE_DEAD:.1%}" in out


def test_caliber_details_folded_reuses_path_style(mod):
    out = mod._caliber_details(1, 2)
    assert out.startswith('<details class="path">')
    assert "口径说明" in out
    assert "不是仓位拥挤、不是反向信号" in out


# ------------------------------------------------- member_tags：组主冠词

def test_member_tags_proxy_row_prefixed_and_marked(mod):
    out = mod.member_tags("组主代理", "强", ["na", "up", "na", "na", "na"],
                          "配合")
    assert "组主：下跌侧升温（代理）" in out
    assert "组主代理·代理强" in out
    assert "证据充分" in out          # 强代理＝证据充分（evidence_grade 同源）


def test_member_tags_own_row_no_proxy_prefix(mod):
    out = mod.member_tags("自身读数", None, ["na", "na", "up", "na", "na"],
                          "背离")
    assert "上涨侧升温" in out
    assert "组主：" not in out and "（代理）" not in out
    assert "证据充分" in out


def test_member_tags_no_reading_row(mod):
    out = mod.member_tags("无读数", None, ["na"] * 5, "缺值")
    assert "无保费读数" in out
    assert "证据不足" in out


@pytest.mark.parametrize("states,side", [
    (["na", "up", "up", "na", "na"], "双向升温"),
    (["na", "down", "down", "na", "na"], "双侧保费回落"),
    (["na"] * 5, "缺值／无对照"),
    (["solo"] * 5, "缺值／无对照"),
    (["flat"] * 5, "预判未更新"),
])
def test_member_tags_side_summary_states(mod, states, side):
    out = mod.member_tags("组主代理", "中", states, "无信号")
    assert f"组主：{side}（代理）" in out


def test_member_tags_white_text_no_direction_color(mod):
    """标签只许 tg/tg-src/tg-na 类，禁任何涨跌色（颜色只编码比昨日贵/便宜）。"""
    for src, px in (("自身读数", None), ("组主代理", "弱"), ("无读数", None)):
        out = mod.member_tags(src, px, ["up", "down", "flat", "solo", "na"],
                              "配合")
        for bad in DIRECTION_COLORS:
            assert bad not in out
        assert "走贵" not in out and "走便宜" not in out  # 不逐项重复组卡


# ------------------------------------------------- group_alert_card：五行

def _card(mod, **kw):
    args = dict(gname="测试组", gcode="510050",
                prof=_prof(mod, ["up"] + ["flat"] * 4,
                           ["略贵"] + ["接近合理"] * 4, n_obs=[20] * 5),
                source="自身读数", proxy=None, states=["up"] + ["flat"] * 4,
                fund="配合", n_members=3, mix_note="",
                verdict=("无高峰", "无拥挤", [], "观察", "继续观察"))
    args.update(kw)
    return mod.group_alert_card(**args)


def test_group_card_five_rows(mod):
    html = _card(mod)
    for tag in ("<b>今天</b>：", "<b>现在</b>：", "<b>证据</b>：",
                "<b>下一步</b>："):
        assert tag in html, f"组卡缺行 {tag}"
    assert "为什么只是观察" in html
    assert "状态：观察（不升级）" in html


def test_group_card_verdict_not_recomputed(mod):
    """verdict 传入必须原样消费：states 全 flat 若重算会得静默，
    传入显著拥挤就必须显示显著拥挤（含冷却后等级同理）。"""
    html = _card(mod, states=["flat"] * 5,
                 prof=_prof(mod, n_obs=[20] * 5),
                 verdict=("高峰停留", "显著拥挤", ["停留"], "显著拥挤",
                          "触发检查清单"))
    assert "显著拥挤" in html
    assert "静默" not in html
    assert "不把拥挤当反向信号" in html


def test_group_card_cooldown_verdict_consumed(mod):
    html = _card(mod, verdict=("高峰", "预判拥挤", [], "观察",
                               "观察（同类型24小时内不升级）"))
    assert "同类型24小时内不升级" in html
    assert "同类型警报昨日已触发" in html


def test_group_card_proxy_tags_optional_backward_compat(mod):
    """v0.1.9 调用方式（不传 proxy_tags）不得报错、不得出现代理计数段。"""
    html = _card(mod)
    assert "；代理" not in html
    html2 = _card(mod, proxy_tags=["强", "中", "弱", None])
    assert "代理强1、中1、弱1、缺1" in html2


def test_group_card_insufficient_window_disclosed(mod):
    html = _card(mod, prof=_prof(mod, n_obs=[7] * 5))
    assert "不足满窗20日" in html
    assert "高峰／拥挤暂不判定" in html


def test_group_card_fail_soft_on_broken_prof(mod):
    html = mod.group_alert_card("坏组", "000000", None, "自身读数", None,
                                ["flat"] * 5, "缺值", 0, "",
                                verdict=("无高峰", "无拥挤", [], "静默", ""))
    assert "未能生成" in html
    assert "不以估算或占位结论填充" in html


# ------------------------------------------------- summary_cards：四卡

def _gd(gcode, alert="静默", peak="无高峰", crowd="无拥挤", proxy_tags=()):
    return {"gcode": gcode, "alert": alert, "peak": peak, "crowd": crowd,
            "proxy_tags": list(proxy_tags)}


def _cards(mod, gds=None, **kw):
    args = dict(groups_data=gds if gds is not None else
                [_gd("510050", "观察", proxy_tags=["强", "中"]),
                 _gd("510300", "静默", proxy_tags=["弱"])],
                n_total=5, own_codes={"510050", "510300"},
                proxy_codes={"510050", "510300", "159915"},
                fund_cnt={"配合": 2, "背离": 1, "无信号": 1, "缺值": 1},
                mix_n=15, mix_d=92)
    args.update(kw)
    return mod.summary_cards(**args)


def test_summary_four_cards_titles(mod):
    html = _cards(mod)
    for t in ("① 今天要不要升级警报", "② 有没有高峰或拥挤",
              "③ 资金配合（份额日变化 × 主力净比）",
              "④ 证据是自身读数还是代理"):
        assert t in html, f"缺卡 {t}"
    assert "未能生成" not in html


def test_summary_card2_head_never_says_insufficient_sample(mod):
    """卡②主标题禁写「样本不足」：窗口不足单独交代「暂不判定」。"""
    gds = [_gd("510050", "证据不足", "样本不足", "样本不足"),
           _gd("510300", "观察")]
    html = _cards(mod, gds=gds)
    head2 = html.split("② 有没有高峰或拥挤")[1].split("</div>")[1]
    assert "样本不足" not in head2
    assert "可判定的 1 个组主" in head2
    assert "1 个组主窗口不足，暂不判定" in head2


def test_summary_other_group_excluded_from_temperature(mod):
    """__other__ 兜底组不得混入温度/高峰/拥挤/可判定统计。"""
    gds = [_gd("510050", "观察"),
           _gd("__other__", "显著拥挤", "显著高峰", "显著拥挤")]
    html = _cards(mod, gds=gds)
    assert "1 个组主：" in html
    assert "今天不升级警报" in html
    assert "可判定的 1 个组主：无高峰、无拥挤" in html
    assert "另有无归属组 1 个" in html


def test_summary_hot_takes_most_severe_not_average(mod):
    gds = [_gd("510050", "静默"), _gd("510300", "防御升温"),
           _gd("159915", "观察")]
    html = _cards(mod, gds=gds)
    assert "今天有组主防御升温（先观察）" in html
    gds2 = gds + [_gd("588000", "显著拥挤", "显著高峰", "显著拥挤")]
    html2 = _cards(mod, gds=gds2)
    assert "今天有组主触发检查清单" in html2


def test_summary_coverage_counts(mod):
    html = _cards(mod)
    # 自身2 代理1（proxy_codes−own_codes）无读数2＝5
    assert "自身期权读数 2/5" in html
    assert "组主代理 1/5" in html
    assert "无读数 2/5" in html
    # 资金覆盖不含缺值：2+1+1=4
    assert "（覆盖 4/5）" in html
    assert "证据混合 15 格" in html


def test_summary_fail_soft_on_broken_input(mod):
    html = mod.summary_cards(None, 5, set(), set(), {}, 0, 0)
    assert "未能生成" in html
    assert "不以估算或占位结论填充" in html


# ------------------------------------------------- apply_cooldown：仅文案

def test_cooldown_low_levels_return_unchanged(mod):
    hist = pd.DataFrame({"date": ["20261228", "20261229", "20261230"],
                         "code": ["510050"] * 3})
    for al in ("静默", "观察", "证据不足"):
        assert mod.apply_cooldown(hist, "510050", "510050", al,
                                  "使用方式", "无高峰", "无拥挤") == (al, "使用方式")


def test_cooldown_short_history_returns_unchanged(mod):
    hist = pd.DataFrame({"date": ["20261229", "20261230"],
                         "code": ["510050"] * 2})
    al, use = mod.apply_cooldown(hist, "510050", "510050", "防御升温",
                                 "触发检查清单", "高峰", "无拥挤")
    assert (al, use) == ("防御升温", "触发检查清单")


def test_cooldown_new_phrase_locked_old_phrase_gone(mod, code_dir):
    src = (code_dir / SCRIPT).read_text(encoding="utf-8")
    assert '"观察（同类型24小时内不升级）"' in src
    # 旧返回文案不得再作为返回值出现（docstring 里的沿革说明除外）
    assert 'return "观察", "观察（同类型警报 24 小时内冷却）"' not in src


# ------------------------------------------------- render 接线（源码级锁）

def test_render_wires_caliber_and_three_css_segments(mod, code_dir):
    """口径折叠必须动态接线（mix_n/mix_d 传入）；样式三段拼接不得漏段。"""
    src = (code_dir / SCRIPT).read_text(encoding="utf-8")
    assert "_caliber_details(mix_n, mix_d)" in src
    assert "{CSS}{EXTRA_CSS}{EXTRA_CSS_V11}" in src
