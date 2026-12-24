"""规则层信号合成测试（2026-11-29 迁入 common/mechanism_state.py）。

迁移背景：用户要求「数据就是数据，判断彻底剥离」——06 改为纯数据快照后，
其判断函数按用户指示归入**既有规则层**，不新造模块。

锁定：
1. 规则层函数存在且可独立导入（不依赖 06）；
2. 逻辑与旧 06 内实现完全一致（数值级比对）；
3. 06r/06b 不再依赖 06 的判断函数。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _load_06():
    p = _ROOT / "code" / "06_report.py"
    spec = importlib.util.spec_from_file_location("_t_06_for_rules", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t_06_for_rules"] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------- 1. 规则层独立性 ----------

def test_rule_layer_importable_without_06():
    """规则层必须能独立导入，不依赖 06。"""
    from common.mechanism_state import (
        collect_signals_for, proxy_mech_for, get_proxy_weights,
        get_direction_tag, minor_proxy_notes)
    assert callable(collect_signals_for)
    assert callable(proxy_mech_for)
    assert callable(minor_proxy_notes)
    assert len(get_proxy_weights()) == 15


def test_proxy_weights_match_original():
    """代理权重必须与 06 内原实现完全一致。"""
    m06 = _load_06()
    from common.mechanism_state import get_proxy_weights
    assert m06._get_proxy_weights() == get_proxy_weights()


def test_direction_tag_same_as_original():
    """方向标签取法与 06 原实现一致。"""
    import numpy as np
    m06 = _load_06()
    from common.mechanism_state import get_direction_tag
    for row in [
        {"direction_tag": "偏强", "direction_score": 5},
        {"direction_tag": "偏弱", "direction_score": -3},
        {"direction_tag": "", "direction_score": None},
        {"direction_tag_v2": "偏强", "direction_tag": "中性"},
    ]:
        assert m06._get_direction_tag(row) == get_direction_tag(row)


# ---------- 2. 逻辑一致性 ----------

@pytest.mark.parametrize("payload,st,expect_bull,expect_risk", [
    # 方向偏强 → 1 看多
    ({"code": "510050", "direction_tag": "偏强", "direction_score": 5,
      "has_option": 1, "ret5": 2.0, "ret20": 3.0},
     {}, 1, 0),
    # 方向偏弱 → 1 风险
    ({"code": "512800", "direction_tag": "偏弱", "direction_score": -3,
      "has_option": 0, "ret5": -1.4, "ret20": 2.2},
     {}, 0, 1),
    # 指数基准不计信号
    ({"code": "999999", "direction_tag": "偏强", "direction_score": 5,
      "has_option": 0},
     {}, 0, 0),
    # 破 PutWall → 风险
    ({"code": "510300", "direction_tag": "中性", "direction_score": 0,
      "has_option": 1, "near_wall_state": "破PutWall", "near_dist_put": 1.5},
     {"mech_regime_label": "buffer"}, 0, 1),
    # 破 CallWall → 看多
    ({"code": "510500", "direction_tag": "中性", "direction_score": 0,
      "has_option": 1, "near_wall_state": "破CallWall", "near_dist_call": 2.4},
     {"mech_regime_label": "buffer"}, 1, 0),
    # 机制放大 → 风险
    ({"code": "510500", "direction_tag": "中性", "direction_score": 0,
      "has_option": 1, "near_wall_state": "钉区间"},
     {"mech_regime_label": "amplify", "mech_amplifier_score": 0.8}, 0, 1),
])
def test_signal_counts_match_06(script_loader, payload, st, expect_bull, expect_risk):
    """信号计数须与 06 原实现逐项一致。"""
    m06 = _load_06()
    from common.mechanism_state import collect_signals_for
    r = pd.Series(payload)
    new_b, new_r = collect_signals_for(r, st)
    old_b, old_r = m06._collect_signals_for(r, st)
    assert new_b == old_b and new_r == old_r
    assert len(new_b) == expect_bull and len(new_r) == expect_risk


def test_share_outlier_warning_migrated():
    """份额异常提示逻辑须随迁移保留。"""
    from common.mechanism_state import collect_signals_for
    r = pd.Series({"code": "510050", "has_option": 1,
                   "direction_tag": "中性", "share_signal": "顺势加仓",
                   "share_chg_5d": 0.527})
    bull, _ = collect_signals_for(r, {})
    txt = str(bull)
    assert "幅度异常偏大" in txt


def test_effective_votes_annotation_migrated():
    """有效票 N/5 标注逻辑须随迁移保留。"""
    from common.mechanism_state import collect_signals_for
    r = pd.Series({"code": "510050", "has_option": 1,
                   "direction_tag": "偏强", "direction_score": 3,
                   "direction_n_valid": 3, "ret5": 1.0, "ret20": 2.0})
    bull, _ = collect_signals_for(r, {})
    assert "有效票 3/5" in str(bull)


# ---------- 3. 调用方已切换 ----------

def test_06r_uses_rule_layer():
    """06r 的判定必须来自规则层。

    例外：compare_with_06 里对旧函数的调用是**有意的**（用于验证迁移一致），
    不计入违规。此处只检查生成路径（A区/B区逐标的渲染函数）。
    """
    text = (_ROOT / "code" / "06r_interpret_report.py").read_text(encoding="utf-8")
    assert "common.mechanism_state" in text

    # 生成路径函数体内不得调 06 的判断函数
    for fn in ("def build_a_section", "def build_b_section", "def build_market_summary"):
        i = text.find(fn)
        assert i >= 0, f"缺少生成路径函数 {fn}"
        j = text.find("\ndef ", i + 1)
        body = text[i:j if j > 0 else len(text)]
        assert "m06._collect_signals_for" not in body, f"{fn} 仍依赖 06 判断函数"
        assert "m06._proxy_mech_for" not in body, f"{fn} 仍依赖 06 判断函数"


def test_06b_only_needs_structure_map():
    """06b 只应依赖 06 的 _load_structure_map（取数，非判断）。"""
    text = (_ROOT / "code" / "06b_b2b_report.py").read_text(encoding="utf-8")
    import re
    calls = set(re.findall(r"(?:report_mod|mod)\.(\w+)", text))
    assert calls <= {"_load_structure_map", "__file__"}, f"06b 依赖了判断函数: {calls}"