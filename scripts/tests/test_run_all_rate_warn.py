"""run_all._warn_rate 测试：启动时利率状态提醒（与两融提醒对称）。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _load_run_all():
    spec = importlib.util.spec_from_file_location(
        "run_all_rate_test", _ROOT / "code" / "run_all.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_verified_rate_ok(monkeypatch, capsys):
    from common import risk_free as rf
    monkeypatch.setattr(rf, "get_rate_state", lambda d, refresh=False: {
        "status": "verified", "rate_used_pct": 1.1753,
        "fetch_class": "ok", "verify_class": "ok"})
    ra = _load_run_all()
    ra._warn_rate("20261120")
    out = capsys.readouterr().out
    assert "[OK]" in out and "真实验证利率" in out and "1.1753" in out


def test_estimated_not_published_is_normal_wait(monkeypatch, capsys):
    from common import risk_free as rf
    monkeypatch.setattr(rf, "get_rate_state", lambda d, refresh=False: {
        "status": "estimated", "rate_used_pct": 0.0,
        "fetch_class": "not_published", "verify_class": "not_published",
        "note": "中债曲线尚未到发布时间"})
    ra = _load_run_all()
    ra._warn_rate("20261123")
    out = capsys.readouterr().out
    assert "系统估算利率" in out and "正常等待" in out and "不阻断" in out


def test_estimated_fail_flags_anomaly(monkeypatch, capsys):
    from common import risk_free as rf
    monkeypatch.setattr(rf, "get_rate_state", lambda d, refresh=False: {
        "status": "estimated", "rate_used_pct": 0.0,
        "fetch_class": "fail", "verify_class": "fail", "note": "接口异常"})
    ra = _load_run_all()
    ra._warn_rate("20261120")
    out = capsys.readouterr().out
    assert "异常" in out and "可信度降低" in out


def test_exception_never_crashes(monkeypatch, capsys):
    from common import risk_free as rf
    def boom(d, refresh=False):
        raise RuntimeError("x")
    monkeypatch.setattr(rf, "get_rate_state", boom)
    ra = _load_run_all()
    ra._warn_rate("20261120")  # 不得抛出
    assert "未能执行" in capsys.readouterr().out