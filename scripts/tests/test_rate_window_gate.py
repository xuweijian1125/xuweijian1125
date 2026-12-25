"""批次1-P1 守护测试：利率窗口期自愈（F1）＋体检三态（F2）＋门禁分流（F3）。

锁三处改动的核心不变量，口径全部动态（不写死日期/小时数）：
  F1 common/risk_free._cache_reusable：verified 与「两源齐但校验未过」恒复用；
     源缺失时「未到发布时点复用、已过发布时点失效重取」；get_rate_state 傍晚自愈。
  F2 tests/verify_rate_consistency.main：rf=0 按是否已过发布时点三态分流，
     非 verified 不做数值比对（防 0==0 假通过）。
  F3 code/run_all._rate_gate：verified/not_published 放行，fail/取值异常 阻断。
"""
from __future__ import annotations

import datetime as _dt
import importlib.util
import json
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# 公共：把 risk_free.datetime.now 钉到一个固定时刻，避免写死真实日期
# ---------------------------------------------------------------------------
def _freeze(rf, monkeypatch, when: _dt.datetime):
    """钉住 risk_free.datetime.now 到固定时刻。

    ★必须经 monkeypatch 注册（而非直接赋值），否则共享的 risk_free.datetime
    会被永久冻结并泄漏到后续测试，污染依赖真实 now 的 _publish_expected 等。
    """
    class _FakeDT(_dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return when
    monkeypatch.setattr(rf, "datetime", _FakeDT)


def _load_run_all():
    spec = importlib.util.spec_from_file_location(
        "run_all_gate_test", _ROOT / "code" / "run_all.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def rf(tmp_path, monkeypatch):
    from common import risk_free as mod
    monkeypatch.setattr(mod, "RATE_DIR", tmp_path / "rates")
    return mod


CB = {"tenor": 1.0, "yield_pct": 1.1753, "source": "中债", "url": "u", "date": "2026-11-20"}
SH = {"tenor_key": "1Y", "yield_pct": 1.4377, "source": "货币网", "url": "u", "date": "2026-11-20"}


# ===========================================================================
# F1：缓存自愈判据
# ===========================================================================
def test_cache_reusable_verified_always(rf, monkeypatch):
    """verified 是唯一可采信态，任何时刻都复用缓存（保住既有 test_cache_reused）。"""
    st = {"status": "verified", "chinabond": dict(CB), "shibor": dict(SH)}
    _freeze(rf, monkeypatch, _dt.datetime(2026, 12, 25, 23, 0))
    assert rf._cache_reusable("20261225", st) is True


def test_cache_reusable_both_sources_but_unverified(rf, monkeypatch):
    """两源都取到却非 verified（mismatch）：重取结果相同，复用不白打接口。"""
    st = {"status": "unverified", "chinabond": dict(CB), "shibor": dict(SH)}
    _freeze(rf, monkeypatch, _dt.datetime(2026, 12, 25, 23, 0))
    assert rf._cache_reusable("20261225", st) is True


def test_cache_reusable_estimated_before_publish_keeps(rf, monkeypatch):
    """主源缺 + 当日未到中债发布时点 → 复用（早晨反复跑不重复请求）。"""
    st = {"status": "estimated", "chinabond": None, "shibor": None}
    _freeze(rf, monkeypatch, _dt.datetime(2026, 12, 25, 9, 0))   # 早于 chinabond 17:00
    assert rf._cache_reusable("20261225", st) is True


def test_cache_reusable_estimated_after_publish_expires(rf, monkeypatch):
    """主源缺 + 已过中债发布时点（历史日）→ 失效重取（本批核心：傍晚自愈）。"""
    st = {"status": "estimated", "chinabond": None, "shibor": None}
    _freeze(rf, monkeypatch, _dt.datetime(2026, 12, 25, 18, 0))   # 晚于 chinabond 17:00
    assert rf._cache_reusable("20261120", st) is False  # 历史日必已过点


def test_cache_reusable_verify_source_missing_after_publish_expires(rf, monkeypatch):
    """主源在、验证源缺 + 已过货币网发布时点 → 失效重取。"""
    st = {"status": "unverified", "chinabond": dict(CB), "shibor": None}
    _freeze(rf, monkeypatch, _dt.datetime(2026, 12, 25, 18, 0))   # 晚于 shibor 11:00
    assert rf._cache_reusable("20261120", st) is False


def test_get_rate_state_self_heals_estimated_cache_after_publish(rf, monkeypatch):
    """端到端自愈：缓存是 estimated 且已过发布时点 → get_rate_state 自动重取到 verified。"""
    rf.RATE_DIR.mkdir(parents=True, exist_ok=True)
    d8 = "20261120"
    stale = {"status": "estimated", "chinabond": None, "shibor": None,
             "rate_used_pct": 0.0, "fetch_class": "not_published"}
    (rf.RATE_DIR / f"risk_free_{d8}.json").write_text(
        json.dumps(stale, ensure_ascii=False), encoding="utf-8")
    calls = {"n": 0}

    def _cb(_d):
        calls["n"] += 1
        return dict(CB)
    monkeypatch.setattr(rf, "fetch_chinabond", _cb)
    monkeypatch.setattr(rf, "fetch_shibor", lambda d=None: dict(SH))
    _freeze(rf, monkeypatch, _dt.datetime(2026, 12, 25, 18, 0))   # 已过点

    s = rf.get_rate_state(d8)            # 不传 refresh
    assert calls["n"] == 1, "已过发布时点的 estimated 缓存应触发一次重取"
    assert s["status"] == "verified"


def test_get_rate_state_reuses_estimated_cache_before_publish(rf, monkeypatch):
    """未到发布时点的 estimated 缓存仍复用，不重复请求接口。"""
    rf.RATE_DIR.mkdir(parents=True, exist_ok=True)
    d8 = "20261120"
    stale = {"status": "estimated", "chinabond": None, "shibor": None,
             "rate_used_pct": 0.0, "fetch_class": "not_published"}
    (rf.RATE_DIR / f"risk_free_{d8}.json").write_text(
        json.dumps(stale, ensure_ascii=False), encoding="utf-8")
    calls = {"n": 0}
    monkeypatch.setattr(rf, "fetch_chinabond", lambda d: (calls.__setitem__("n", calls["n"] + 1), None)[1])
    # now 钉到该历史日的清晨（早于 17:00）→ 判为未到发布时点
    _freeze(rf, monkeypatch, _dt.datetime(2026, 11, 20, 6, 0))
    s = rf.get_rate_state(d8)
    assert calls["n"] == 0, "未到发布时点应复用缓存，不打接口"
    assert s["status"] == "estimated"


def test_public_publish_expected_delegates(rf):
    """公开出口 rate_publish_expected 与私有判据行为一致（单一真相源）。"""
    now = _dt.datetime(2026, 12, 25, 18, 0)
    assert rf.rate_publish_expected("20261120", "chinabond", now) is True
    assert rf.rate_publish_expected("20261225", "chinabond",
                                    _dt.datetime(2026, 12, 25, 9, 0)) is False
    # 与私有实现完全一致
    assert (rf.rate_publish_expected("20261120", "shibor", now)
            == rf._rate_publish_expected("20261120", "shibor", now))


# ===========================================================================
# F2：体检脚本三态分流
# ===========================================================================
@pytest.fixture
def vrc(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "vrc_test", _ROOT / "tests" / "verify_rate_consistency.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "IND_DIR", tmp_path / "ind")
    monkeypatch.setattr(mod, "RATES_DIR", tmp_path / "rates")
    (tmp_path / "ind").mkdir()
    (tmp_path / "rates").mkdir()
    return mod


def _write_ind(vrc, date_iso, rf_used):
    import pandas as pd
    df = pd.DataFrame({"rf_used": [rf_used, rf_used]})
    df.to_parquet(vrc.IND_DIR / f"indicators_{date_iso}.parquet")


def _write_rate(vrc, d_compact, obj):
    (vrc.RATES_DIR / f"risk_free_{d_compact}.json").write_text(
        json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def test_vrc_publish_expected_uses_rule_layer(vrc):
    """体检的 _publish_expected 委托规则层，历史日判已过点。"""
    assert vrc._publish_expected("20261120") is True


def test_vrc_zero_before_publish_is_warn_not_fail(vrc, monkeypatch, capsys):
    """窗口期（未过发布时点）rf=0 → 提示不失败，RC=0。"""
    _write_ind(vrc, "2026-12-25", 0.0)
    _write_rate(vrc, "20261225", {"status": "estimated", "rate_used_pct": 0.0,
                                  "fetch_class": "not_published"})
    monkeypatch.setattr(vrc, "_publish_expected", lambda d: False)
    rc = vrc.main()
    out = capsys.readouterr().out
    assert rc == 0
    assert "窗口期" in out and "总体: 通过" in out


def test_vrc_zero_after_publish_fails(vrc, monkeypatch, capsys):
    """已过发布时点 rf=0 → 真缺失失败，RC=1（原始数据 100% 完整红线）。"""
    _write_ind(vrc, "2026-12-25", 0.0)
    _write_rate(vrc, "20261225", {"status": "estimated", "rate_used_pct": 0.0,
                                  "fetch_class": "fail"})
    monkeypatch.setattr(vrc, "_publish_expected", lambda d: True)
    rc = vrc.main()
    out = capsys.readouterr().out
    assert rc == 1
    assert "总体: 失败" in out


def test_vrc_verified_consistent_passes(vrc, capsys):
    """verified + rf_used 与披露一致 → 通过，RC=0。"""
    _write_ind(vrc, "2026-12-25", 0.010499)
    _write_rate(vrc, "20261225", {"status": "verified", "rate_used_pct": 1.0499})
    rc = vrc.main()
    out = capsys.readouterr().out
    assert rc == 0
    assert "一致" in out and "总体: 通过" in out


def test_vrc_estimated_skips_numeric_compare(vrc, monkeypatch, capsys):
    """非 verified 不做数值比对，杜绝 0==0 假通过；走提示分流。"""
    _write_ind(vrc, "2026-12-25", 0.0)
    # json 的 rate_used_pct 也是 0.0：若仍比对会「假一致」
    _write_rate(vrc, "20261225", {"status": "estimated", "rate_used_pct": 0.0,
                                  "fetch_class": "not_published",
                                  "note": "尚未到发布时间"})
    monkeypatch.setattr(vrc, "_publish_expected", lambda d: False)
    rc = vrc.main()
    out = capsys.readouterr().out
    assert rc == 0
    assert "跳过一致性比对" in out


# ===========================================================================
# F3：一键运行利率门禁
# ===========================================================================
def test_rate_gate_verified_passes(monkeypatch):
    from common import risk_free as rf
    monkeypatch.setattr(rf, "get_rate_state", lambda d, refresh=False: {
        "status": "verified", "rate_used_pct": 1.0499, "fetch_class": "ok"})
    ra = _load_run_all()
    assert ra._rate_gate("20261225") is True


def test_rate_gate_not_published_passes(monkeypatch, capsys):
    from common import risk_free as rf
    monkeypatch.setattr(rf, "get_rate_state", lambda d, refresh=False: {
        "status": "estimated", "rate_used_pct": 0.0, "fetch_class": "not_published"})
    ra = _load_run_all()
    assert ra._rate_gate("20261225") is True
    assert "不阻断" in capsys.readouterr().out


def test_rate_gate_fail_blocks(monkeypatch, capsys):
    from common import risk_free as rf
    monkeypatch.setattr(rf, "get_rate_state", lambda d, refresh=False: {
        "status": "estimated", "rate_used_pct": 0.0, "fetch_class": "fail"})
    ra = _load_run_all()
    assert ra._rate_gate("20261225") is False
    assert "[停止]" in capsys.readouterr().out


def test_rate_gate_exception_blocks(monkeypatch):
    from common import risk_free as rf

    def boom(d, refresh=False):
        raise RuntimeError("x")
    monkeypatch.setattr(rf, "get_rate_state", boom)
    ra = _load_run_all()
    assert ra._rate_gate("20261225") is False


def test_warn_rate_still_returns_none(monkeypatch, capsys):
    """F3 职责分离：_warn_rate 仍是纯提醒（返回 None、吞异常），不受门禁影响。"""
    from common import risk_free as rf
    monkeypatch.setattr(rf, "get_rate_state", lambda d, refresh=False: {
        "status": "verified", "rate_used_pct": 1.1753,
        "fetch_class": "ok", "verify_class": "ok"})
    ra = _load_run_all()
    assert ra._warn_rate("20261120") is None
