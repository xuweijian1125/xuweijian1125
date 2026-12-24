"""common/switch_autopilot.py 测试：开关自动治理 + 告知通报。

核心：达条件自动开启、必出通报、可回退、幂等、死开关永不自动开。
所有测试在 tmp_path 沙箱进行，绝不触碰真实配置。
"""
from __future__ import annotations

import json
import shutil

import pandas as pd
import pytest


@pytest.fixture
def sa(tmp_path, monkeypatch):
    from common import switch_autopilot as mod
    (tmp_path / "config").mkdir()
    (tmp_path / "data" / "features").mkdir(parents=True)
    real = mod.PROJECT_ROOT / "config" / "settings.json"
    shutil.copyfile(real, tmp_path / "config" / "settings.json")
    monkeypatch.setattr(mod, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(mod, "CONFIG_FILE", tmp_path / "config" / "settings.json")
    monkeypatch.setattr(mod, "NOTICE_DIR", tmp_path / "reports" / "notice")
    monkeypatch.setattr(mod, "LATEST_NOTICE", tmp_path / "最新开关变更通报.md")
    return mod


def _make_pct(sa, n_valid, date="20270301"):
    feat = sa.PROJECT_ROOT / "data" / "features"
    pd.DataFrame({
        "code": [f"5100{i:02d}" for i in range(max(n_valid, 1))],
        "margin_deleverage_5d_pct": [5.0 + i for i in range(n_valid)] + [None] * max(0, 1 - n_valid),
    }).to_parquet(feat / f"features_pct_{date}.parquet", index=False)


def test_no_change_when_below_gate(sa):
    _make_pct(sa, 3)
    assert sa.run_autopilot("20270301") == []
    cfg = json.loads(sa.CONFIG_FILE.read_text(encoding="utf-8"))
    assert not cfg.get("mechanism", {}).get("deleverage_use_percentile", False)


def test_percentile_never_auto_enabled_even_when_gate_met(sa):
    """真实性原则（2026-11-23）：分位达标也永不自动开启。

    稀有小概率事件如实记录，不为凑信号换口径；判定保留固定绝对锚。
    """
    _make_pct(sa, 12)
    ch = sa.run_autopilot("20270301")
    assert ch == []                      # 无任何自动变更
    cfg = json.loads(sa.CONFIG_FILE.read_text(encoding="utf-8"))
    assert not cfg.get("mechanism", {}).get("deleverage_use_percentile", False)


def test_no_change_means_no_notice_no_backup(sa):
    _make_pct(sa, 12)
    sa.run_autopilot("20270301")
    assert not sa.LATEST_NOTICE.exists()          # 无变更不通报
    assert not sa.CONFIG_FILE.with_suffix(".json.bak").exists()


def test_idempotent(sa):
    _make_pct(sa, 12)
    assert sa.run_autopilot("20270301") == []
    assert sa.run_autopilot("20270301") == []


def test_dry_run_does_not_modify(sa):
    _make_pct(sa, 12)
    ch = sa.run_autopilot("20270301", dry_run=True)
    assert ch == []
    cfg = json.loads(sa.CONFIG_FILE.read_text(encoding="utf-8"))
    assert not cfg.get("mechanism", {}).get("deleverage_use_percentile", False)


def test_missing_pct_file_no_change(sa):
    assert sa.run_autopilot("20270301") == []


def test_dead_switches_never_auto_enabled(sa):
    """死开关必须永远排除在自动化之外。"""
    _make_pct(sa, 12)
    sa.run_autopilot("20270301")
    cfg = json.loads(sa.CONFIG_FILE.read_text(encoding="utf-8"))
    assert not cfg.get("display", {}).get("use_direction_v2", False)
    assert not cfg.get("scorecard", {}).get("use_gex_std_v2", False)


def test_inventory_covers_all_switches(sa):
    cfg = json.loads(sa.CONFIG_FILE.read_text(encoding="utf-8"))
    keys = {it["key"] for it in sa.inventory(cfg)}
    assert keys == {
        "mechanism.enabled",
        "mechanism.deleverage_use_percentile",
        "display.use_direction_v2",
        "scorecard.use_gex_std_v2",
        "display.term_style",
        "pricing.risk_free_rate",
        "mechanism.deleverage_veto",
    }