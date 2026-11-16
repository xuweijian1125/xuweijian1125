"""一键体检 MD 报告的回归测试。

锁住用户要求：
- 体检完成后在 工作区/ 生成 MD 报告
- 每次体检自动刷新（固定文件名、覆盖，不堆积）
- 报告时间 = 最近一次体检的运行时间
另锁住两个实测发现的坑：
- pytest.ini 已含 -q，命令行再加会变 -qq 抑制汇总行 → 项数取不到
- 项数不得写死
"""
from __future__ import annotations

import io
import re
import tokenize
from datetime import datetime, timedelta
from pathlib import Path

import pytest


def _load(script_loader, root=None):
    mod = script_loader("run_checks.py")
    if root is not None:
        mod.PROJECT_ROOT = root
        mod.WORKSPACE_DIR = root / "工作区"
        mod.REPORT_FILE = mod.WORKSPACE_DIR / "10_体检报告.md"
    return mod


def test_report_path_is_workspace_fixed_name(script_loader):
    """报告必须落在工作区、固定名 10_体检报告.md（接现有 01~09 编号）。"""
    mod = script_loader("run_checks.py")
    assert mod.REPORT_FILE.name == "10_体检报告.md"
    assert mod.REPORT_FILE.parent.name == "工作区"


def test_report_written_and_overwritten(script_loader, tmp_path):
    """连写两次：文件数不增、内容被本次覆盖。"""
    mod = _load(script_loader, tmp_path)
    t1 = datetime(2026, 11, 14, 10, 0, 0)
    p1 = mod.write_report([("功能测试（5 项）", True, "5 项全部通过")],
                          {}, t1, 0)
    assert p1.exists()
    first = p1.read_text(encoding="utf-8")
    assert "2026-11-14 10:00:00" in first

    t2 = datetime(2026, 11, 14, 11, 30, 0)
    p2 = mod.write_report([("功能测试（7 项）", True, "7 项全部通过")],
                          {}, t2, 0)
    second = p2.read_text(encoding="utf-8")
    assert p1 == p2, "必须是同一文件覆盖，不新建"
    assert "2026-11-14 11:30:00" in second
    assert "10:00:00" not in second, "旧内容应被完全替换"
    # 只检查体检结论区：报告现在还附了方案进度表与技术档案，
    # 那些章节含"0/15 项"之类字样，全文搜"5 项"会误判。
    head = second.split("## 方案进度表")[0]
    assert "7 项全部通过" in head
    assert "5 项全部通过" not in head, "旧的体检结论应被替换"
    files = list((tmp_path / "工作区").glob("*体检*"))
    assert len(files) == 1, f"不应堆积多个报告: {files}"


def test_report_time_uses_started_not_now(script_loader, tmp_path):
    """报告时间取传入的体检开始时刻，不是写文件的那一刻。"""
    mod = _load(script_loader, tmp_path)
    started = datetime.now() - timedelta(minutes=5)
    p = mod.write_report([("x", True, "ok")], {}, started, 0)
    txt = p.read_text(encoding="utf-8")
    assert f"{started:%Y-%m-%d %H:%M:%S}" in txt


def test_failure_report_has_details(script_loader, tmp_path):
    """失败时必须出报告，且含失败详情原文。"""
    mod = _load(script_loader, tmp_path)
    results = [("功能测试（3 项）", False, "1 failed, 2 passed"),
               ("期权定价公式", True, "总体: PASS")]
    details = {"功能测试（3 项）": "E   assert 1 == 2"}
    p = mod.write_report(results, details, datetime.now(), 1)
    txt = p.read_text(encoding="utf-8")
    assert "有 1 项未通过" in txt
    assert "## 失败详情" in txt
    assert "assert 1 == 2" in txt


def test_env_error_report(script_loader, tmp_path):
    """缺依赖（退出码2）也要出报告，说明原因与安装提示。"""
    mod = _load(script_loader, tmp_path)
    p = mod.write_report([], {}, datetime.now(), 2,
                         env_error="没有安装 pytest\n    python -m pip install pytest")
    txt = p.read_text(encoding="utf-8")
    assert "未能执行" in txt
    assert "## 环境问题" in txt
    assert "pip install pytest" in txt


def test_pass_report_verdict(script_loader, tmp_path):
    mod = _load(script_loader, tmp_path)
    p = mod.write_report([("a", True, "ok"), ("b", True, "ok")],
                         {}, datetime.now(), 0)
    txt = p.read_text(encoding="utf-8")
    assert "全部通过（2/2）" in txt
    assert "## 失败详情" not in txt


def test_table_pipe_escaped(script_loader, tmp_path):
    """说明里含竖线或换行时不得破坏 MD 表格。"""
    mod = _load(script_loader, tmp_path)
    p = mod.write_report([("x", True, "a|b\nc")], {}, datetime.now(), 0)
    txt = p.read_text(encoding="utf-8")
    row = [l for l in txt.split("\n") if l.startswith("| x ")][0]
    assert "\\|" in row, "内容里的竖线须转义"
    assert "\n" not in row and "c" in row, "换行须压成空格，不得断行"
    # 只数未被转义的竖线（转义后的 \| 不算列分隔符）
    unescaped = len(re.findall(r"(?<!\\)\|", row))
    assert unescaped == 4, f"表格列数被破坏: {row}"


def test_no_double_quiet_flag(script_loader):
    """pytest.ini 已含 -q，命令行不得再加，否则 -qq 抑制汇总行。

    这是实测踩到的坑：加了 -q 后输出只有进度点，
    正则取不到 "N passed"，项数显示为空。
    """
    mod = script_loader("run_checks.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    m = re.search(r'"-m",\s*"pytest"([^\]]*)\]', src)
    assert m, "未找到 pytest 调用"
    assert '"-q"' not in m.group(1), "命令行不应再加 -q"
    ini = (mod.PROJECT_ROOT / "pytest.ini")
    if ini.exists():
        assert "-q" in ini.read_text(encoding="utf-8"), "配置里应已有 -q"


def test_item_count_not_hardcoded(script_loader):
    """项数不得写死。判断须剥离注释——注释里引述旧值是允许的。"""
    mod = script_loader("run_checks.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    code_tokens = [t.string for t in tokenize.generate_tokens(io.StringIO(src).readline)
                   if t.type not in (tokenize.COMMENT, tokenize.STRING)]
    code_text = " ".join(code_tokens)
    assert "22 项" not in code_text, "可执行代码里不得写死项数"


def test_report_write_failure_does_not_crash(script_loader, tmp_path):
    """报告写不进去时只警告，不得影响体检结论。"""
    mod = _load(script_loader, tmp_path)
    # 用一个已存在的同名文件占住目录位置，使 mkdir/write 失败
    ws = tmp_path / "工作区"
    ws.write_text("i am a file, not a dir", encoding="utf-8")
    got = mod.write_report([("x", True, "ok")], {}, datetime.now(), 0)
    assert got is None, "写失败应返回 None 而非抛异常"