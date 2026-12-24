"""第四轮小尾巴验证（2026-11-29）。

1. FEATURE_PREFIXES 须与 features_history 实际前缀同步（否则持续误报）；
2. 05b 排除须是白名单（未来新标签默认安全），不能只是单值排除；
3. 05b/07 的 docstring 首行须反映新口径（§3 说明列从首行提取）。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _src(name):
    return (_ROOT / "code" / name).read_text(encoding="utf-8")


def test_prefixes_match_actual_data():
    """FEATURE_PREFIXES 必须覆盖 features_history 的全部实际前缀。

    不同步会导致对现有列持续误报"未知前缀"，护栏变噪音。
    """
    from common.columns import FEATURE_PREFIXES
    p = _ROOT / "data" / "features" / "features_history.parquet"
    if not p.exists():
        pytest.skip("无 features_history")
    cols = list(pd.read_parquet(p).columns)
    actual = {c.split("_")[0] for c in cols}
    missing = sorted(actual - set(FEATURE_PREFIXES))
    assert not missing, f"清单缺这些实际前缀（会误报）: {missing}"


def test_no_false_alarm_on_real_columns():
    """对现有全部列，未知前缀检测必须零误报。"""
    from common.columns import unknown_prefix_columns
    p = _ROOT / "data" / "features" / "features_history.parquet"
    if not p.exists():
        pytest.skip("无 features_history")
    cols = list(pd.read_parquet(p).columns)
    assert unknown_prefix_columns(cols) == []


def test_05b_uses_whitelist_not_single_exclusion():
    """05b 必须是白名单判定：非偏强/偏弱一律 None 排除。

    单值排除（只排"数据不足"）在未来新增标签时会复发同类 bug。
    """
    text = _src("05b_structure_validation.py")
    i = text.find("def conditional_hit_rate")
    seg = text[i:i + 3000]
    assert "signal_dir is None" in seg, "05b 未采用白名单三值判定"
    # 不得再把 else 分支兜底成 neutral
    assert '"neutral"\n            )' not in seg, "05b 仍把未知标签兜底为 neutral"


def test_05b_docstring_first_line_mentions_exclusion():
    text = _src("05b_structure_validation.py")
    i = text.find("def conditional_hit_rate")
    seg = text[i:i + 400]
    assert "数据不足" in seg or "三值" in seg, "05b docstring 首行未反映排除口径"


def test_07_docstring_first_line_mentions_exclusion():
    text = _src("07_scorecard.py")
    i = text.find("def score_direction")
    seg = text[i:i + 400]
    assert "数据不足" in seg, "07 docstring 首行未反映排除口径"


def test_03_does_not_call_blocking_check():
    """03 落列不得调用抛异常的 check_new_columns（会中断当天写入）。"""
    text = _src("03_spot_features.py")
    i = text.find("def append_history")
    seg = text[i:i + 1800]
    assert "check_new_columns(" not in seg
    assert "find_collisions" in seg and "unknown_prefix_columns" in seg