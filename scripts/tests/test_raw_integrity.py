"""common/raw_integrity.py 测试：通达信未算完数据门禁。

实测背景（2026-11-23）：17:18 导出 IV 全 `--`、Gamma 全 0；17:48 重导全算完。
门禁须：占位/全零→阻断；正常（含深虚部分零）→放行；备注行不算合约。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from common import raw_integrity as ri


def _write_tsv(path: Path, rows: list[str]) -> None:
    header = "代码\t名称\t隐含波动率%\tGamma\t总量"
    path.write_text("\n".join([header] + rows), encoding="gbk")


def test_iv_placeholder_blocks(tmp_path):
    p = tmp_path / "上海股票期权20261123.xls"
    _write_tsv(p, ["10001\t购12月3000\t--\t0.0000\t100",
                   "10002\t沽12月2800\t25.3\t1.2\t50"])
    probs = ri.check_option_file(p)
    assert probs and "占位符" in probs[0]


def test_all_gamma_zero_blocks(tmp_path):
    p = tmp_path / "上海股票期权20261123.xls"
    _write_tsv(p, ["10001\t购12月3000\t25.3\t0.0000\t100",
                   "10002\t沽12月2800\t30.1\t0.0000\t50"])
    probs = ri.check_option_file(p)
    assert probs and "Gamma" in probs[0]


def test_complete_file_passes_with_partial_zeros(tmp_path):
    """深虚合约 Gamma 为 0 属真实值，部分零不误伤。"""
    p = tmp_path / "上海股票期权20261120.xls"
    _write_tsv(p, ["10001\t购12月3000\t25.3\t2.0849\t100",
                   "10002\t沽12月2800\t30.1\t0.0000\t0",
                   "#数据来源:通达信\t\t--\t--\t"])
    assert ri.check_option_file(p) == []


def test_footer_note_row_ignored(tmp_path):
    p = tmp_path / "深圳股票期权20261123.xls"
    _write_tsv(p, ["10001\t购12月3000\t25.3\t1.5\t100",
                   "#数据来源:通达信\t\t--\t--\t"])
    assert ri.check_option_file(p) == []


def test_empty_file_blocks(tmp_path):
    p = tmp_path / "上海股票期权20261123.xls"
    _write_tsv(p, ["#数据来源:通达信\t\t--\t--\t"])
    probs = ri.check_option_file(p)
    assert probs and "没有任何合约" in probs[0]


def test_unparseable_blocks(tmp_path):
    p = tmp_path / "上海股票期权20261123.xls"
    p.write_bytes(b"\x00\x01\x02\xff\xfe")
    probs = ri.check_option_file(p)
    assert probs and "无法" in probs[0]


def test_check_raw_date_missing_files_blocks(tmp_path):
    """v0.2.0（2026-11-30 用户明确要求）：沪深任一期权文件缺失即阻断。

    旧行为「缺文件放行（00校验负责）」已废弃——只拿一个交易所的文件
    计算会把单边市场误当全市场（静默数据缺失）。本测试锁定新行为。
    """
    ok, probs = ri.check_raw_date(tmp_path, "20261123")
    assert not ok and probs
    assert any("上海股票期权" in p for p in probs)
    assert any("深圳股票期权" in p for p in probs)


def test_check_raw_date_one_exchange_missing_blocks(tmp_path):
    """只缺一个交易所也要阻断，并说清缺哪个。"""
    _write_tsv(tmp_path / "上海股票期权20261123.xls",
               ["10001\t购12月3000\t25.3\t1.5\t100"])
    ok, probs = ri.check_raw_date(tmp_path, "20261123")
    assert not ok and len(probs) == 1
    assert "深圳股票期权" in probs[0]


def test_check_raw_date_both_present_complete_passes(tmp_path):
    """沪深齐全且内容算完 → 放行；现货观察池缺失只提示不阻断。"""
    for prefix in ("上海股票期权", "深圳股票期权"):
        _write_tsv(tmp_path / f"{prefix}20261123.xls",
                   ["10001\t购12月3000\t25.3\t1.5\t100"])
    ok, probs = ri.check_raw_date(tmp_path, "20261123")
    assert ok and probs == []
    infos = ri.missing_optional(tmp_path, "20261123")
    assert infos and "现货观察池" in infos[0]


def test_check_raw_date_blocks_bad_file(tmp_path):
    _write_tsv(tmp_path / "上海股票期权20261123.xls",
               ["10001\t购12月3000\t--\t0.0000\t100"])
    ok, probs = ri.check_raw_date(tmp_path, "20261123")
    assert not ok and probs


def test_block_message_has_reason_and_remedy():
    lines = ri.format_block_message("20261123", ["x: IV占位"])
    t = "\n".join(lines)
    assert "停止" in t and "通达信" in t and "重新导出" in t


def test_real_raw_current_passes():
    """当前 raw（11-23 已重导算完）须放行；历史完整日也放行。"""
    root = Path(__file__).resolve().parent.parent
    raw = root / "data" / "raw"
    if not raw.exists():
        pytest.skip("raw 目录不存在")
    for d in ("20261120", "20261123"):
        ok, probs = ri.check_raw_date(raw, d)
        assert ok, f"{d} 应放行: {probs}"