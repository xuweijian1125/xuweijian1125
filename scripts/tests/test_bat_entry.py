"""入口 bat 的回归测试。

锁住实测踩到的两个闪退根因：
1. cmd.exe 要求 CRLF 行尾；LF 会让 set /p 解析失败 → 窗口瞬间关闭
2. PATH 里的 python 可能是不含 pandas 的精简运行时 → ModuleNotFoundError 闪退

这两条都是"双击才暴露、命令行跑不出来"的问题，故必须用字节级断言守住。
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]


def _bats():
    return sorted(_ROOT.glob("*.bat"))


def test_all_bats_use_crlf():
    """全部入口必须 CRLF。LF 会让 set /p 解析失败 → 窗口瞬间关闭。

    2026-11-14 已统一全部 15 个入口（原先 3 个是 LF）。
    """
    bad = []
    for p in _bats():
        raw = p.read_bytes()
        crlf, lf = raw.count(b"\r\n"), raw.count(b"\n")
        if crlf != lf or crlf == 0:
            bad.append(p.name)
    assert not bad, f"以下入口行尾非CRLF，cmd 可能解析失败: {bad}"


def test_all_bats_pause_on_every_exit():
    """每个 exit /b 都要有 pause，否则窗口关闭看不到结果。"""
    bad = []
    for p in _bats():
        txt = p.read_text(encoding="utf-8")
        n_exit = len(re.findall(r"exit\s*/b", txt, re.I))
        n_pause = len(re.findall(r"^\s*pause\s*$", txt, re.I | re.M))
        if n_exit and n_pause < n_exit:
            bad.append(f"{p.name}({n_pause}pause/{n_exit}exit)")
    assert not bad, f"退出口缺 pause: {bad}"


def test_python_calling_bats_use_picker():
    """凡调用 code\\*.py 的入口，必须经解释器选择器，不得裸调 python。

    PATH 里的 python 可能是不含 pandas 的精简运行时 → 双击即闪退。
    不调 python 的入口（如 打开日报.bat 用 start）豁免，
    给它注入选择器反而凭空引入 pandas 依赖。
    """
    bad_bare, bad_nopicker = [], []
    for p in _bats():
        txt = p.read_text(encoding="utf-8")
        if not re.search(r"code\\\S+\.py", txt):
            continue  # 不调 python，豁免
        if re.search(r"^\s*python\s+code\\", txt, re.M | re.I):
            bad_bare.append(p.name)
        if "pick_python" not in txt:
            bad_nopicker.append(p.name)
    assert not bad_bare, f"仍裸调 python: {bad_bare}"
    assert not bad_nopicker, f"未用解释器选择器: {bad_nopicker}"


def test_non_python_bat_has_no_picker():
    """不调 python 的入口不应被注入选择器（避免凭空依赖 pandas）。

    实测踩过：批量修复时给 打开日报.bat 也注入了，
    导致缺 pandas 时连日报都打不开，已回退。
    """
    p = _ROOT / "打开日报.bat"
    if not p.exists():
        pytest.skip("入口不存在")
    txt = p.read_text(encoding="utf-8")
    assert "pick_python" not in txt, "该入口只用 start，不需要 Python"
    assert not re.search(r"code\\\S+\.py", txt)


@pytest.mark.parametrize("name", ["一键补跑.bat", "8_一键体检.bat"])
def test_bat_picks_python_with_pandas(name):
    """不得直接裸调 python——PATH 里可能是精简运行时。"""
    p = _ROOT / name
    if not p.exists():
        pytest.skip(f"{name} 不存在")
    txt = p.read_text(encoding="utf-8")
    assert "pick_python.py" in txt, f"{name} 未使用解释器选择器"
    # 业务脚本必须用选出的解释器调用，而非裸 python
    assert re.search(r'"!PY!"\s+code\\', txt), f"{name} 未用 !PY! 调用业务脚本"


def test_pick_python_exists_and_is_readonly():
    """选择器只探测不安装，不改环境变量。"""
    p = _ROOT / "code" / "pick_python.py"
    assert p.exists()
    src = p.read_text(encoding="utf-8")
    tree = ast.parse(src)
    # 不得有安装/写入动作
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
            assert n.func.attr not in ("write_text", "write_bytes", "unlink", "rmtree"), \
                "选择器不应写文件"
    assert "pip install" not in src.replace("python -m pip install", "")  # 仅提示文案可含
    assert "OPTION_PYTHON" in src, "应支持显式指定解释器"


def test_pick_python_finds_working_interpreter():
    """实际运行选择器，必须能返回一个可 import pandas 的路径。"""
    import subprocess
    import sys
    p = _ROOT / "code" / "pick_python.py"
    r = subprocess.run([sys.executable, str(p)], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=180)
    assert r.returncode == 0, "选择器未能找到可用解释器"
    py = (r.stdout or "").strip()
    assert py and Path(py).exists(), f"返回路径无效: {py!r}"
    chk = subprocess.run([py, "-c", "import pandas, numpy, pyarrow"],
                         capture_output=True, timeout=120)
    assert chk.returncode == 0, "选出的解释器缺依赖"


def test_backfill_bat_has_dryrun_option():
    """必须提供不写数据的计划模式，便于用户先验证。"""
    p = _ROOT / "一键补跑.bat"
    if not p.exists():
        pytest.skip("入口不存在")
    txt = p.read_text(encoding="utf-8")
    assert "--dry-run" in txt
    assert "D" in txt and "Y" in txt and "N" in txt