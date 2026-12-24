"""按标的信号汇总（06 v0.5.2）的回归测试。

用户要求：每个标的标题下第一行给本标的信号汇总，
不再在日报开头做全局汇总。计数口径与 v0.5.1 一致：
- 只计明确判定，中性/钉区间/牵制/变化不显著不计
- 代理机制（未验证）不计入 B 区本标的信号
- 同一标的不同维度各计一条
- 指数基准 999xxx 不计
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[1]
_CODE = _ROOT / "code"


def _mod():
    p = _CODE / "06_report.py"
    spec = importlib.util.spec_from_file_location("_t_sig", p)
    m = importlib.util.module_from_spec(spec)
    sys.modules["_t_sig"] = m
    spec.loader.exec_module(m)
    return m


def _row(code, **kw):
    base = {"code": code, "name": f"标的{code}", "has_option": 0,
            "direction_tag": "中性", "ret5": 0.0, "ret20": 0.0,
            "share_signal": "无显著信号", "share_chg_5d": 0.005,
            "near_wall_state": "", "date": "20261117"}
    base.update(kw)
    return base


def test_neutral_and_pinned_not_counted():
    m = _mod()
    r = _row("510050", has_option=1, near_wall_state="钉区间")
    st = {"mech_regime_label": "buffer", "mech_state_status": "ok"}
    bull, risk = m._collect_signals_for(r, st)
    assert bull == [] and risk == []
    line = m._signal_line(r, st)
    assert "看多 0 ｜ 风险 0" in line
    assert "无明确信号" in line


def test_bullish_signals_collected():
    m = _mod()
    cases = [
        (_row("A", direction_tag="偏强", ret5=3.0, ret20=5.0), None),
        (_row("B", share_signal="顺势加仓", share_chg_5d=0.07), None),
        (_row("C", share_signal="逆势申购", share_chg_5d=0.05), None),
        (_row("D", has_option=1, near_wall_state="破CallWall", near_dist_call=1.2), None),
    ]
    for r, st in cases:
        bull, risk = m._collect_signals_for(r, st)
        assert len(bull) == 1 and risk == [], f"{r['code']} 应计1条看多"
    bull, _ = m._collect_signals_for(cases[2][0], None)
    assert "抄底旁证" in bull[0][0], "逆势申购须标非确认"


def test_risk_signals_collected():
    m = _mod()
    cases = [
        (_row("A", direction_tag="偏弱", ret5=-3.0, ret20=-5.0), None),
        (_row("B", share_signal="顺势减仓", share_chg_5d=-0.07), None),
        (_row("C", has_option=1, near_wall_state="破PutWall", near_dist_put=-0.5), None),
        (_row("D", has_option=1), {"mech_regime_label": "amplify",
                                   "mech_amplifier_score": 0.7}),
    ]
    for r, st in cases:
        bull, risk = m._collect_signals_for(r, st)
        assert bull == [] and len(risk) == 1, f"{r['code']} 应计1条风险"
    _, risk = m._collect_signals_for(cases[3][0], cases[3][1])
    assert "机制放大" in risk[0][0]


def test_wall_break_veto_merged_same_source():
    """破墙+墙失守否决同源，合并为一条，不重复计数（v0.6.0）。"""
    m = _mod()
    r = _row("588000", has_option=1, near_wall_state="破PutWall", near_dist_put=0.46)
    st = {"mech_regime_label": "contested",
          "mech_state_status": "buffer_vetoed_by_wall_break"}
    bull, risk = m._collect_signals_for(r, st)
    assert len(risk) == 1, "同源事件应合并为1条"
    assert "跌破Put墙" in risk[0][0]
    assert "同源合并" in risk[0][0]
    assert "墙已失守" in risk[0][1]


def test_deleverage_veto_standalone_risk():
    """资金面否决（非墙失守）独立成条。"""
    m = _mod()
    r = _row("510500", has_option=1, near_wall_state="钉区间")
    st = {"mech_regime_label": "contested",
          "mech_state_status": "buffer_vetoed_by_deleverage"}
    bull, risk = m._collect_signals_for(r, st)
    assert len(risk) == 1
    assert "牵制存疑" in risk[0][0]
    assert "杠杆资金在撤" in risk[0][1]


def test_b_zone_own_deleverage_veto_counted():
    """B区自身资金面否决是独立风险信号（真实两融），与代理机制分开。"""
    m = _mod()
    r = _row("515220", has_option=0)
    st = {"mech_regime_label": "contested",
          "mech_state_status": "buffer_vetoed_by_deleverage",
          "margin_deleverage_5d": -0.102}
    bull, risk = m._collect_signals_for(r, st)
    assert len(risk) == 1
    assert "本标的资金面否决" in risk[0][0]
    assert "非代理" in risk[0][0]
    assert "-10.2%" in risk[0][1]


def test_proxy_mech_not_counted_for_b_zone():
    """B区标的即使结构行有放大标签（来自代理），也不计入。"""
    m = _mod()
    r = _row("159516", has_option=0)
    st = {"mech_regime_label": "amplify", "mech_amplifier_score": 0.8}
    bull, risk = m._collect_signals_for(r, st)
    assert bull == [] and risk == [], "代理机制未验证，不得冒充本标的信号"


def test_same_code_multi_dimension_counted_separately():
    m = _mod()
    r = _row("X", direction_tag="偏弱", ret5=-2.0, ret20=-4.0,
             share_signal="顺势减仓", share_chg_5d=-0.06)
    bull, risk = m._collect_signals_for(r, None)
    assert len(risk) == 2, "方向与份额是不同维度，各计一条"
    line = m._signal_line(r, None)
    assert "风险 2" in line


def test_index_pseudo_code_excluded():
    m = _mod()
    r = _row("999999", direction_tag="偏弱", ret5=-2.0, ret20=-4.0)
    bull, risk = m._collect_signals_for(r, None)
    assert bull == [] and risk == [], "上证指数不应计入信号"


def test_wall_break_basis_unambiguous():
    m = _mod()
    r = _row("588000", has_option=1, near_wall_state="破PutWall", near_dist_put=0.46)
    _, risk = m._collect_signals_for(r, None)
    assert "现价低于墙" in risk[0][1]
    assert "+0.46%" not in risk[0][1]


def test_judgment_lines_absent_from_daily_report():
    # v0.7.0 判断层剥离：原测试断言「A/B区标题下第一行必须是本标的信号」。
    # 用户定案「数据就是数据，判断彻底剥离」后契约反转——
    # 日报渲染产物中不得出现判断行，判定函数仍可单独调用验证口径。
    m = _mod()
    for zone, has_opt in (("A", 1), ("B", 0)):
        r = pd.Series(_row("T", has_option=has_opt, direction_tag="偏弱",
                           ret5=-2.0, ret20=-3.0))
        lines = []
        if zone == "A":
            m.build_a_section(pd.DataFrame([r]), lines, {})
        else:
            m.build_b_section(pd.DataFrame([r]), lines, {})
        body = "\n".join(lines)
        assert "本标的信号" not in body, f"{zone}区仍渲染判断信号行"
        assert "一句话" not in body, f"{zone}区仍渲染一句话判断结论"
        assert "偏强" not in body and "偏弱" not in body, f"{zone}区仍输出方向判定词"
        assert "方向净分" in body, f"{zone}区应呈现方向投票净分"
        # 判定能力本身仍在，只是不由日报渲染
        bull, risk = m._collect_signals_for(r, None)
        assert isinstance(bull, list) and isinstance(risk, list)


def test_no_global_summary_section():
    """日报不得再出现全局今日信号汇总节。"""
    src = (_CODE / "06_report.py").read_text(encoding="utf-8")
    assert "def build_signal_summary" not in src
    assert "## 今日信号汇总" not in src
    assert "build_signal_summary(today" not in src


def test_proxy_mech_uses_main_proxy_only():
    """代理机制只看主代理否决，次要代理否决不得进一句话。

    实测 bug：588000 仅占生物医药20%权重，其墙失守否决曾误进一句话，
    与结构标签行（只看主代理159915）不同词，制造技术矛盾。
    """
    m = _mod()
    sm = {
        "159915": {"mech_regime_label": "buffer", "mech_state_status": "ok"},
        "510300": {"mech_regime_label": "buffer", "mech_state_status": "ok"},
        "588000": {"mech_regime_label": "contested",
                   "mech_state_status": "buffer_vetoed_by_wall_break"},
    }
    # 生物医药主代理是159915(50%)，588000仅20%
    pm = m._proxy_mech_for("159859", sm)
    assert pm is not None
    assert "牵制" in pm
    assert "墙失守否决" not in pm, "次要代理否决不得进代理结论"
    # 半导体设备主代理是588000(70%)，其否决应呈现
    pm2 = m._proxy_mech_for("159516", sm)
    assert "墙失守否决" in pm2, "主代理否决应呈现"


def test_b_structure_line_shows_own_label():
    """B区自身标签带代码+归类原因，与汇总表逐字对应（v0.6.2）。"""
    m = _mod()
    r = pd.Series(_row("159611", has_option=0, share_signal="横盘派发",
                       share_chg_5d=-0.038))
    sm = {"159611": {"label": "H_out_of_scope"},
          "510300": {"label": "D_hedge", "mech_regime_label": "buffer",
                     "mech_state_status": "ok"}}
    lines = []
    m._append_b_structure_line_gloss(r, sm, lines)
    txt = "\n".join(lines)
    assert "自身标签 H" in txt, "须带标签代码"
    assert "横盘派发" in txt and "-3.8%" in txt, "须带份额依据"
    assert "≤5%未达F" in txt, "须说明归H原因"
    assert "主代理" in txt


def test_own_label_f_and_g_reasons():
    """F/G 自身标签也带代码与原因。"""
    m = _mod()
    r_f = pd.Series(_row("159516", has_option=0, share_signal="逆势申购",
                         share_chg_5d=0.073))
    assert "自身标签 F" in m._fmt_own_label("F_share_divergence", r_f)
    assert ">5%" in m._fmt_own_label("F_share_divergence", r_f)
    r_g = pd.Series(_row("159736", has_option=0, share_signal="无显著信号",
                         share_chg_5d=-0.004))
    assert "自身标签 G" in m._fmt_own_label("G_no_option", r_g)


def test_bull_share_labeled_pangzheng():
    """份额类看多称看多旁证，反向证据单独标（v0.6.1）。"""
    m = _mod()
    r = {"share_signal": "逆势申购", "share_chg_5d": 0.073,
         "direction_tag": "偏弱", "has_option": 0, "proxy_n": 0,
         "mainnet": -0.71, "ret5": -11.29}
    txt = m.interpret_row(r, False, None)
    assert "看多旁证：" in txt
    assert "反向：" in txt, "反向证据须单独标明"
    assert "份额逆势申购" in txt


def test_a_zone_gex_conflict_in_one_liner():
    """A区近远月GEX符号相反时一句话须如实提示（v0.6.1）。"""
    m = _mod()
    r = pd.Series(_row("510300", has_option=1, near_gex=2.0e10, far_gex=-6.0e9,
                       near_wall_state="钉区间"))
    st = {"mech_regime_label": "buffer", "mech_state_status": "ok"}
    txt = m.interpret_row(r, True, st)
    assert "远月GEX放大" in txt, "近远月矛盾须进一句话"
    assert "净额待观察" in txt


def test_all_gex_negative_explicit():
    """全到期GEX为负时明示放大风险未计入机制层（v0.6.3）。"""
    m = _mod()
    r = pd.Series(_row("510500", has_option=1, near_gex=2.0e8, far_gex=-5.0e9,
                       all_gex=-1.1e9, near_wall_state="钉区间"))
    st = {"mech_regime_label": "buffer", "mech_state_status": "ok"}
    txt = m.interpret_row(r, True, st)
    assert "全到期GEX为负" in txt
    assert "放大风险未计入机制层" in txt
    assert "净额待观察" not in txt, "全到期为负不应再笼统待观察"


def test_no_veto_wording_not_false_claim():
    """未触发否决不得写成未去杠杆（事实错误，v0.6.3）。"""
    m = _mod()
    r = pd.Series(_row("159611", has_option=0))
    sm = {"159611": {"label": "H_out_of_scope"},
          "510300": {"label": "D_hedge", "mech_regime_label": "buffer",
                     "mech_state_status": "ok"}}
    lines = []
    m._append_b_structure_line_gloss(r, sm, lines)
    txt = "\n".join(lines)
    assert "未触发否决" in txt
    assert "未去杠杆" not in txt, "不得声称未去杠杆（可能去杠杆只是未达阈值）"


def test_minor_proxy_wall_break_noted():
    """次要代理破墙须作旁证单列，不触发否决（v0.6.3）。"""
    m = _mod()
    r = pd.Series(_row("159859", has_option=0))
    sm = {"159859": {"label": "H_out_of_scope"},
          "159915": {"label": "E_normal", "mech_regime_label": "buffer",
                     "mech_state_status": "ok"},
          "510300": {"label": "D_hedge", "mech_regime_label": "buffer",
                     "mech_state_status": "ok"},
          "588000": {"label": "H_out_of_scope", "mech_regime_label": "contested",
                     "mech_state_status": "buffer_vetoed_by_wall_break"}}
    lines = []
    m._append_b_structure_line_gloss(r, sm, lines)
    txt = "\n".join(lines)
    assert "次要代理588000破墙" in txt
    assert "仅旁证，不触发否决" in txt


def test_999999_own_label_no_share_data():
    """999999自身标签须标无份额数据，非信号弱（v0.6.3）。"""
    m = _mod()
    r = pd.Series(_row("999999", has_option=0, share_signal="无份额数据"))
    txt = m._fmt_own_label("G_no_option", r)
    assert "指数基准" in txt
    assert "无份额数据" in txt


def test_ai_reading_protocol_present():
    """日报须含AI阅读协议（v0.6.3）。"""
    src = (_CODE / "06_report.py").read_text(encoding="utf-8")
    assert "## AI 阅读协议" in src
    assert "以否决后标签为准" in src
    assert "相对评分非概率" in src


def _sm_minor_wall():
    return {"159859": {"label": "H_out_of_scope"},
            "159915": {"label": "E_normal", "mech_regime_label": "buffer",
                       "mech_state_status": "ok"},
            "510300": {"label": "D_hedge", "mech_regime_label": "buffer",
                       "mech_state_status": "ok"},
            "588000": {"label": "H_out_of_scope", "mech_regime_label": "contested",
                       "mech_state_status": "buffer_vetoed_by_wall_break"}}


def test_minor_proxy_note_in_signal_line_not_counted():
    """次要代理破墙旁证进信号栏单列，但不计信号计数（v0.6.4）。"""
    m = _mod()
    r = pd.Series(_row("159859", has_option=0, share_signal="逆势申购",
                       share_chg_5d=0.049, direction_tag="偏弱", ret5=-6.35, ret20=-5.35))
    sm = _sm_minor_wall()
    line = m._signal_line(r, sm.get("159859"), sm)
    assert "旁证：次要代理588000破墙" in line
    assert "不计信号" in line
    # 计数不含旁证：看多1(份额)+风险1(方向)，旁证不加成2
    assert "看多 1 ｜ 风险 1" in line


def test_minor_proxy_note_in_one_liner():
    """次要代理破墙旁证也进一句话，与信号栏一致（v0.6.4）。"""
    m = _mod()
    r = pd.Series(_row("159859", has_option=0, share_signal="逆势申购",
                       share_chg_5d=0.049, direction_tag="偏弱", ret5=-6.35, ret20=-5.35))
    sm = _sm_minor_wall()
    txt = m.interpret_row(r, False, sm.get("159859"), sm)
    assert "旁证：次要代理588000破墙" in txt


def test_518880_own_label_g():
    """518880结构行须补自身标签G（商品类），使汇总可复核（v0.6.4）。"""
    m = _mod()
    r = pd.Series(_row("518880", has_option=0, share_signal="无显著信号",
                       share_chg_5d=-0.0004))
    sm = {"518880": {"label": "G_no_option"}}
    lines = []
    m._append_b_structure_line_gloss(r, sm, lines)
    txt = "\n".join(lines)
    assert "自身标签 G" in txt
    assert "商品类" in txt