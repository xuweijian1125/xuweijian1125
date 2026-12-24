"""common/risk_free.py 与待开发开关进度判断测试（全部离线，不打真实接口）。

核心：三态口径正确、交叉验证用量级而非相等、失败降级不阻断、
      死开关只判进度永不开启。
"""
from __future__ import annotations

import json

import pytest


@pytest.fixture
def rf(tmp_path, monkeypatch):
    from common import risk_free as mod
    monkeypatch.setattr(mod, "RATE_DIR", tmp_path / "rates")
    return mod


CB = {"tenor": 1.0, "yield_pct": 1.1753, "source": "中债", "url": "u", "date": "2026-11-20"}
SH = {"tenor_key": "1Y", "yield_pct": 1.4377, "source": "货币网", "url": "u", "date": "2026-11-20"}


def test_verified_when_both_ok(rf, monkeypatch):
    monkeypatch.setattr(rf, "fetch_chinabond", lambda d: dict(CB))
    monkeypatch.setattr(rf, "fetch_shibor", lambda d=None: dict(SH))
    s = rf.get_rate_state("20261120", refresh=True)
    assert s["status"] == "verified"
    assert abs(s["rate_used_pct"] - 1.1753) < 1e-9


def test_estimated_when_fetch_fails(rf, monkeypatch):
    monkeypatch.setattr(rf, "fetch_chinabond", lambda d: None)
    s = rf.get_rate_state("20261120", refresh=True)
    assert s["status"] == "estimated"
    assert s["chinabond"] is None


def test_unverified_when_verify_source_missing(rf, monkeypatch):
    monkeypatch.setattr(rf, "fetch_chinabond", lambda d: dict(CB))
    monkeypatch.setattr(rf, "fetch_shibor", lambda d=None: None)
    s = rf.get_rate_state("20261120", refresh=True)
    assert s["status"] == "unverified"
    assert s["rate_used_pct"] == CB["yield_pct"]   # 取到了但未采信


def test_unverified_when_spread_too_large(rf):
    v = rf.cross_validate(CB, {**SH, "yield_pct": 5.0})
    assert v["passed"] is False


def test_unverified_when_shibor_below_treasury(rf):
    v = rf.cross_validate(CB, {**SH, "yield_pct": 0.5})
    assert v["passed"] is False


def test_unverified_when_absurd_treasury(rf):
    v = rf.cross_validate({**CB, "yield_pct": 99.0}, SH)
    assert v["passed"] is False


def test_validation_not_equality(rf):
    """Shibor 天然高于国债，验证不得要求相等。"""
    v = rf.cross_validate(CB, SH)
    assert v["passed"] is True
    assert v["spread_pp"] > 0


def test_note_contains_sources_and_status(rf, monkeypatch):
    monkeypatch.setattr(rf, "fetch_chinabond", lambda d: dict(CB))
    monkeypatch.setattr(rf, "fetch_shibor", lambda d=None: dict(SH))
    note = "\n".join(rf.format_rate_note(rf.get_rate_state("20261120", refresh=True)))
    for must in ("利率口径说明", "中债", "货币网", "交叉验证", "1.1753"):
        assert must in note


def test_cache_reused(rf, monkeypatch):
    calls = {"n": 0}
    def _cb(d):
        calls["n"] += 1
        return dict(CB)
    monkeypatch.setattr(rf, "fetch_chinabond", _cb)
    monkeypatch.setattr(rf, "fetch_shibor", lambda d=None: dict(SH))
    rf.get_rate_state("20261120", refresh=True)
    rf.get_rate_state("20261120")          # 应命中缓存
    assert calls["n"] == 1


def test_never_modifies_pricing_config(rf, monkeypatch):
    """只读标注：绝不改 pricing.risk_free_rate。"""
    from common.config import load_settings
    before = load_settings().get("pricing", {}).get("risk_free_rate")
    monkeypatch.setattr(rf, "fetch_chinabond", lambda d: dict(CB))
    monkeypatch.setattr(rf, "fetch_shibor", lambda d=None: dict(SH))
    rf.get_rate_state("20261120", refresh=True)
    after = load_settings().get("pricing", {}).get("risk_free_rate")
    assert before == after


# ---------------------------------------------------------------------------
# 待开发开关：只判进度，永不开启
# ---------------------------------------------------------------------------
def test_pending_switches_not_ready_now():
    from common.switch_autopilot import check_pending_switches
    items = check_pending_switches("20261120")
    assert len(items) == 2
    keys = {x["key"] for x in items}
    assert keys == {"display.use_direction_v2", "scorecard.use_gex_std_v2"}
    for x in items:
        assert x["ready"] is False        # 当前实现未落地
        assert x["next_step"]             # 必须给出下一步建议


def test_pending_never_enables_switches(tmp_path, monkeypatch):
    """即便探测达标，也不得改动配置里的开关值。"""
    from common import switch_autopilot as sa
    (tmp_path / "config").mkdir()
    import shutil
    shutil.copyfile(sa.PROJECT_ROOT / "config" / "settings.json",
                    tmp_path / "config" / "settings.json")
    monkeypatch.setattr(sa, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(sa, "CONFIG_FILE", tmp_path / "config" / "settings.json")
    monkeypatch.setattr(sa, "NOTICE_DIR", tmp_path / "notice")
    monkeypatch.setattr(sa, "LATEST_NOTICE", tmp_path / "n.md")
    # 强制两个待开发项都"达标"
    monkeypatch.setattr(sa, "check_pending_switches", lambda d=None: [
        {"key": "display.use_direction_v2", "name": "方向v2", "ready": True,
         "scope": "s", "progress": "p", "next_step": "n", "current_behavior": "c"},
    ])
    sa.run_autopilot("20261120")
    cfg = json.loads(sa.CONFIG_FILE.read_text(encoding="utf-8"))
    assert not cfg.get("display", {}).get("use_direction_v2", False)
    assert (tmp_path / "最新待开发开关提示.md").exists()


# ---------------------------------------------------------------------------
# 披露窗口分类：未披露 vs 真失败（所有自动抓取的硬规范）
# ---------------------------------------------------------------------------
def test_rate_fetch_class_before_publish_is_not_published(rf):
    from datetime import datetime
    now = datetime(2026, 11, 23, 9, 30)
    # 中债当日傍晚发布、Shibor当日11:00发布，早9:30抓不到=未披露
    assert rf._fetch_class(False, "20261123", "chinabond", now) == "not_published"
    assert rf._fetch_class(False, "20261123", "shibor", now) == "not_published"


def test_rate_fetch_class_after_publish_missing_is_fail(rf):
    from datetime import datetime
    now = datetime(2026, 11, 23, 9, 30)
    # 历史日已过发布时间仍缺=真失败
    assert rf._fetch_class(False, "20261120", "chinabond", now) == "fail"
    # Shibor 当日11:30后仍缺=真失败
    assert rf._fetch_class(False, "20261123", "shibor",
                           datetime(2026, 11, 23, 11, 30)) == "fail"


def test_rate_fetch_class_got_is_ok(rf):
    from datetime import datetime
    assert rf._fetch_class(True, "20261120", "chinabond",
                           datetime(2026, 11, 23, 9, 30)) == "ok"


def test_rate_state_has_fetch_and_verify_class(rf, monkeypatch):
    monkeypatch.setattr(rf, "fetch_chinabond", lambda d: None)
    s = rf.get_rate_state("20261123", refresh=True)
    assert "fetch_class" in s and "verify_class" in s