"""接线2（v0.1.1）：指数调样事件记录的回归测试。

锁住四件事：
1. _latest_snapshot 能读旧 latest 表（.xls/.xlsx），读不到返回 None
2. _write_index_events 首次建头、追加不覆盖、三类事件与首次无基线文案
3. main 端到端：归档前留底→diff→写 index_events.md（下载用桩，不联网）
4. dry-run 不写事件文件
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[1]


def _load():
    p = _ROOT / "code" / "fetch_index_weights.py"
    if str(_ROOT / "code") not in sys.path:
        sys.path.insert(0, str(_ROOT / "code"))
    spec = importlib.util.spec_from_file_location("_t_fiw_ev", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t_fiw_ev"] = mod
    spec.loader.exec_module(mod)
    return mod


_CSI_COLS = ["日期Date", "指数代码 Index Code", "指数名称 Index Name",
             "指数英文名称Index Name(Eng)", "成份券代码Constituent Code",
             "成份券名称Constituent Name", "成份券英文名称Constituent Name(Eng)",
             "交易所Exchange", "交易所英文名称Exchange(Eng)", "权重(%)weight"]


def _csi_df(rows):
    return pd.DataFrame([
        ["20261130", "000300", "沪深300", "CSI 300", code,
         name, name, "上海证券交易所", "SSE", w]
        for code, name, w in rows
    ], columns=_CSI_COLS)


def test_latest_snapshot_reads_both_suffixes(tmp_path, monkeypatch):
    m = _load()
    latest = tmp_path / "latest"
    latest.mkdir()
    assert m._latest_snapshot(latest, "000300") is None
    _csi_df([("600000", "浦发银行", 60.0),
             ("600036", "招商银行", 40.0)]).to_excel(
        latest / "000300.xlsx", index=False)
    df = m._latest_snapshot(latest, "000300")
    assert df is not None and len(df) == 2


def test_write_events_creates_header_and_appends(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.setattr(m, "OUT_DIR", tmp_path)
    recs = [("000300", "沪深300", None, None)]
    out = m._write_index_events(recs, "20261201")
    text = out.read_text(encoding="utf-8")
    assert "# 指数调样事件记录" in text
    assert "## 20261201" in text
    assert "首次归档，无对比基线" in text
    # 第二次追加：不覆盖旧内容，且无事件文案正确
    d = {"added": [], "removed": [], "changed": []}
    m._write_index_events([("000016", "上证50", d, None)], "20261202")
    text2 = out.read_text(encoding="utf-8")
    assert "## 20261201" in text2 and "## 20261202" in text2
    assert "无调样事件" in text2


def test_write_events_lists_three_kinds(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.setattr(m, "OUT_DIR", tmp_path)
    d = {"added": [("600999", 1.5)],
         "removed": [("600888", 0.8)],
         "changed": [("600000", 2.0, 2.3, 0.3)]}
    out = m._write_index_events([("000300", "沪深300", d, None)], "20261201")
    text = out.read_text(encoding="utf-8")
    assert "调进 1 只：600999(1.50%)" in text
    assert "调出 1 只：600888(0.80%)" in text
    assert "600000: 2.00% → 2.30%（+0.30pp）" in text
    assert "≥0.05pp" in text


def _run_main_with_stub(m, monkeypatch, tmp_path, df, extra_argv=()):
    """桩替换下载：把 df 写成 tmp 文件（xlsx 内容、.xls 后缀，parse 双引擎可兜底）。"""
    monkeypatch.setattr(m, "OUT_DIR", tmp_path)
    monkeypatch.setattr(m, "MANUAL_DIR", tmp_path / "manual")

    def fake_download(code, dst):
        dst.parent.mkdir(parents=True, exist_ok=True)
        df.to_excel(dst, index=False)
        return True, "stub"

    monkeypatch.setattr(m, "_download", fake_download)
    monkeypatch.setattr(sys, "argv",
                        ["fetch_index_weights.py", "--codes", "000300",
                         *extra_argv])
    return m.main()


def test_main_records_first_archive_then_diff(tmp_path, monkeypatch):
    m = _load()
    df1 = _csi_df([("600000", "浦发银行", 60.0), ("600036", "招商银行", 40.0)])
    assert _run_main_with_stub(m, monkeypatch, tmp_path, df1) == 0
    ev = tmp_path / "index_events.md"
    assert ev.exists(), "首次归档应写事件文件"
    assert "首次归档，无对比基线" in ev.read_text(encoding="utf-8")
    assert (tmp_path / "latest" / "000300.xls").exists()

    # 第二次：调进 600999、调出 600036、600000 权重 +0.3pp
    df2 = _csi_df([("600000", "浦发银行", 60.3), ("600999", "招商证券", 39.7)])
    assert _run_main_with_stub(m, monkeypatch, tmp_path, df2) == 0
    text = ev.read_text(encoding="utf-8")
    assert "调进 1 只：600999" in text
    assert "调出 1 只：600036" in text
    assert "600000: 60.00% → 60.30%（+0.30pp）" in text


def test_main_dry_run_writes_no_events(tmp_path, monkeypatch):
    m = _load()
    df1 = _csi_df([("600000", "浦发银行", 100.0)])
    assert _run_main_with_stub(m, monkeypatch, tmp_path, df1,
                               extra_argv=("--dry-run",)) == 0
    assert not (tmp_path / "index_events.md").exists()
    assert not (tmp_path / "latest" / "000300.xls").exists()


def test_module_info_declares_event_writer():
    m = _load()
    assert "_write_index_events" in m.MODULE_INFO["key_functions"]
    assert "data/index_weights/index_events.md" in m.MODULE_INFO["outputs"]
