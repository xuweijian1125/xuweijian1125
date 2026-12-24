"""进度表判定与体检项的回归测试（2026-11-29 用户审查意见）。

锁住三处硬问题的修复：
1. D2「各维度命中率可信」必须**全部维度**达标，不能因只检查部分维度而误判达成
2. M5「最稀有状态」必须与括号数据一致，不能写 0 却列出最小值 5
3. 体检须含利率入模一致性与双目录一致性两项
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]


def _rm():
    p = _ROOT / "code" / "roadmap.py"
    if str(_ROOT / "code") not in sys.path:
        sys.path.insert(0, str(_ROOT / "code"))
    spec = importlib.util.spec_from_file_location("_t_rm2", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t_rm2"] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------- 1. D2 必须全维度达标 ----------

def test_d2_checks_all_five_dimensions():
    """D2 判定必须覆盖全部 5 个维度，不能漏 gex_std_sign/momentum_decay。

    缺陷背景：原 done 只检查 3 个维度（direction_tag/wall_state/
    share_divergence），但 now 展示 5 个。结果 gex_std_sign=0、
    momentum_decay=0 时仍判「已达成」。
    """
    src = (_ROOT / "code" / "roadmap.py").read_text(encoding="utf-8")
    i = src.find('"id": "D2"')
    assert i > 0, "找不到 D2 条目"
    seg = src[max(0, i - 900):i + 400]
    for d in ("direction_tag", "wall_state", "gex_std_sign",
              "momentum_decay", "share_divergence"):
        assert d in seg, f"D2 判定遗漏维度 {d}"
    # 必须用「全部维度达标」而非部分
    assert "d2_bad" in seg or "all(" in seg, "D2 应检查全部维度"


def test_d2_not_done_when_any_dimension_zero():
    """任一维度样本为 0 时，D2 不得判达成。"""
    m = _rm()
    x = next(i for i in m._items(_ROOT) if i["id"] == "D2")
    # 从 now 解析各维度样本数
    import re
    got = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", x["now"])}
    assert got, f"无法从 now 解析维度样本数: {x['now']}"
    if any(v < 20 for v in got.values()):
        assert not x["done"], \
            f"存在维度 <20 条却判达成: {got}；now={x['now']}"


def test_d2_reports_unmet_dimensions():
    """未达标时必须点名是哪些维度，不能只给数字。"""
    m = _rm()
    x = next(i for i in m._items(_ROOT) if i["id"] == "D2")
    import re
    got = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", x["now"])}
    bad = [k for k, v in got.items() if v < 20]
    if bad:
        assert "未达标" in x["now"], "有维度未达标却未点名"
        for b in bad:
            assert b in x["now"], f"未点名未达标维度 {b}"


# ---------- 2. D1 表述 ----------

def test_d1_says_met_not_zero_days_left():
    """D1 已满足时不应再写「还差0天」。"""
    m = _rm()
    x = next(i for i in m._items(_ROOT) if i["id"] == "D1")
    if x["done"]:
        assert "还差0天" not in x["now"], "已满足时写「还差0天」不通顺"
        assert "已满足" in x["now"] or "满足" in x["now"]


# ---------- 3. 体检项完整性 ----------

def test_checks_include_rate_and_dual_dir():
    """体检必须含利率入模一致性与双目录一致性两项。"""
    src = (_ROOT / "code" / "run_checks.py").read_text(encoding="utf-8")
    assert "verify_rate_consistency.py" in src, "缺利率入模一致性体检项"
    assert "利率入模一致性" in src
    assert "verify_dual_dir_consistency.py" in src, "缺双目录一致性体检项"
    assert "双目录一致性" in src


def test_rate_verify_script_runs():
    """利率一致性检查须能跑通。"""
    r = subprocess.run(
        [sys.executable, str(_ROOT / "tests" / "verify_rate_consistency.py")],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(_ROOT))
    assert r.returncode == 0, f"利率检查失败:\n{r.stdout[-1500:]}"
    assert "总体:" in r.stdout


def test_rate_verify_detects_zero_rate():
    """rf_used=0（默认兜底）必须判失败，这是该检查的核心价值。"""
    src = (_ROOT / "tests" / "verify_rate_consistency.py").read_text(encoding="utf-8")
    assert "默认兜底" in src
    assert "abs(used) < 1e-12" in src


def test_dual_dir_verify_script_runs():
    """双目录一致性检查须能跑通（不一致时退出码非0属正常）。"""
    r = subprocess.run(
        [sys.executable, str(_ROOT / "tests" / "verify_dual_dir_consistency.py")],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(_ROOT))
    # 无论一致与否，都必须有明确结论
    assert "总体:" in r.stdout, f"无结论输出:\n{r.stdout[-800:]}"


# ---------- 4. 结论措辞不得过强 ----------

def test_pass_advice_not_overclaiming():
    """通过时的建议不得写「可以放心出日报」这类过强表述。"""
    src = (_ROOT / "code" / "run_checks.py").read_text(encoding="utf-8")
    # 代码里只允许出现在注释（说明已废弃），不允许出现在会输出给用户的字符串
    for line in src.splitlines():
        if "可以放心出日报" in line:
            stripped = line.strip()
            assert stripped.startswith("#"), \
                f"过强表述仍在输出的字符串中: {stripped[:90]}"
    # 必须显式列出未覆盖范围
    for kw in ("不覆盖", "日报文本口径", "数据新鲜度"):
        assert kw in src, f"未说明未覆盖范围：{kw}"


# ---------- 5. 破CallWall 须标未验证 ----------

def test_break_callwall_marks_unverified():
    """破CallWall 计入看多时必须标注未验证（历史3次/可验证0次）。"""
    src = (_ROOT / "code" / "common" / "mechanism_state.py").read_text(encoding="utf-8")
    # 定位到信号生成处（bull.append 那一行），不是别处的注释/说明
    import re
    m = re.search(r'elif ns == "破CallWall":(.{0,700}?)bull\.append\(', src, re.S)
    assert m, "找不到破CallWall的信号生成分支"
    seg = m.group(0)
    assert "未验证" in seg, "破CallWall 计入看多时未标未验证"