"""一键补跑的规则测试。

锁住用户明确要求的三条：
- 全量、写死顺序、不许跳跃式补跑
- 不管跑过没有一律重算
- 累积表清空前必须归档（否则陈旧残留清不掉、又丢了回滚能力）
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest


def test_script_order_is_full_and_fixed(script_loader):
    """10 个脚本、固定顺序，含 00/02/06b/06r（全部脚本+全部产出）。

    v0.2.76：原清单只到 06b（9个），漏了 06r，
    导致「一键补跑」不出解读报告。现与 run_all 自动发现同序。
    2026-12-24：因果检验能力线整体移除，清单由 11 项减为 10 项。
    """
    mod = script_loader("run_backfill.py")
    assert mod.SCRIPT_ORDER == [
        "00_validate.py",
        "02_compute_indicators.py",
        "03_spot_features.py",
        "04_percentile.py",
        "05_validate_leadlag.py",
        "05b_structure_validation.py",
        "06_report.py",
        "06b_b2b_report.py",
        "06r_interpret_report.py",
        "07_scorecard.py",
    ]
    # 日报（06）必须先于解读报告（06r）——06r 经 06 的结构映射取数
    assert mod.SCRIPT_ORDER.index("06_report.py") < \
        mod.SCRIPT_ORDER.index("06r_interpret_report.py")


def test_no_skip_or_partial_switch(script_loader):
    """不得提供跳过/部分补跑开关——用户要求写死全量。"""
    mod = script_loader("run_backfill.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    for forbidden in ("--skip", "--from-date", "--to-date", "--only", "--resume"):
        assert forbidden not in src, f"不应存在部分补跑开关 {forbidden}"
    # 只允许 dry-run 这一个可选参数
    assert src.count("add_argument") == 1
    assert "--dry-run" in src


def test_cumulative_tables_listed(script_loader):
    """两张累积表都必须在清空清单里，否则残留清不掉。"""
    mod = script_loader("run_backfill.py")
    names = {p.name for p in mod.CUMULATIVE_TABLES}
    assert names == {"features_history.parquet", "structure_events_history.parquet"}


def test_dates_detected_ascending_and_dedup(script_loader, tmp_path):
    """日期必须升序去重，且只认现货池不认期权文件。"""
    mod = script_loader("run_backfill.py")
    raw = tmp_path / "raw"
    raw.mkdir()
    for n in ["现货观察池20261113.xls", "现货观察池20261106.xls",
              "现货观察池20261109.xls", "现货观察池20261109.csv",
              "上海股票期权20260101.xls"]:
        (raw / n).write_text("x", encoding="utf-8")
    orig = mod.RAW_DIR
    try:
        mod.RAW_DIR = raw
        got = mod.detect_dates()
    finally:
        mod.RAW_DIR = orig
    assert got == ["20261106", "20261109", "20261113"], got
    assert "20260101" not in got, "期权文件日期不应混入"


def test_backup_before_clear(script_loader, tmp_path):
    """清空前必须归档；且 .bak 一并归档，保证可完整回滚。"""
    mod = script_loader("run_backfill.py")
    root = tmp_path / "proj"
    (root / "data" / "features").mkdir(parents=True)
    (root / "data" / "validation").mkdir(parents=True)
    f1 = root / "data" / "features" / "features_history.parquet"
    f2 = root / "data" / "validation" / "structure_events_history.parquet"
    f1.write_text("hist", encoding="utf-8")
    f2.write_text("events", encoding="utf-8")
    f1b = f1.with_suffix(f1.suffix + ".bak")
    f1b.write_text("hist_bak", encoding="utf-8")

    orig_root, orig_bk = mod.PROJECT_ROOT, mod.BACKUP_ROOT
    try:
        mod.PROJECT_ROOT = root
        mod.BACKUP_ROOT = root / "backups"
        bk = mod.backup_and_clear_cumulative("t1", dry_run=False)
    finally:
        mod.PROJECT_ROOT, mod.BACKUP_ROOT = orig_root, orig_bk

    assert not f1.exists() and not f2.exists(), "应已清空"
    assert not f1b.exists(), ".bak 也应清掉，否则下次 upsert 会读到旧基线"
    assert (bk / "features_history.parquet").read_text(encoding="utf-8") == "hist"
    assert (bk / "structure_events_history.parquet").read_text(encoding="utf-8") == "events"
    assert (bk / "features_history.parquet.bak").read_text(encoding="utf-8") == "hist_bak"


def test_dry_run_writes_nothing(script_loader, tmp_path):
    """dry-run 不得动任何数据。"""
    mod = script_loader("run_backfill.py")
    root = tmp_path / "proj"
    (root / "data" / "features").mkdir(parents=True)
    f1 = root / "data" / "features" / "features_history.parquet"
    f1.write_text("keep", encoding="utf-8")
    orig_root, orig_bk = mod.PROJECT_ROOT, mod.BACKUP_ROOT
    try:
        mod.PROJECT_ROOT = root
        mod.BACKUP_ROOT = root / "backups"
        mod.backup_and_clear_cumulative("dry", dry_run=True)
    finally:
        mod.PROJECT_ROOT, mod.BACKUP_ROOT = orig_root, orig_bk
    assert f1.exists() and f1.read_text(encoding="utf-8") == "keep"
    assert not (root / "backups").exists()


def test_missing_table_is_skipped_not_crash(script_loader, tmp_path):
    """累积表不存在时应跳过而非报错（首次运行场景）。"""
    mod = script_loader("run_backfill.py")
    root = tmp_path / "proj"
    root.mkdir()
    orig_root, orig_bk = mod.PROJECT_ROOT, mod.BACKUP_ROOT
    try:
        mod.PROJECT_ROOT = root
        mod.BACKUP_ROOT = root / "backups"
        bk = mod.backup_and_clear_cumulative("t2", dry_run=False)
    finally:
        mod.PROJECT_ROOT, mod.BACKUP_ROOT = orig_root, orig_bk
    assert bk.exists()


def test_code_dir_follows_current_release(script_loader):
    """代码目录须与一键运行同源（读 releases/current.txt）。"""
    mod = script_loader("run_backfill.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    assert "current.txt" in src
    d = mod._resolve_code_dir()
    assert d.is_dir()
    for s in mod.SCRIPT_ORDER:
        assert (d / s).exists(), f"运行版本缺少 {s}"


def test_fail_fast_no_continue_on_error(script_loader):
    """失败必须立即 return，不得跳过该日继续。"""
    mod = script_loader("run_backfill.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    assert "return 2" in src, "失败应返回非零"
    # 失败分支里不得出现 continue
    idx = src.find("[中断]")
    seg = src[idx:idx + 900]
    assert "continue" not in seg, "失败后不得继续往后跑"


def test_prepare_data_dry_run_no_fetch(script_loader, monkeypatch, capsys):
    """dry-run 数据准备只打印计划，不得真正抓两融/利率。"""
    mod = script_loader("run_backfill.py")
    import fetch_margin as fm
    called = []
    monkeypatch.setattr(fm, "fetch_one", lambda d, now=None: called.append(d))
    mod.prepare_data(mod._resolve_code_dir(), ["20261120"], dry_run=True)
    assert called == [], "dry-run 不应触发抓取"
    assert "dry-run" in capsys.readouterr().out


def test_prepare_data_fetches_margin_and_rates(script_loader, monkeypatch, capsys):
    """实际执行须逐日抓两融+利率，且真失败不抛异常（诚实降级）。"""
    mod = script_loader("run_backfill.py")
    import fetch_margin as fm
    from common import risk_free as rf
    mdays, rdays = [], []
    monkeypatch.setattr(fm, "fetch_one",
                        lambda d, now=None: (mdays.append(d.strftime("%Y%m%d")),
                                             {"date": d.strftime("%Y%m%d"),
                                              "sse": "ok: 1B", "szse": "ok: 1B"})[1])
    monkeypatch.setattr(rf, "get_rate_state",
                        lambda d8, refresh=False: (rdays.append(d8),
                                                   {"status": "verified",
                                                    "fetch_class": "ok"})[1])
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    mod.prepare_data(mod._resolve_code_dir(), ["20261119", "20261120"], dry_run=False)
    assert mdays == ["20261119", "20261120"]
    assert rdays == ["20261119", "20261120"]
    out = capsys.readouterr().out
    assert "两融" in out and "利率" in out