"""两融数据接入的回归测试。

锁住的都是实测踩过的坑，不是假想：
- 深市数值带千分位逗号且为字符串，直接 to_numeric 会全 NaN
- 深市无偿还额列，禁止用「买入−余额差分」反推（实测误差 0.53 亿）
- 深市比沪市晚一天披露，最新日缺失属正常
- 5日变化率必须按交易日历对齐，不能对该标的已有行 shift(5)
- 缺文件一律 NaN + 状态登记，不得阻断主流程
- 去杠杆 != 强平：mech_leverage_pressure 必须保持 NaN
- buffer 高分但资金在撤时必须降级为 contested
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parent.parent
_CODE = _ROOT / "code"


def _load(name: str, rel: str):
    p = _CODE / rel
    if not p.exists():
        pytest.skip(f"缺少 {rel}")
    spec = importlib.util.spec_from_file_location(name, p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _margin():
    return _load("_t_margin", "common/margin_data.py")


def _mech():
    return _load("_t_mech_m", "common/mechanism_state.py")


# ---------- 解析口径 ----------

def test_thousands_separator_parsed():
    """深市 '1,178,352,961' 必须解析成数值，不能变 NaN。"""
    m = _margin()
    assert m._num("1,178,352,961") == 1178352961.0
    assert m._num("1，178") == 1178.0, "全角逗号也要处理"
    assert np.isnan(m._num("-"))
    assert np.isnan(m._num(""))
    assert np.isnan(m._num(None))


def test_szse_repay_never_derived():
    """深市偿还额必须 NaN。反推公式在源码里不得出现。"""
    m = _margin()
    src = Path(m.__file__).read_text(encoding="utf-8")
    # 不得出现用余额差分反推偿还额的实现
    assert "repay_implied" not in src, "禁止反推偿还额"
    assert "balance.shift" not in src or "repay" not in src.split("balance.shift")[0][-200:]


def test_missing_dir_returns_empty_not_raise(tmp_path):
    """数据目录不存在时返回空面板，不抛异常。"""
    m = _margin()
    p = m.load_margin_panel(tmp_path / "不存在的目录")
    assert isinstance(p, pd.DataFrame)
    assert p.empty


def test_margin_state_missing_is_nan_not_zero():
    """缺数据必须 NaN + 状态登记，不得填 0 伪造无压力。"""
    m = _margin()
    st = m.margin_state_of("510050", "20261113", pd.DataFrame())
    assert st["margin_data_status"] == "no_file"
    assert np.isnan(st["margin_deleverage_5d"])
    assert st["margin_source"] == "missing"


# ---------- 窗口对齐 ----------

def _panel_with_gap():
    """造一个深市缺最新日的场景：A 有6天，B 只有5天。"""
    dates = ["20261106", "20261109", "20261110", "20261111", "20261112", "20261113"]
    rows = []
    for i, d in enumerate(dates):
        rows.append({"date": d, "code": "A", "margin_balance": 100.0 + i,
                     "margin_buy": 10.0, "margin_repay": 9.0,
                     "margin_source": "sse"})
    for i, d in enumerate(dates[:-1]):   # B 缺最后一天
        rows.append({"date": d, "code": "B", "margin_balance": 200.0 + i,
                     "margin_buy": 20.0, "margin_repay": np.nan,
                     "margin_source": "szse"})
    return pd.DataFrame(rows)


def test_window_aligned_to_calendar_not_row_shift():
    """缺日的标的不得把5日窗口算成跨6天。"""
    m = _margin()
    out = m.compute_margin_metrics(_panel_with_gap())
    b_last = out[(out["code"] == "B") & (out["date"] == "20261112")]
    # B 只有5个观测，不足6个 → 必须 NaN，不能给错位值
    assert np.isnan(b_last["margin_deleverage_5d"].iloc[0])


def test_window_needs_six_observations():
    """窗口内6个观测缺一即 NaN。"""
    m = _margin()
    out = m.compute_margin_metrics(_panel_with_gap())
    a = out[out["code"] == "A"].sort_values("date")
    assert a["margin_deleverage_5d"].iloc[:5].isna().all(), "前5天不足6观测"
    assert pd.notna(a["margin_deleverage_5d"].iloc[5]), "第6天应可算"


def test_window_value_correct():
    """6天线性增长 100→105，5日变化率应为 5/100。"""
    m = _margin()
    out = m.compute_margin_metrics(_panel_with_gap())
    v = out[(out["code"] == "A") & (out["date"] == "20261113")][
        "margin_deleverage_5d"].iloc[0]
    assert abs(v - 0.05) < 1e-9


# ---------- 机制层 ----------

def test_deleverage_pressure_direction():
    """余额下跌→压力高；上涨→压力0，不得为负。"""
    m = _mech()
    assert m._deleverage_pressure({"margin_deleverage_5d": -0.15}) == 1.0
    assert m._deleverage_pressure({"margin_deleverage_5d": -0.075}) == pytest.approx(0.5)
    assert m._deleverage_pressure({"margin_deleverage_5d": 0.05}) == 0.0
    assert np.isnan(m._deleverage_pressure({"margin_deleverage_5d": np.nan}))


def test_leverage_pressure_stays_nan():
    """真强平判据无数据源，必须恒 NaN，不得被去杠杆冒名顶替。"""
    m = _mech()
    out = m.compute_mechanism_state({
        "proxy_gamma_score": 1.0, "near_wall_state": "钉区间",
        "margin_deleverage_5d": -0.20,
    })
    assert np.isnan(out["mech_leverage_pressure"])
    assert "mech_leverage_pressure" in out["mech_state_missing"]
    assert pd.notna(out["mech_deleverage_pressure"])


def test_buffer_vetoed_by_deleverage():
    """期权结构偏牵制但资金大幅撤离 → 必须 contested，不能报 buffer。

    实测反例：515220 余额5日跌31.9%，原实现仍判 buffer 0.72。
    """
    m = _mech()
    row = {"proxy_gamma_score": 1.0, "near_wall_state": "钉区间"}
    calm = m.compute_mechanism_state(dict(row, margin_deleverage_5d=0.0))
    assert calm["mech_regime_label"] == "buffer"
    flee = m.compute_mechanism_state(dict(row, margin_deleverage_5d=-0.30))
    assert flee["mech_regime_label"] == "contested"
    assert flee["mech_state_status"] == "buffer_vetoed_by_deleverage"
    # 评分公式不变，只改标签（保持口径可比）
    assert calm["mech_buffer_score"] == flee["mech_buffer_score"]


def test_no_veto_when_margin_missing():
    """两融缺失时不得否决——无数据不等于有压力。"""
    m = _mech()
    out = m.compute_mechanism_state({
        "proxy_gamma_score": 1.0, "near_wall_state": "钉区间",
    })
    assert out["mech_regime_label"] == "buffer"
    assert "mech_deleverage_pressure" in out["mech_state_missing"]


def test_contested_in_regime_list():
    m = _mech()
    assert "contested" in m.MECH_REGIMES


def test_new_columns_declared():
    m = _mech()
    for c in ("mech_deleverage_pressure", "mech_margin_level_ratio"):
        assert c in m.MECH_COLUMNS


# ---------- 日报透传 ----------

def test_report_passes_margin_columns(script_loader):
    """白名单映射必须透传两融列，否则日报读不到。"""
    mod = script_loader("06_report.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    i = src.find("def _load_structure_map")
    seg = src[i:i + 2200]
    for k in ("margin_deleverage_5d", "mech_deleverage_pressure"):
        assert k in seg, f"{k} 未透传"


def test_margin_suffix_hidden_when_missing():
    """无两融数据时不显示，不编造。"""
    mod = _load("_t_rep_m", "06_report.py")
    assert mod._margin_suffix({}) == ""
    assert mod._margin_suffix({"margin_deleverage_5d": np.nan}) == ""
    s = mod._margin_suffix({"margin_deleverage_5d": -0.142,
                            "margin_repay_buy_ratio": 1.0})
    assert "去杠杆" in s
    assert "强平" not in s, "措辞不得用强平"


def test_b_zone_margin_marked_own_not_proxy():
    """B区两融是本标的真实数据，必须与代理值分开标注。"""
    mod = _load("_t_rep_b", "06_report.py")
    items = [(1.0, "510300", {"mech_regime_label": "buffer",
                              "mech_state_status": "ok",
                              "mech_amplifier_score": 0.2,
                              "mech_buffer_score": 0.8})]
    s = mod._mech_proxy_suffix(items, lambda k: None,
                               own_st={"margin_deleverage_5d": -0.05})
    assert "本标的" in s, "自身两融必须标注归属，不能混作代理"


def test_contested_has_chinese_label():
    mod = _load("_t_rep_c", "06_report.py")
    assert mod._MECH_LABEL_CN.get("contested"), "新状态必须有中文名"


# ---------- 术语速查表 ----------

def test_glossary_covers_mech_and_margin():
    """速查表必须收录机制五态与两融术语。

    实测踩过：正文加了标注但速查表没同步，读者看到⚠却查不到含义。
    """
    mod = _load("_t_rep_g", "06_report.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    i = src.find("## 附录：术语速查")
    assert i > 0, "找不到术语速查表"
    seg = src[i:i + 4000]
    for term in ("牵制存疑", "资金面否决", "口径不全", "余额5日",
                 "偿还/买入", "余额/估算市值", "两融(本标的)"):
        assert term in seg, f"速查表漏收录: {term}"


def test_glossary_distinguishes_deleverage_from_liquidation():
    """速查表必须说明去杠杆不等于强平，避免读者误判被动平仓。"""
    mod = _load("_t_rep_g2", "06_report.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    i = src.find("## 附录：术语速查")
    seg = src[i:i + 4000]
    assert "去杠杆 ≠ 强平" in seg
    assert "维持担保比例" in seg, "须说明真强平判据已停止披露"


def test_glossary_two_thresholds_not_conflated():
    """文案的10%与否决的9%是两个阈值，速查表须点明别混。"""
    mod = _load("_t_rep_g3", "06_report.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    i = src.find("## 附录：术语速查")
    seg = src[i:i + 4000]
    assert "9%" in seg and "10%" in seg
    assert "两个阈值" in seg


# ---------- 一句话资金分歧（v0.4.20） ----------

def _r515880():
    """515880 实测场景：反弹中份额增，但今日大跌+主力流出+两融去杠杆。"""
    return {
        "share_signal": "顺势加仓", "share_chg_5d": 0.04,
        "direction_tag": "偏弱(弱)", "has_option": 0, "proxy_n": 0,
        "mainnet": -1.54, "chg": -5.64, "ret5": 3.21,
    }


def test_capital_divergence_flagged():
    """份额增但今日资金撤 → 一句话必须点出分歧，不能只说资金背书。"""
    mod = _load("_t_div1", "06_report.py")
    st = {"margin_deleverage_5d": -0.052}
    txt = mod.interpret_row(_r515880(), False, st)
    assert "资金面出现分歧" in txt
    assert "主力净流出" in txt
    assert "杠杆资金在撤" in txt
    assert "趋势有资金背书" not in txt, "不得再无条件称资金背书"


def test_no_divergence_when_capital_aligned():
    """份额增且今日主力流入、两融加杠杆 → 不应误报分歧。"""
    mod = _load("_t_div2", "06_report.py")
    r = dict(_r515880(), mainnet=1.2, chg=1.5)
    st = {"margin_deleverage_5d": 0.03}
    txt = mod.interpret_row(r, False, st)
    assert "资金面出现分歧" not in txt


def test_divergence_without_margin_uses_mainnet():
    """无两融数据时仅凭主力净比判断，不编造两融信号。"""
    mod = _load("_t_div3", "06_report.py")
    txt = mod.interpret_row(_r515880(), False, None)
    assert "资金面出现分歧" in txt
    assert "主力净流出" in txt
    assert "杠杆资金在撤" not in txt, "无两融数据不得编造"


def test_divergence_only_when_share_increasing():
    """份额在减时不适用此分歧提示（那是另一套语义）。"""
    mod = _load("_t_div4", "06_report.py")
    r = dict(_r515880(), share_signal="顺势减仓", share_chg_5d=-0.04)
    txt = mod.interpret_row(r, False, {"margin_deleverage_5d": -0.05})
    assert "资金面出现分歧" not in txt


def test_backward_compat_no_st():
    """不传 st 时旧调用仍正常，且份额增+主力流出也能提示。"""
    mod = _load("_t_div5", "06_report.py")
    txt = mod.interpret_row(_r515880(), False)
    assert "资金面出现分歧" in txt