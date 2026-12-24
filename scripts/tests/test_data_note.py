"""common/data_note.py 测试：对外日报「数据说明」统一口径。"""
from __future__ import annotations

import pytest


@pytest.fixture
def dn(monkeypatch):
    from common import data_note as mod
    return mod


def test_note_has_header_and_principle(dn):
    L = dn.build_data_note("20261120")
    t = "\n".join(L)
    assert "数据说明" in t
    assert "不填充" in t and "不反推" in t


def test_note_real_rate_day(dn, monkeypatch):
    from common import risk_free as rf
    monkeypatch.setattr(rf, "get_rate_state", lambda d, refresh=False: {
        "status": "verified", "rate_used_pct": 1.1753, "fetch_class": "ok"})
    t = "\n".join(dn.build_data_note("20261120"))
    assert "真实验证利率" in t


def test_note_estimated_rate_not_published(dn, monkeypatch):
    from common import risk_free as rf
    monkeypatch.setattr(rf, "get_rate_state", lambda d, refresh=False: {
        "status": "estimated", "rate_used_pct": 0.0, "fetch_class": "not_published"})
    t = "\n".join(dn.build_data_note("20261123"))
    assert "系统估算值" in t
    assert "正常等待" in t


def test_note_margin_not_published_is_normal_wait(dn, monkeypatch):
    from common import margin_check as mc
    monkeypatch.setattr(mc, "check_margin_data", lambda d: {"status": "missing"})
    # 11-23 相对 now(真实当前) 若未过窗口应正常等待；用固定未来now验证逻辑
    import fetch_margin as fm
    from datetime import datetime
    monkeypatch.setattr(fm, "_published_expected", lambda d, now, lag: False)
    t = "\n".join(dn.build_data_note("20261123"))
    assert "正常等待" in t
    assert "需核查" not in t


def test_note_margin_overdue_flags_review(dn, monkeypatch):
    from common import margin_check as mc
    monkeypatch.setattr(mc, "check_margin_data", lambda d: {"status": "missing"})
    import fetch_margin as fm
    monkeypatch.setattr(fm, "_published_expected", lambda d, now, lag: True)
    t = "\n".join(dn.build_data_note("20261120"))
    assert "需核查" in t