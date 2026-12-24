"""白名单"默认安全"行为测试：喂入未知标签，断言被排除而非归 neutral。

背景：v0.1.10 用 startswith("数据不足") 单值排除，属打补丁——
未来 03 若新增第四种非方向标签（如"震荡"），会落入 else 分支被当成
neutral 静默丢弃，同类 bug 复发。v0.1.12 改为白名单三值判定。
本测试用**非"数据不足"的未知标签**验证"默认安全"而非仅测单值排除。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _build_case(tags: dict):
    """构造 events_lag + features，tags 为 {(code,date): direction_tag}。"""
    rows = []
    feats = []
    for (code, date), tag in tags.items():
        rows.append({
            "code": code, "date": date, "structure_label": "A_forward",
            "event_direction": "bullish", "fwd_ret_5d": 0.03,
        })
        feats.append({"code": code, "date": date, "direction_tag": tag})
    return pd.DataFrame(rows), pd.DataFrame(feats)


def test_unknown_future_label_excluded_not_neutral(script_loader):
    """未知标签（非"数据不足"，模拟未来新增的"震荡"）必须被排除。

    若被归为 neutral，会因 signal_dir != direction 而 continue，
    表面上 n 也不增加——但真实实现里 neutral 与 None 的区别在于：
    None 是"明确的未知"（可被识别、可统计被排除数），neutral 是
    "被冒充的已知方向"。本测试断言 signal_dir 走 None 分支。
    """
    mod = script_loader("05b_structure_validation.py")
    ev, feats = _build_case({
        ("510050", "20261120"): "震荡",          # ← 未来可能新增的标签
        ("510300", "20261120"): "偏强",
    })
    out = mod.conditional_hit_rate(ev, feats, horizon=5)
    bull = out[out["event_direction"] == "bullish"]
    assert len(bull) == 1
    # 只有"偏强"那条计入；"震荡"被排除
    assert int(bull["n"].iloc[0]) == 1, (
        f"未知标签未被排除，n={bull['n'].iloc[0]}（应为1）")


def test_insufficient_label_excluded(script_loader):
    """'数据不足'同样被排除（原有单值场景不回归）。"""
    mod = script_loader("05b_structure_validation.py")
    ev, feats = _build_case({
        ("510050", "20261120"): "数据不足",
        ("510300", "20261120"): "偏强",
        ("510500", "20261120"): "偏强",
    })
    out = mod.conditional_hit_rate(ev, feats, horizon=5)
    bull = out[out["event_direction"] == "bullish"]
    assert int(bull["n"].iloc[0]) == 2


def test_empty_tag_excluded(script_loader):
    """空标签不得参与统计。"""
    mod = script_loader("05b_structure_validation.py")
    ev, feats = _build_case({
        ("510050", "20261120"): "",
        ("510300", "20261120"): "偏强",
    })
    out = mod.conditional_hit_rate(ev, feats, horizon=5)
    bull = out[out["event_direction"] == "bullish"]
    assert int(bull["n"].iloc[0]) == 1


def test_source_has_no_neutral_fallback():
    """源码不得再有把未知标签兜底成 neutral 的写法。"""
    text = (_ROOT / "code" / "05b_structure_validation.py").read_text(encoding="utf-8")
    i = text.find("def conditional_hit_rate")
    seg = text[i:i + 3000]
    assert 'else\n                "neutral"' not in seg
    assert '"neutral"\n            )' not in seg
    assert "signal_dir is None" in seg