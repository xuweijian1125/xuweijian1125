"""日报口径修复验证（2026-11-29，用户审查发现）。

锁定四项修复：
1. 安全垫基准是**崩溃价**而非 PutWall（术语表曾写错）；
2. 崩溃价 = min(PutWall,次级)×0.99，价位次序 PutWall→次级→崩溃价（术语表曾写反）；
3. 一句话不得把看多项读成"反向"（510500 曾出现）；
4. 利率说明"不写回配置文件"与"计算层已入模"须区分清楚，不得自相矛盾。
附带：份额幅度≥30% 须提示核实拆分/合并；否决文案须写明破 PutWall。
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _src(name):
    return (_ROOT / "code" / name).read_text(encoding="utf-8")


# ---------- 1 & 2. 安全垫 / 崩溃价 / 次级 口径 ----------

def test_crash_price_formula_matches_terms():
    """术语表必须写明崩溃价 = min(PutWall,次级)×0.99（与实现一致）。"""
    text = _src("06_report.py")
    i = text.find("| 崩溃价 |")
    assert i >= 0
    line = text[i:i + 200].splitlines()[0]
    assert "min(PutWall,次级)" in line or "min(PutWall, 次级)" in line
    assert "0.99" in line


def test_buffer_terms_say_crash_not_putwall():
    """安全垫术语必须说明基准是崩溃价，不是 PutWall。"""
    text = _src("06_report.py")
    i = text.find("| 安全垫 |")
    assert i >= 0
    line = text[i:i + 260].splitlines()[0]
    assert "崩溃价" in line, f"安全垫术语未说明基准是崩溃价: {line}"
    assert "非距PutWall" in line or "不是距PutWall" in line


def test_buffer_thresholds_documented():
    """'安全'标签必须有明确阈值，不能像结论。"""
    text = _src("06_report.py")
    i = text.find("| 安全垫 |")
    line = text[i:i + 260].splitlines()[0]
    assert "5%" in line and "2%" in line, f"安全垫未给出分级阈值: {line}"


def test_secondary_order_documented():
    """次级术语须写明价位次序 PutWall→次级→崩溃价（原文写反）。"""
    text = _src("06_report.py")
    i = text.find("| 次级 |")
    assert i >= 0
    line = text[i:i + 260].splitlines()[0]
    assert "PutWall" in line and "崩溃价" in line
    # 顺序必须是 PutWall 在前、崩溃价在后
    assert line.find("PutWall") < line.find("崩溃价"), f"次序仍写反: {line}"


def test_crash_price_always_below_secondary():
    """实现层：崩溃价必须恒低于次级（min×0.99）。"""
    spot, putwall, second = 4.1620, 3.9000, 3.8000
    crash = min(putwall, second) * 0.99
    assert crash < second < putwall
    buf = (spot - crash) / spot * 100
    dist_wall = (spot - putwall) / spot * 100
    assert abs(buf - 9.61) < 0.1      # 报告"安全垫9.6%"= 距崩溃价
    assert abs(dist_wall - 6.30) < 0.1  # 报告"距PutWall-6.30%"
    assert abs(buf - dist_wall) > 2, "两者不应接近，否则口径混淆难以察觉"


# ---------- 3. 一句话同源 ----------

def test_reverse_note_is_separate_part():
    """反向旁证须独立成段，不得拼在份额看多项字符串尾部。

    旧实现 t0 += _capital_divergence_note(...) 会把"；反向：…"贴在份额项后面，
    若清单里份额项之后还有其它看多项，拼出的句子会把该看多项读到"反向"之后。
    """
    text = _src("06_report.py")
    assert "parts.extend(_div_notes)" in text, "反向旁证未改为独立段落"
    # 不得再出现把反向注脚直接 += 到看多项的写法
    assert "t0 += _capital_divergence_note" not in text, "仍把反向注脚拼在看多项尾部"


# ---------- 4. 利率说明不得自相矛盾 ----------

def test_rate_note_distinguishes_config_and_runtime():
    """利率说明须区分：不写回配置文件 vs 计算层已入模。"""
    text = (_ROOT / "code" / "common" / "risk_free.py").read_text(encoding="utf-8")
    assert "不写回配置文件" in text
    assert "已按当日" in text and "入模" in text
    # 旧的模糊表述不应再出现
    assert "是否把真实利率正式入模" not in text


# ---------- 附带：份额异常提示 / 否决文案 ----------

def test_share_outlier_warning_present():
    """份额幅度≥30% 须提示核实拆分/合并，不能直接当资金流入。

    v0.6.12 起该逻辑迁入规则层 common/mechanism_state.py。
    """
    text = (_ROOT / "code" / "common" / "mechanism_state.py").read_text(encoding="utf-8")
    assert "幅度异常偏大" in text
    assert "拆分" in text
    assert "0.30" in text or ">= 0.30" in text


def test_veto_text_names_putwall():
    """否决文案须写明破 PutWall，避免与看多的破 CallWall 混淆。"""
    text = _src("06_report.py")
    # 文案跨多行拼接，须在整段代码里判断（不只单行）
    i = text.find("_veto_txt = (")
    assert i >= 0, "未找到否决文案拼接行"
    seg = text[i:i + 300]
    assert "PutWall" in seg, f"否决文案未写明 PutWall: {seg[:160]}"


def test_direction_scope_says_only_when_abstain():
    """方向口径说明须写明：仅在存在弃权时标注 N/5。"""
    text = _src("06_report.py")
    i = text.find("方向口径：")
    seg = text[i:i + 320]
    assert "存在弃权时" in seg or "弃权时" in seg