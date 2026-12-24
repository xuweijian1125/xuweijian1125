"""common/article_gen.py 测试：盘友圈文章稿自动生成。

核心：≥300字、纯客观（无方向/买卖/预测词）、含风险声明与冷启动说明、
数字与 B2B 日报同源一致。
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd
import pytest

FORBIDDEN = [
    "偏强", "偏弱", "看多", "看空", "抄底", "逃顶", "荐股", "推荐",
    "崩溃价", "安全垫", "止损", "止盈", "加仓", "减仓",
    "加速下跌", "加速上涨", "下跌可能", "上涨可能",
    "压波动", "放大波动", "牵制", "共振", "交易信号", "买卖",
]


@pytest.fixture
def today():
    return pd.DataFrame([
        {"code": "510050", "name": "上证50ETF", "date": "20261120",
         "near_atm_iv": 0.1951, "far_atm_iv": 0.1529, "near_skew": -0.049,
         "near_pcr": 0.65, "near_gex": 2e11, "near_wall_state": "inside",
         "far_wall_state": "inside", "share_chg_5d": 0.0161,
         "cold_start": True, "sample_days": 11},
        {"code": "159915", "name": "创业板ETF", "date": "20261120",
         "near_atm_iv": 0.4278, "far_atm_iv": 0.4627, "near_skew": 0.099,
         "near_pcr": 0.40, "near_gex": -4.4e9, "near_wall_state": "below_put",
         "far_wall_state": "inside", "share_chg_5d": 0.114,
         "cold_start": True, "sample_days": 11},
        {"code": "159516", "name": "半导体设备ETF", "date": "20261120",
         "near_atm_iv": np.nan, "share_chg_5d": 0.0466,
         "cold_start": True, "sample_days": 11},
    ])


@pytest.fixture
def structure():
    return {
        "510050": {"near_atm_iv_chg_1d": 0.0587, "margin_data_status": "ok",
                   "margin_deleverage_5d": -0.015, "margin_repay_buy_ratio": 1.19},
        "159915": {"near_atm_iv_chg_1d": 0.016, "margin_data_status": "no_file"},
        "159516": {"margin_data_status": "no_file"},
    }


def _build(today, structure):
    from common.article_gen import build_article
    return build_article(today, structure, "20261120")


def test_length_at_least_300(today, structure):
    text = _build(today, structure)
    body = re.sub(r"[#>*\-\s|]", "", text)
    assert len(body) >= 300


def _strip_disclaimers(text: str) -> str:
    """剔除含否定语义的合规声明行（不构成/不含），其余正文仍全量扫描。"""
    keep = []
    for ln in text.splitlines():
        if ("不构成" in ln) or ("不含" in ln):
            continue
        keep.append(ln)
    return "\n".join(keep)


def test_no_forbidden_words(today, structure):
    text = _build(today, structure)
    hits = [w for w in FORBIDDEN if w in _strip_disclaimers(text)]
    assert not hits, f"文章正文含禁用词: {hits}"
    # 否定句里允许出现"交易信号/买卖"（不构成…/不含…）
    assert "不构成" in text


def test_risk_disclaimer(today, structure):
    text = _build(today, structure)
    assert "投资有风险" in text
    assert "不构成" in text


def test_cold_start_disclosed(today, structure):
    text = _build(today, structure)
    assert "冷启动" in text
    assert "11" in text


def test_numbers_match_source(today, structure):
    text = _build(today, structure)
    # IV 19.5% / 42.8%；两融 -1.5%；份额 +11.4%
    assert "19.5%" in text
    assert "42.8%" in text
    assert "-1.5%" in text
    assert "+11.4%" in text
    # IV 日变化 +5.87%
    assert "+5.87%" in text


def test_wall_position_objective(today, structure):
    text = _build(today, structure)
    assert "区间内" in text
    assert "跌破下沿" in text


def test_empty_data_still_valid():
    from common.article_gen import build_article
    empty = pd.DataFrame(columns=["code", "name", "near_atm_iv", "cold_start", "sample_days"])
    text = build_article(empty, {}, "20261120")
    body = re.sub(r"[#>*\-\s|]", "", text)
    assert len(body) >= 300
    assert "投资有风险" in text
    hits = [w for w in FORBIDDEN if w in _strip_disclaimers(text)]
    assert not hits


def test_authenticity_line_present(today, structure, monkeypatch):
    """v0.1.3: 利率真实性百分比须出现在文章稿（数据质量指标）。"""
    from common import risk_free as rf
    monkeypatch.setattr(rf, "authenticity_summary", lambda dates=None: {
        "n_days": 11, "n_real": 11, "n_estimated": 0, "authenticity_pct": 100.0})
    text = _build(today, structure)
    assert "利率真实性 100.0%" in text
    assert "11/11" in text


def test_margin_aggregate_when_data_present(today, structure):
    """v0.1.3: 两融合计行——余额亿元合计+5日中位数，纯客观。"""
    t = today.copy()
    t["margin_balance"] = [1.27e9, 2.5e9, np.nan]
    t["margin_deleverage_5d"] = [-0.015, -0.025, np.nan]
    text = _build(t, structure)
    assert "观察池合计" in text
    assert "38 亿元" in text  # (12.7+25)/1e8 ≈ 37.7 → 38
    assert "-2.0%" in text   # median(-1.5%,-2.5%) = -2.0%
    hits = [w for w in FORBIDDEN if w in _strip_disclaimers(text)]
    assert not hits


def test_margin_aggregate_absent_when_no_data(today, structure):
    """无两融数据时不得出现合计行（不伪造）。"""
    text = _build(today, structure)
    assert "观察池合计" not in text


# ---------- v0.2.0 改版六要素 ----------

def test_title_is_series_with_dynamic_fact(today, structure):
    """标题=固定栏目+当日最异常信号（v0.4.0 起按信号强度选材）。

    旧断言要求"最大份额异动必进标题"——那正是本次要打破的固定优先级。
    现改为语义断言：标题必须含当日某个真实异动事实，且不含禁用词。
    """
    text = _build(today, structure)
    first = text.splitlines()[0]
    assert first.startswith("# 期权结构日报｜")
    assert "11月20日" in first
    # 副标题必须承载一个具体事实（数值或事件名），不能是空泛描述
    body = first.split("：", 1)[-1]
    assert any(k in body for k in ("%", "GEX", "墙", "IV", "两融", "无达标异动")), \
        f"标题未承载具体事实: {body}"
    # 长度可控，避免手机端截断关键信息
    assert len(body) <= 30, f"标题副标题过长({len(body)}字): {body}"
    hits = [w for w in FORBIDDEN if w in first]
    assert not hits


def test_summary_before_method(today, structure):
    text = _build(today, structure)
    assert "## 30秒摘要" in text
    assert text.find("30秒摘要") < text.find("数据范围与方法")
    assert "GEX" in text


def test_movers_table_present(today, structure):
    text = _build(today, structure)
    assert "## 今日异动榜" in text
    assert "| 标的 | 指标 | 数值 | 状态 |" in text
    assert "份额异动" in text
    assert "仅客观记录，不构成建议" in text


def test_plain_glossary(today, structure):
    text = _build(today, structure)
    assert "术语白话" in text
    assert "只表对冲方向，不表涨跌" in text
    assert "只表位置，不表突破意义" in text


def test_follow_reason_no_pay_hook(today, structure):
    text = _build(today, structure)
    assert "关注理由" in text
    assert "从零建立历史库" in text
    assert "只记录结构，不做方向判断" in text
    for w in ("付费", "订阅", "会员", "解锁", "扫码"):
        assert w not in text


def test_movers_card_standalone(today, structure):
    from common.article_gen import build_movers_card
    card = build_movers_card(today, structure, "20261120")
    assert card.startswith("# 今日异动榜｜2026-11-20")
    assert "仅客观记录，不构成建议" in card
    hits = [w for w in FORBIDDEN if w in _strip_disclaimers(card)]
    assert not hits


def test_full_text_no_forbidden_after_revamp(today, structure):
    text = _build(today, structure)
    hits = [w for w in FORBIDDEN if w in _strip_disclaimers(text)]
    assert not hits, f"改版后正文含禁用词: {hits}"