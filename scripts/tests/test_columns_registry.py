"""列名防撞名校验测试（技术债 #6，2026-11-29）。

背景：features_history 121 列 / 43 前缀，near_*/mid_*/far_*/last_* 四套
高度相似，此前靠文档自觉查重，存在静默覆盖风险。
common/columns.py 提供机制化校验（只校验不改名，不介入计算）。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from common.columns import (
    ColumnCollision,
    check_new_columns,
    find_collisions,
    unknown_prefix_columns,
)

_ROOT = Path(__file__).resolve().parent.parent

EXISTING = ["code", "near_atm_iv", "far_atm_iv", "mid_pcr", "last_oi",
            "margin_balance", "share_chg_5d"]


def test_collision_detected_on_same_name():
    with pytest.raises(ColumnCollision, match="撞名"):
        check_new_columns(EXISTING, ["near_atm_iv"])


def test_no_false_positive_on_similar_prefix():
    """前缀相似但不同名属正常，不得误报（near_/far_ 是合法并存）。"""
    check_new_columns(EXISTING, ["near_atm_iv_chg_2d"])


def test_duplicate_within_batch_detected():
    with pytest.raises(ColumnCollision, match="内部重复"):
        check_new_columns(EXISTING, ["new_a", "new_a"])


def test_clean_add_passes():
    check_new_columns(EXISTING, ["near_gex_share", "far_gex_share"])


def test_find_collisions_returns_all():
    hits = find_collisions(EXISTING, ["code", "new_x", "mid_pcr"])
    assert set(hits) == {"code", "mid_pcr"}


def test_unknown_prefix_flags_new_group():
    out = unknown_prefix_columns(["code", "brand_new_col", "near_atm_iv"])
    assert out == ["brand_new_col"]


def test_known_prefixes_not_flagged():
    assert unknown_prefix_columns(EXISTING) == []


def test_check_does_not_mutate_input():
    existing = list(EXISTING)
    new = ["fresh_col"]
    check_new_columns(existing, new)
    assert existing == EXISTING and new == ["fresh_col"]


# ---------- 预留前缀守护（2026-11-29 补） ----------
# sample_/cold_/mech_ 是"清单里有、数据里没有"的预留项，处于
# "清单缺实际前缀"与"对现有列误报"两道测试的盲区：
# 误删它们时两道测试都不报。此处单独守护。

RESERVED_PREFIXES = ["sample", "cold", "mech"]


def test_reserved_prefixes_present():
    """预留前缀必须在清单中存在（误删会导致未来产出时误报未知前缀）。"""
    from common.columns import FEATURE_PREFIXES
    missing = [p for p in RESERVED_PREFIXES if p not in FEATURE_PREFIXES]
    assert not missing, (
        f"预留前缀被删除: {missing}。删除前须确认无下游依赖"
        f"（它们是已知语义组，只是当前数据尚未产出）")


def test_reserved_prefixes_are_documented_in_source():
    """预留前缀须在源码里有"预留"标注，避免被当垃圾清理。"""
    text = (_ROOT / "code" / "common" / "columns.py").read_text(encoding="utf-8")
    assert "预留" in text, "FEATURE_PREFIXES 缺少'预留'标注说明"