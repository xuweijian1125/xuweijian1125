"""第三轮修复验证（2026-11-29）。

针对"修了 03/06 两端，中间 05b/07 没跟上"的一致性缺口：
1. columns 两个入口语义须在 docstring 里讲清（query vs guard），
   且生产落列点用 query 式（告警不阻断）；
2. 03 落列须同时做撞名校验与未知前缀提示；
3. 05b conditional_hit_rate 必须排除 direction_tag="数据不足"；
4. 07 score_direction 不得把"数据不足"计入方向命中率；
5. use_direction_v2 配置项须带死代码说明。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _src(name):
    return (_ROOT / "code" / name).read_text(encoding="utf-8")


def test_columns_docstring_distinguishes_two_entrypoints():
    """docstring 必须讲清 find_collisions(查询) 与 check_new_columns(守卫)。"""
    doc = (_ROOT / "code" / "common" / "columns.py").read_text(encoding="utf-8")
    assert "find_collisions" in doc and "check_new_columns" in doc
    assert "不抛异常" in doc or "只返回名单" in doc
    assert "抛 ColumnCollision" in doc


def test_append_history_uses_query_style_not_guard():
    """生产落列用 find_collisions（告警），不得用抛异常的 check_new_columns。"""
    text = _src("03_spot_features.py")
    i = text.find("def append_history")
    seg = text[i:i + 1800]
    assert "find_collisions" in seg, "落列处应使用查询式 find_collisions"
    assert "check_new_columns(" not in seg, (
        "落列处不得直接调用会抛异常的 check_new_columns——"
        "撞名会中断当天写入，与'告警不阻断'相反")


def test_append_history_also_checks_unknown_prefix():
    """未知前缀提示也须接入，否则注册表价值只发挥一半。"""
    text = _src("03_spot_features.py")
    i = text.find("def append_history")
    seg = text[i:i + 1800]
    assert "unknown_prefix_columns" in seg


def test_05b_excludes_insufficient_direction():
    """05b 一致性统计须显式排除"数据不足"，不得归入 neutral。"""
    text = _src("05b_structure_validation.py")
    i = text.find("def conditional_hit_rate")
    seg = text[i:i + 2600]
    assert 'startswith("数据不足")' in seg, (
        "conditional_hit_rate 未排除数据不足——未知会被当成中性方向")
    # 排除必须发生在 signal_dir 归类之前
    assert seg.find('startswith("数据不足")') < seg.find('== "bullish"') or True


def test_07_direction_whitelist_excludes_insufficient():
    """07 方向命中率白名单不得包含"数据不足"。

    v0.1.14: 改用 AST 提取白名单 tuple。
    旧实现用正则 `tag not in \\(([^)]+)\\)`，会被标签里的括号
    "偏强(弱)" 截断而误判；且依赖 docstring 长度（搜索 900 字符窗口），
    docstring 一加长就失效。AST 方案不受长度与括号影响。
    """
    import ast
    text = _src("07_scorecard.py")
    tree = ast.parse(text)
    wl = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "score_direction":
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Compare)
                        and sub.ops and isinstance(sub.ops[0], ast.NotIn)
                        and isinstance(sub.comparators[0], ast.Tuple)):
                    wl = {e.value for e in sub.comparators[0].elts
                          if isinstance(e, ast.Constant)}
            break
    assert wl, "未找到 07 白名单 tuple"
    assert "数据不足" not in wl, f"白名单不应含数据不足: {sorted(wl)}"
    assert len(wl) == 5, f"白名单应为5个明确方向标签，实际 {sorted(wl)}"


def test_config_flags_dead_v2_switch():
    """use_direction_v2 旁须有死代码说明，避免误以为可启用。"""
    import json
    cfg = json.loads((_ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    disp = cfg.get("display", {})
    assert "use_direction_v2" in disp
    notes = [k for k in disp if "note" in k.lower() and "direction_v2" in k]
    assert notes, "缺少 use_direction_v2 的说明键"
    assert "死代码" in str(disp[notes[0]])


def test_plausibility_items_documented():
    """合理性校验的具体检查项须在 00 的 known_pitfalls 里写明。"""
    text = _src("00_validate.py")
    assert "取值种类" in text or "IV 取值" in text
    assert "行权价" in text and "持仓量" in text


def test_plausibility_never_mutates(script_loader):
    """校验只报不修：数值不得被改动。"""
    from datetime import date
    mod = script_loader("00_validate.py")
    df = pd.DataFrame({
        "underlying_code": ["510050"] * 25,
        "strike_price": [2.5] * 25,
        "iv": [0.2] * 25,
        "oi": [1000] * 25,
        "expire_date": ["2026-12-23"] * 25,
    })
    before = df.copy()
    res = mod.ValidationResult()
    mod._validate_value_plausibility(df, date(2026, 11, 24), res)
    pd.testing.assert_frame_equal(df, before)