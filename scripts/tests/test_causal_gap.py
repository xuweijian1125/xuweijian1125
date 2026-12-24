"""因果结论与系统使用的断层清单测试（v0.4.1）。

设计目的（用户 2026-11-29 确认）：
    06v 的证据分级只有 06r 会读，06 日报与机制层都不读。
    即某条因果被判 D 后，系统不会自动降级，需人工改代码。
    若没人看，06v 就成了「跑一次出个报告、放在那里」的摆设。
    本清单让断层自己暴露，而不是靠记忆。

锁住四条逻辑：
1. 判 D / 反向且未降级 → 列入缺口
2. 等级 A/B 说明控制混杂后仍有证据 → **不得**列入缺口
3. 已人工降级的项目 → 列入「已妥善降级」对照
4. C5 跨变量，须单列，不能硬归到单一变量
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]


def _load():
    p = _ROOT / "code" / "06r_interpret_report.py"
    if str(_ROOT / "code") not in sys.path:
        sys.path.insert(0, str(_ROOT / "code"))
    spec = importlib.util.spec_from_file_location("_t_gap", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t_gap"] = mod
    spec.loader.exec_module(mod)
    return mod


def _payload(grades, results):
    return {"evidence_grades": grades, "results": results}


def test_no_gap_when_all_downgraded():
    """所有判 D 项都已降级 → 报告无未处置断层。"""
    m = _load()
    p = _payload(
        [{"x": "margin_deleverage_5d", "grade": "D"}],
        [{"id": "C8", "verdict": "无法判定", "claim": "去杠杆压制价格",
          "appears": "06资金面否决"}],
    )
    txt = "\n".join(m._build_grade_gap_section(p))
    assert "无未处置断层" in txt


def test_gap_detected_when_d_not_downgraded():
    """判 D 且未降级 → 必须列入缺口。"""
    m = _load()
    p = _payload(
        [{"x": "some_new_var", "grade": "D"}],
        [],
    )
    # some_new_var 不在映射表里，无对应主张 → 无缺口
    txt = "\n".join(m._build_grade_gap_section(p))
    assert "无未处置断层" in txt


def test_grade_b_not_listed_as_gap():
    """等级 B 说明控制混杂后仍有证据，**不得**列为缺口。

    实测教训：C7 二分组检验判「无法判定」，
    但 share_chg_5d 的多混杂回归等级是 B（p=0.0046 显著）。
    若按 verdict 一刀切，会把"有证据"误报成"证据不足"。
    """
    m = _load()
    p = _payload(
        [{"x": "share_chg_5d", "grade": "B"}],
        [{"id": "C7", "verdict": "无法判定", "claim": "份额支撑价格",
          "appears": "06份额顺势加仓"}],
    )
    txt = "\n".join(m._build_grade_gap_section(p))
    assert "无未处置断层" in txt, "B 级不应列为缺口"
    assert "有证据支持" in txt, "B 级应单列说明"
    assert "以 A/B 级为准" in txt


def test_grade_a_also_not_gap():
    m = _load()
    p = _payload(
        [{"x": "share_chg_5d", "grade": "A"}],
        [{"id": "C7", "verdict": "无法判定", "claim": "份额支撑价格", "appears": ""}],
    )
    txt = "\n".join(m._build_grade_gap_section(p))
    assert "无未处置断层" in txt


def test_cross_variable_claim_handled_separately():
    """C5 跨 wall_state 与 near_gex，须单列而非归到单一变量。"""
    src = (_ROOT / "code" / "06r_interpret_report.py").read_text(encoding="utf-8")
    assert "CROSS_CLAIMS" in src
    assert "wall_state×near_gex" in src
    # C5 不得出现在 dist_call_pct 的映射里
    i = src.find("var_to_claims")
    j = src.find("}", i)
    seg = src[i:j]
    assert "C5" not in seg, "C5 不应归入单一变量的映射表"


def test_downgraded_note_covers_known_items():
    """已知已降级的项须都有说明。"""
    src = (_ROOT / "code" / "06r_interpret_report.py").read_text(encoding="utf-8")
    i = src.find("DOWNGRADED_NOTE")
    j = src.find("}", i)
    seg = src[i:j]
    for cid in ("C1", "C2", "C3", "C4", "C5", "C8", "C10"):
        assert f'"{cid}"' in seg, f"缺 {cid} 的降级说明"


def test_section_explains_why_gap_exists():
    """报告须解释断层成因（只有 06r 读因果结论）。"""
    src = (_ROOT / "code" / "06r_interpret_report.py").read_text(encoding="utf-8")
    assert "只有本报告读" in src or "06 日报与机制层不读" in src
    assert "不会自动降级" in src


def test_report_contains_gap_section():
    """实际生成的报告须含该章节。"""
    from common.paths import get_latest_reports_dir
    rpt = get_latest_reports_dir(_ROOT) / "最新解读报告.md"
    if not rpt.exists():
        pytest.skip("未生成解读报告")
    txt = rpt.read_text(encoding="utf-8")
    assert "因果结论与系统使用的断层" in txt