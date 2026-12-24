"""07 白名单与 03 产出标签集合一致性测试（2026-11-29）。

风险背景：07.score_direction 用白名单过滤 direction_tag。
若 03 新增了一种明确方向标签而 07 白名单未同步，该标签的样本会被
**静默丢弃**（与 05b "数据不足被当 neutral" 同类，只是表现为丢弃而非误判）。
本测试用 AST 提取两边的标签集合做严格对照，防止未来漂移。

约定：03 产出的标签集合 = 07 白名单 ∪ {"数据不足"}，两边必须精确相等。
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_EXCLUDED = {"数据不足"}   # 刻意排除的标签


def _whitelist() -> set[str]:
    """AST 提取 07.score_direction 的 `tag not in (...)` 白名单。"""
    src = (_ROOT / "code" / "07_scorecard.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "score_direction":
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Compare)
                        and sub.ops and isinstance(sub.ops[0], ast.NotIn)
                        and isinstance(sub.comparators[0], ast.Tuple)):
                    return {e.value for e in sub.comparators[0].elts
                            if isinstance(e, ast.Constant)}
    raise AssertionError("未找到 07.score_direction 的白名单 tuple")


def _produced() -> set[str]:
    """AST 提取 03.direction_score 产出的全部 direction_tag 值。"""
    src = (_ROOT / "code" / "03_spot_features.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "direction_score":
            for sub in ast.walk(node):
                # tag = "偏强"
                if isinstance(sub, ast.Assign):
                    for t in sub.targets:
                        if isinstance(t, ast.Name) and t.id == "tag":
                            if isinstance(sub.value, ast.Constant):
                                out.add(sub.value.value)
                # return "数据不足", None
                if isinstance(sub, ast.Return) and isinstance(sub.value, ast.Tuple):
                    first = sub.value.elts[0] if sub.value.elts else None
                    if isinstance(first, ast.Constant):
                        out.add(first.value)
            break
    return out


def test_whitelist_is_exactly_five():
    wl = _whitelist()
    assert len(wl) == 5, f"白名单应为5个标签，实际 {len(wl)}: {sorted(wl)}"
    assert wl == {"偏强", "偏强(弱)", "偏弱", "偏弱(弱)", "中性"}


def test_produced_equals_whitelist_plus_excluded():
    """03 产出集合必须严格等于 07 白名单 + {数据不足}。"""
    wl, pr = _whitelist(), _produced()
    assert pr == wl | _EXCLUDED, (
        f"标签集合漂移——\n"
        f"  07 白名单: {sorted(wl)}\n"
        f"  03 产出  : {sorted(pr)}\n"
        f"  07 有但03不产(空转): {sorted(wl - pr)}\n"
        f"  03产但07漏收(静默丢弃): {sorted(pr - wl - _EXCLUDED)}")


def test_no_direction_label_silently_dropped():
    """除"数据不足"外，不得有任何 03 产出的标签被 07 漏收。"""
    dropped = _produced() - _whitelist() - _EXCLUDED
    assert not dropped, f"以下明确方向标签会被静默丢弃: {sorted(dropped)}"


def test_whitelist_has_no_dead_entries():
    """白名单不得含 03 不产的标签（会空转，永远匹配不到样本）。"""
    dead = _whitelist() - _produced()
    assert not dead, f"白名单含 03 不产的标签: {sorted(dead)}"


def test_docstring_documents_five_labels():
    """docstring 须写明五个标签的具体值，避免"五"这个数字无出处。"""
    src = (_ROOT / "code" / "07_scorecard.py").read_text(encoding="utf-8")
    i = src.find("def score_direction")
    seg = src[i:i + 1600]
    for tag in ("偏强", "偏强(弱)", "偏弱", "偏弱(弱)", "中性"):
        assert tag in seg, f"docstring 未列举标签 {tag}"
    assert "数据不足" in seg


# ---------- FEATURE_PREFIXES 截断不误伤 ----------

def test_prefixes_complete_not_truncated():
    """报告显示会截断(300字符)，但清单本身必须完整含全部元数据前缀。"""
    from common.columns import FEATURE_PREFIXES
    for k in ("direction", "has", "all", "n", "run", "script", "rf"):
        assert k in FEATURE_PREFIXES, f"清单缺前缀 {k}（报告截断易误判为缺失）"


def test_prefixes_no_false_alarm_still_zero():
    """截断是显示层行为，检测层必须对现有列零误报。"""
    import pandas as pd
    from common.columns import unknown_prefix_columns
    p = _ROOT / "data" / "features" / "features_history.parquet"
    if not p.exists():
        pytest.skip("无 features_history")
    cols = list(pd.read_parquet(p).columns)
    assert unknown_prefix_columns(cols) == []