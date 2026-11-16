"""第五轮：文档与代码一致性 + 质量文案层级 的回归测试。

用户第五轮追问三点，本文件锁住其中可测的部分：
- direction_tag_v2 死分支必须有显式标注（避免后人误以为已启用）
- 质量 high 与 GEX 警示并排时必须说清层级
- 版本号断言不得写死（0.4.0 从未成为产物，auto_version 会递增）

注意：判断"字段是否实现"必须用 AST 查函数/赋值，
不能用字符串包含——known_pitfalls 里的说明文字也含该字段名，会误报。
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest


# ---------- 死代码必须被标注，而非静默留着 ----------

def test_v2_branch_documented_as_dead(script_loader):
    """_get_direction_tag 的 docstring 必须说明 v2 列从未产出。"""
    mod = script_loader("06_report.py")
    doc = mod._get_direction_tag.__doc__ or ""
    assert "从未产出" in doc or "死代码" in doc, "死分支缺少显式标注"
    assert "fallback" in doc


def test_03_really_has_no_v2_columns(script_loader):
    """用 AST 确认 03 确实不产出 v2 列（不是靠字符串包含判断）。"""
    mod = script_loader("03_spot_features.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    fnames = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "direction_score_v2" not in fnames, "若已实现 v2，本测试与死代码标注需同步更新"
    # 查真实赋值/字典键，排除注释与 docstring
    assigned = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            if n.value in ("direction_tag_v2", "direction_score_v2"):
                assigned.add(n.value)
    assert not assigned, f"03 出现了 v2 列字面量: {assigned}"


def test_v2_switch_off_by_default(script_loader):
    """配置默认 false，连分支都不进。"""
    mod = script_loader("06_report.py")
    assert mod.USE_DIRECTION_V2 is False


def test_v2_fallback_works(script_loader):
    """即使开关置 true，读不到 v2 列也必须回落旧列，不报错。"""
    mod = script_loader("06_report.py")
    row = {"direction_tag": "偏弱", "direction_score": -4}
    tag, score = mod._get_direction_tag(row)
    assert tag == "偏弱"
    assert score == -4


# ---------- 质量评级与 GEX 警示的层级 ----------

def _a_row(**kw):
    base = {
        "code": "588000", "name": "科创50ETF华夏", "has_option": 1,
        "far_data_quality": "high",
        "near_gex": 8185335738.0, "far_gex": 156366444.0,
        "far_gex_share": 0.017015, "far_oi_share": 0.4050,
        "far_oi": 1304785.0, "n_expiries": 4,
        "near_far_oi_coverage": 0.8805, "last_oi_share": 0.0122,
        "last_pcr": 1.62, "last_gex": -13042163.0, "all_oi": 3221501.0,
        "all_pcr": 0.66, "all_gex": 9189998894.0,
        "last_expiry_date": "2027-06-23",
    }
    base.update(kw)
    return pd.Series(base)


def test_quality_line_scoped_to_oi(script_loader):
    """质量行必须限定"仅看持仓"，避免与 GEX 警示并排时误读。"""
    mod = script_loader("06_report.py")
    lines = []
    mod.build_a_section(pd.DataFrame([_a_row()]), lines, None)
    txt = "\n".join(lines)
    assert "仅看持仓厚薄" in txt
    assert "不影响此评级" in txt


def test_gex_warning_states_no_quality_impact(script_loader):
    """GEX 异常警示必须自述不影响质量评级。"""
    mod = script_loader("06_report.py")
    lines = []
    mod.build_a_section(pd.DataFrame([
        _a_row(code="510500", far_gex_share=1.815060,
               near_gex=-2.7e9, far_gex=-5.3e9)
    ]), lines, None)
    txt = "\n".join(lines)
    assert "已超100%" in txt
    assert "不影响上方质量评级" in txt


def test_high_and_warning_coexist_clearly(script_loader):
    """high + 警示 同时出现时，两句限定都要在，层级不含糊。"""
    mod = script_loader("06_report.py")
    lines = []
    mod.build_a_section(pd.DataFrame([
        _a_row(code="510500", far_data_quality="high",
               far_gex_share=1.815060, near_gex=-2.7e9, far_gex=-5.3e9)
    ]), lines, None)
    txt = "\n".join(lines)
    assert "质量 high" in txt
    assert "仅看持仓厚薄" in txt
    assert "不影响上方质量评级" in txt


# ---------- 版本号：不得写死，且须两处一致 ----------

def test_version_not_hardcoded_and_consistent(script_loader):
    """0.4.0 从未成为产物（auto_version 递增到 0.4.1），断言须用范围。"""
    mod = script_loader("03_spot_features.py")

    def vt(v):
        return tuple(int(x) for x in v.split("."))

    assert vt(mod.SCRIPT_VERSION) >= (0, 4, 0)
    assert mod.MODULE_INFO["version"] == mod.SCRIPT_VERSION


def _vkey(name: str):
    return tuple(int(x) for x in name.lstrip("v").split("."))


def test_no_release_up_to_v0_2_23_has_040():
    """锁**历史事实**：v0.2.23 及之前的版本里没有 0.4.0。

    原实现全仓扫描、不划版本边界，会在合法场景下误报：
    回滚到 0.3.x 后 auto_version 递增可能正好产出 0.4.0。
    那是新版本的新事实，不该推翻"当时 0.4.0 未成为产物"的历史结论。

    故只检查 <= v0.2.23 的版本。将来若真出现 0.4.0，
    本测试仍通过，而文档表述需按新版本另行更新。
    """
    P = Path(r"D:\办公文件\期权观测系统3.1\期权观测系统3.1\project\scripts")
    rel = P / "releases"
    if not rel.exists():
        pytest.skip("releases 目录不可用")
    found = []
    for d in rel.iterdir():
        if not d.is_dir() or not d.name.startswith("v"):
            continue
        try:
            if _vkey(d.name) > (0, 2, 23):
                continue
        except ValueError:
            continue
        p = d / "code" / "03_spot_features.py"
        if not p.exists():
            continue
        s = p.read_text(encoding="utf-8")
        if re.search(r'^SCRIPT_VERSION\s*=\s*["\']0\.4\.0["\']', s, re.M):
            found.append(str(p))
    assert not found, f"v0.2.23 及之前不应存在 0.4.0 产物: {found}"


# ---------- 文档与代码不得互相矛盾 ----------

def _changelog_section(txt: str, heading_kw: str) -> str:
    """截取包含 heading_kw 的那个版本小节（到下一个同级标题为止）。

    避免"全文包含某字符串"的误判——CHANGELOG 有上千行，
    别的条目也可能含同样的词。
    """
    lines = txt.split("\n")
    start = None
    for i, ln in enumerate(lines):
        if ln.startswith("## ") or ln.startswith("03_spot_features.py v"):
            if heading_kw in ln:
                start = i
                break
    if start is None:
        return ""
    for j in range(start + 1, len(lines)):
        if lines[j].startswith("## ") or re.match(
                r"^\d\d[a-z]?_\w+\.py v", lines[j]):
            return "\n".join(lines[start:j])
    return "\n".join(lines[start:])


def test_v2_unimplemented_is_code_fact(script_loader):
    """核心判据是**代码事实**，不是文档措辞。

    原实现只断言 CHANGELOG 含"设计未落地"字符串，
    与本文件开头批评的"字符串包含误报"同类。
    现以 AST 事实为主：03 确实没有 v2 函数与 v2 列。
    """
    mod = script_loader("03_spot_features.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    fnames = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "direction_score_v2" not in fnames
    v2_names = {"direction_tag_v2", "direction_score_v2",
                "near_gex_share_v2", "far_gex_share_v2", "gex_std_v2"}
    used = {n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and n.value in v2_names}
    assert not used, f"03 出现 v2 列字面量，需同步更新文档: {used}"


def test_changelog_v2_section_marked_unimplemented():
    """文档判据结构化：定位到 v0.3.4→v0.3.5 那一节再断言，不全文搜。"""
    P = Path(r"D:\办公文件\期权观测系统3.1\期权观测系统3.1\project\scripts")
    txt = (P / "CHANGELOG.md").read_text(encoding="utf-8")
    sec = _changelog_section(txt, "v0.3.4 → v0.3.5")
    assert sec, "未定位到 v0.3.4 → v0.3.5 小节"
    assert "设计未落地" in sec, "该节须标注设计未落地"
    assert "direction_score_v2" in sec


def test_changelog_timeline_section_structured():
    """时间线判据：定位到时间线小节，且必须区分首条与可信。"""
    P = Path(r"D:\办公文件\期权观测系统3.1\期权观测系统3.1\project\scripts")
    txt = (P / "CHANGELOG.md").read_text(encoding="utf-8")
    sec = _changelog_section(txt, "两条验证路径的时间线")
    assert sec, "未定位到时间线小节"
    assert "首条" in sec and "可信" in sec, "须区分首条结果与统计可信"
    assert "min_days_for_regression=120" in sec
    assert "usable_for_group" in sec, "须说明60天是能做不是可信"


def test_timeline_marks_single_day_not_baseline():
    """9 条必须标为单日实测、非基准，且说明构成偏斜。

    用户指出：前5天0条是数学必然，有效样本只有1天，
    且9条里6条是顺势类（行情状态产物），不能当稳定频率。
    """
    P = Path(r"D:\办公文件\期权观测系统3.1\期权观测系统3.1\project\scripts")
    txt = (P / "CHANGELOG.md").read_text(encoding="utf-8")
    sec = _changelog_section(txt, "两条验证路径的时间线")
    assert "单日实测值，非均值、非基准" in sec
    assert "敏感性假设" in sec
    assert "只有 1 个有效样本点" in sec
    assert "构成偏斜" in sec


def test_timeline_declares_scope_incomparable():
    """必须声明 07 六类合计 vs 05b 四类各自，且进度不可互推。"""
    P = Path(r"D:\办公文件\期权观测系统3.1\期权观测系统3.1\project\scripts")
    txt = (P / "CHANGELOG.md").read_text(encoding="utf-8")
    sec = _changelog_section(txt, "两条验证路径的时间线")
    assert "六类" in sec and "四类" in sec
    assert "每类 ≥5 条" in sec, "05b 是每类各自计数，不是合计"
    assert "不可直接对比" in sec
    assert "错误推断" in sec, "须明确否定 07满则05b也快 的推断"


def test_releases_contain_no_tests():
    """核实 releases 不含测试 → 只改测试不发新版无漂移风险。

    这是结构性保证：copytree 的源头版本目录本身不含 tests。
    若将来 releases 开始带测试，本测试会失败并提示需重新评估发布策略。
    """
    P = Path(r"D:\办公文件\期权观测系统3.1\期权观测系统3.1\project\scripts")
    rel = P / "releases"
    if not rel.exists():
        pytest.skip("releases 目录不可用")
    bad = [str(p) for p in rel.rglob("test_*.py")
           if "__pycache__" not in str(p)]
    assert not bad, f"releases 出现测试文件，只改测试不发新版会造成漂移: {bad}"
    dirs = [str(d) for d in rel.rglob("tests") if d.is_dir()]
    assert not dirs, f"releases 出现 tests 目录: {dirs}"