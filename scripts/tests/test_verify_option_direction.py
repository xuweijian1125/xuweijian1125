"""体检项「期权方向链路可运行」的回归测试。

锁住一条核心能力：**区分「样本不足」与「算不出来」**。
    历史 <20 天且分位全 NaN → 通过（如实反映样本不足）
    历史 ≥20 天但分位全 NaN → 失败（计算有缺陷）

这条能力正是当初 B 区 pairs 列名 bug 的教训：
单元测试全绿、体检全绿，而链路其实已断。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_TESTS = _ROOT / "tests"


def test_verify_script_exists():
    assert (_TESTS / "verify_option_direction.py").exists()


def test_registered_in_checks():
    """体检项清单必须包含期权方向链路。"""
    src = (_ROOT / "code" / "run_checks.py").read_text(encoding="utf-8")
    assert "verify_option_direction.py" in src
    assert "期权方向链路" in src


def test_verify_script_runs():
    """该体检脚本须能在真实数据上跑通（退出码0）。"""
    r = subprocess.run(
        [sys.executable, str(_TESTS / "verify_option_direction.py")],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(_ROOT),
    )
    assert r.returncode == 0, f"体检脚本失败:\n{r.stdout[-2000:]}\n{r.stderr[-800:]}"
    assert "总体:" in r.stdout


def test_script_distinguishes_sample_shortage_from_failure():
    """核心：须区分「样本不足」与「算不出来」。

    源码里必须同时存在这两种判定分支：
    - 历史 < 门槛 → 提示属正常
    - 历史 ≥ 门槛却全空 → 判失败
    """
    src = (_TESTS / "verify_option_direction.py").read_text(encoding="utf-8")
    assert "样本不足" in src
    assert "说明计算有缺陷" in src or "计算有缺陷" in src
    # 必须有基于天数的分支
    assert "n_days >= min_hist" in src


def test_script_checks_all_five_grades():
    """须验证 A/B/C/D/X 五档都能触发。"""
    src = (_TESTS / "verify_option_direction.py").read_text(encoding="utf-8")
    for g in ('"A"', '"B"', '"C"', '"D"', '"X"'):
        assert g in src, f"未检查分级 {g}"


def test_script_checks_regime_has_no_direction():
    """须验证波动确认不含 direction 字段（防止越界产方向）。"""
    src = (_TESTS / "verify_option_direction.py").read_text(encoding="utf-8")
    assert '"direction" in reg' in src
    assert "不应含 direction" in src or "只描述环境" in src


def test_report_shows_option_direction_item():
    """体检报告「各项结果」表须出现该项。"""
    rpt = _ROOT / "工作区" / "10_体检报告.md"
    if not rpt.exists():
        pytest.skip("未生成体检报告")
    txt = rpt.read_text(encoding="utf-8")
    i = txt.find("## 各项结果")
    j = txt.find("## 说明", i)
    seg = txt[i:j] if i > 0 else txt
    assert "期权方向链路可运行" in seg, "体检报告未列出该项"