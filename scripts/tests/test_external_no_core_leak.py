"""对外产出核心技术不外泄测试（2026-11-25 用户定案）。

对外产出（B2B 日报 / 盘友圈文章稿 / 异动榜卡片）只允许结果标注：
标签/取值/来源/验证通过与否/真实性%/客观数据值。
核心方法细节（验证判据、口径机制解释、配置路径、特征工程命名、
阈值/评分/权重/命中率结论）一律不得出现。内部完整版（06）不受此限。
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd
import pytest

# 核心方法关键词：出现即视为对外泄密
LEAK_WORDS = [
    "量级与利差", "利差合理性",          # 交叉验证判据
    "向前不向后",                        # 口径机制命名
    "pricing.risk_free_rate", "settings.json",  # 配置路径
    "机械对冲标记",                      # 特征工程命名
    "deleverage_veto", "-9%", "否决阈值",  # 阈值参数
    "命中率", "评分权重", "代理权重",     # 验证结论/内部参数
    "人工确认",                          # 内部治理机制
]


@pytest.fixture
def today():
    return pd.DataFrame([
        {"code": "510050", "name": "上证50ETF", "date": "20261120",
         "near_atm_iv": 0.1951, "far_atm_iv": 0.1529, "near_skew": -0.049,
         "near_pcr": 0.65, "near_gex": 2e11, "near_wall_state": "inside",
         "far_wall_state": "inside", "share_chg_5d": 0.0161,
         "cold_start": True, "sample_days": 11},
    ])


@pytest.fixture
def structure():
    return {"510050": {"near_atm_iv_chg_1d": 0.0587,
                       "margin_data_status": "ok",
                       "margin_deleverage_5d": -0.015,
                       "margin_repay_buy_ratio": 1.19,
                       "liquid_ratio": 0.98, "mechanical_flag": True}}


def test_article_no_core_leak(today, structure):
    from common.article_gen import build_article
    text = build_article(today, structure, "20261120")
    hits = [w for w in LEAK_WORDS if w in text]
    assert not hits, f"文章稿对外泄密: {hits}"


def test_b2b_no_core_leak(today, structure):
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "b2b_leak_test", root / "code" / "06b_b2b_report.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    text = mod.build_b2b_report(today, "20261120", 1, 1, 11, structure)
    hits = [w for w in LEAK_WORDS if w in text]
    assert not hits, f"B2B对外泄密: {hits}"


def test_external_rate_note_hides_method():
    from common import risk_free as rf
    state = {"status": "verified", "rate_used_pct": 1.1753,
             "chinabond": {"source": "中债", "date": "2026-11-20",
                           "tenor": 1, "yield_pct": 1.1753},
             "shibor": {"source": "货币网", "date": "2026-11-20",
                        "tenor_key": "1Y", "yield_pct": 1.438},
             "validation": {"passed": True, "spread_pp": 0.26,
                            "checks": [{"name": "量级", "pass": True,
                                        "detail": "内部明细"}]},
             "note": "真实利率已通过同源交叉验证"}
    ext = "\n".join(rf.format_rate_note(state, external=True))
    internal = "\n".join(rf.format_rate_note(state, external=False))
    # 核心技术细节：对外必须隐去，内部版保留
    for w in ("量级与利差", "内部明细", "向前不向后"):
        assert w not in ext, f"对外版泄露核心方法: {w}"
        assert w in internal, f"内部版应保留: {w}"
    # v0.2.4：内部版改为澄清"不写回配置文件 vs 计算层已入模"，
    # 旧的"由人工确认"表述已删除（与"已入模"自相矛盾），故不再要求出现。
    assert "是否把真实利率正式入模" not in internal, "旧的自相矛盾表述应已删除"
    assert "不写回配置文件" in internal, "内部版应澄清配置文件与计算层的区别"
    assert "已通过" in ext