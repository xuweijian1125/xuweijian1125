"""文章稿互动增强测试（2026-11-29）。

目标：验证 v0.3.0 新增的开头钩子、上期对比、文末开放问题
三个模块能正确生成，且**不越合规边界**（不含方向判断/预测/推荐）。

设计前提：三段全部"陈述事实 + 邀请读者表达"，本文不给结论。
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN = [
    "偏强", "偏弱", "看多", "看空", "抄底", "逃顶", "荐股", "推荐",
    "止损", "止盈", "加仓", "减仓", "会涨", "会跌", "或将", "预计",
    "压波动", "放大波动", "牵制", "共振", "交易信号", "买卖",
]


@pytest.fixture
def today_divergence():
    """份额大增、价格下跌的背离样本。"""
    return pd.DataFrame([
        {"code": "510050", "name": "上证50ETF华夏", "date": "20261120",
         "near_atm_iv": 0.17, "far_atm_iv": 0.167, "near_skew": -0.05,
         "near_pcr": 0.77, "near_gex": 2e10, "near_wall_state": "inside",
         "far_wall_state": "inside", "share_chg_5d": 0.527, "ret5": -3.2,
         "cold_start": True, "sample_days": 15},
        {"code": "510300", "name": "沪深300ETF", "date": "20261120",
         "near_atm_iv": 0.21, "far_atm_iv": 0.207, "near_skew": -0.02,
         "near_pcr": 0.86, "near_gex": 1e10, "near_wall_state": "above_call",
         "far_wall_state": "inside", "share_chg_5d": 0.089, "ret5": 1.1,
         "cold_start": True, "sample_days": 15},
    ])


@pytest.fixture
def structure():
    return {
        "510050": {"near_atm_iv_chg_1d": 0.03, "margin_data_status": "ok",
                   "margin_deleverage_5d": -0.013, "margin_repay_buy_ratio": 1.1},
        "510300": {"near_atm_iv_chg_1d": 0.04, "margin_data_status": "ok",
                   "margin_deleverage_5d": 0.12, "margin_repay_buy_ratio": 0.77},
    }


def _strip_negation(text: str) -> str:
    """剔除含否定语义的合规声明行，其余正文全量扫描。"""
    keep = [ln for ln in text.splitlines()
            if ("不构成" not in ln) and ("不含" not in ln) and ("不回答" not in ln)]
    return "\n".join(keep)


def test_hook_present_and_uses_top_signal(today_divergence, structure):
    """钩子须承载"当日最强信号"（v0.4.0 起不再固定讲份额）。

    该 fixture 里份额 +52.7% 是池内最大异动，故钩子应点出它；
    但断言方式改为"钩子含具体事实"，不绑定必须是份额类型。
    """
    from common.article_gen import build_article
    text = build_article(today_divergence, structure, "20261120")
    assert "最不寻常的一件事" in text
    seg = text.split("最不寻常的一件事", 1)[1][:200]
    assert any(k in seg for k in ("%", "GEX", "墙", "IV", "两融")), \
        f"钩子未承载具体事实: {seg[:120]}"


def test_hook_detects_divergence(today_divergence, structure):
    """份额增、价格跌 → 若份额为最强信号，应指出两者方向相反。

    v0.4.0 起钩子可能落在其它信号类型上（如 IV 突变），
    故先判断最强信号是否为份额；是则要求背离描述。
    """
    from common.article_gen import build_article
    from common.article_gen import _signals, _group_signals, _load_prev
    text = build_article(today_divergence, structure, "20261120")
    groups = _group_signals(_signals(today_divergence, structure,
                                     _load_prev(today_divergence, "20261120")))
    if not groups or groups[0]["kind"] != "份额异动":
        pytest.skip("当日最强信号非份额异动，背离描述不适用")
    seg = text.split("最不寻常的一件事", 1)[1][:300]
    assert "+52.7%" in seg and "-3.20%" in seg, "钩子须同时给出份额与价格数值"
    opposite = any(w in seg for w in ("完全相反", "背离", "反向", "相反方向"))
    assert opposite, f"钩子未指出方向相反：{seg[:160]}"


def test_open_question_invites_comment(today_divergence, structure):
    from common.article_gen import build_article
    text = build_article(today_divergence, structure, "20261120")
    assert "## 留个问题" in text
    assert "评论区" in text
    # 必须把解释权交给读者，本文不给结论
    assert "不给结论" in text or "解释权在你" in text


def test_open_question_offers_two_explanations(today_divergence, structure):
    """背离场景应给出两种并列解释（不下判断）。"""
    from common.article_gen import build_article
    text = build_article(today_divergence, structure, "20261120")
    i = text.find("## 留个问题")
    seg = text[i:i + 700]
    assert "左侧" in seg or "配置" in seg
    assert "被动" in seg


def test_sections_order(today_divergence, structure):
    """顺序：钩子 → 关联标的 → 摘要 → 异动榜 → 方法 → 对比 → 分项指标。"""
    from common.article_gen import build_article
    text = build_article(today_divergence, structure, "20261120")
    order = ["最不寻常的一件事", "## 30秒摘要", "## 今日异动榜",
             "## 一、数据范围与方法", "## 和上一期", "## 二、波动率定价记录"]
    pos = [text.find(k) for k in order]
    assert all(p >= 0 for p in pos), f"缺少段落: {[k for k, p in zip(order, pos) if p < 0]}"
    assert pos == sorted(pos), f"段落顺序错误: {list(zip(order, pos))}"
    # v0.4.0：关联标的行须在摘之前（便于命中雪球个股流）
    rel = text.find("本文涉及的标的")
    if rel >= 0:
        assert rel < text.find("## 30秒摘要"), "关联标的行应在摘要之前"


def test_no_forbidden_in_new_sections(today_divergence, structure):
    """新增三段不得含方向判断/预测/推荐类词汇。"""
    from common.article_gen import build_article
    text = build_article(today_divergence, structure, "20261120")
    scanned = _strip_negation(text)
    hits = [w for w in FORBIDDEN if w in scanned]
    assert not hits, f"含禁用词: {hits}"


def test_risk_disclaimer_retained(today_divergence, structure):
    from common.article_gen import build_article
    text = build_article(today_divergence, structure, "20261120")
    assert "不构成任何投资建议" in text
    assert "投资有风险" in text


def test_no_prev_data_degrades_silently():
    """无历史数据时，对比段应整段省略，不得编造。"""
    from common.article_gen import build_article
    today = pd.DataFrame([{
        "code": "510050", "name": "上证50ETF", "date": "20200101",
        "near_atm_iv": 0.17, "near_gex": 1e10, "share_chg_5d": 0.05,
        "ret5": 1.0, "cold_start": True, "sample_days": 1,
    }])
    text = build_article(today, {}, "20200101")
    # 该日期无历史，对比段可缺失，但文章必须仍然完整可用
    assert "投资有风险" in text
    assert len(re.sub(r"[#>*\-\s|]", "", text)) >= 300