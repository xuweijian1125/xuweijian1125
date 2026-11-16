"""两融缺失提醒的回归测试。

用户要求：自动下载万一因不可抗因素失败，一键启动时必须被告知。
锁住的关键行为：
- 真缺失必须告警，且说清影响与补救办法
- 深市正常延迟不得报成故障（否则告警疲劳，真故障被淹没）
- 周末不得误报
- 按数据日期判断，不是按今天
- 空表（文件在但过小）同样算缺失
- 提醒只读不阻断，检查本身出错也不能搞崩主流程
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_CODE = _ROOT / "code"

BIG = b"x" * 60000
SMALL = b"x" * 3600


def _mc():
    p = _CODE / "common" / "margin_check.py"
    if not p.exists():
        pytest.skip("缺少 margin_check.py")
    spec = importlib.util.spec_from_file_location("_t_mchk", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t_mchk"] = mod
    spec.loader.exec_module(mod)
    return mod


def _check(files, date="20261113"):
    """在临时目录造场景。20261113 是周五（交易日）。"""
    import tempfile
    m = _mc()
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        for fn, content in files.items():
            (d / fn).write_bytes(content)
        return m, m.check_margin_data(date, d)


def test_both_present_no_warning():
    m, res = _check({"沪市两融_20261113.xls": BIG,
                     "深市两融_20261113.xlsx": BIG})
    assert res["status"] == "ok"
    assert m.format_margin_warning(res) == [], "齐全时不该打扰用户"


def test_szse_lag_is_not_failure():
    """深市晚一天披露属正常，必须是 lag 而非 missing。"""
    m, res = _check({"沪市两融_20261113.xls": BIG})
    assert res["status"] == "lag"
    txt = "\n".join(m.format_margin_warning(res))
    assert "警告" not in txt, "正常延迟不得报警告"
    assert "晚一天" in txt


def test_sse_missing_is_warned():
    """沪市缺失是真故障，必须告警并给补救办法。"""
    m, res = _check({"深市两融_20261113.xlsx": BIG})
    assert res["status"] == "missing"
    txt = "\n".join(m.format_margin_warning(res))
    assert "警告" in txt
    assert "fetch_margin.py" in txt, "须告诉用户怎么补"
    assert "不影响" in txt, "须说清影响范围"


def test_empty_file_counts_as_missing():
    """交易所空表约3.6KB，文件在但过小仍算缺失。"""
    m, res = _check({"沪市两融_20261113.xls": SMALL,
                     "深市两融_20261113.xlsx": BIG})
    assert res["sse"] == "empty"
    assert res["status"] == "missing"
    assert "过小" in "\n".join(m.format_margin_warning(res))


def test_no_dir_warned():
    m = _mc()
    res = m.check_margin_data("20261113", Path("Z:/不存在的目录xyz"))
    assert res["status"] == "no_dir"
    assert "目录不存在" in "\n".join(m.format_margin_warning(res))


def test_weekend_not_warned_as_failure():
    """20261114 是周六，不得报成下载失败。"""
    m = _mc()
    res = m.check_margin_data("20261114", Path("Z:/不存在xyz"))
    assert res["status"] == "weekend"
    txt = "\n".join(m.format_margin_warning(res))
    assert "周末" in txt
    assert "警告" not in txt


def test_uses_data_date_not_today():
    """今天可能是周末，但跑的是交易日数据，不能误判 weekend。"""
    m, res = _check({"沪市两融_20261113.xls": BIG,
                     "深市两融_20261113.xlsx": BIG}, date="20261113")
    assert res["status"] == "ok"
    assert res["is_weekend"] is False


def test_continuous_gap_reported():
    """连续缺失要提示可能是持续失败，不是偶发。"""
    m, res = _check({"沪市两融_20261106.xls": BIG})
    txt = "\n".join(m.format_margin_warning(res))
    assert "连续缺失" in txt


def test_check_is_readonly(tmp_path):
    """检查不得创建/修改任何文件。"""
    m = _mc()
    d = tmp_path / "margin"
    d.mkdir()
    (d / "沪市两融_20261113.xls").write_bytes(BIG)
    before = {p.name: p.stat().st_mtime_ns for p in d.iterdir()}
    m.check_margin_data("20261113", d)
    after = {p.name: p.stat().st_mtime_ns for p in d.iterdir()}
    assert before == after, "检查必须只读"


def test_run_all_wires_the_check():
    """一键启动必须真的调用检查，不能只写模块不接线。"""
    src = (_CODE / "run_all.py").read_text(encoding="utf-8")
    assert "_warn_margin(data_date)" in src, "主流程未调用两融检查"
    assert "from common.margin_check import" in src


def test_run_all_check_does_not_block():
    """检查异常必须被吞掉，不得让主流程崩。"""
    src = (_CODE / "run_all.py").read_text(encoding="utf-8")
    i = src.find("def _warn_margin")
    seg = src[i:i + 1200]
    assert "except Exception" in seg, "缺兜底，检查失败会搞崩启动"
    assert "return 1" not in seg, "提醒不得阻断主流程"