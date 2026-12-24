# -*- coding: utf-8 -*-
"""接线2：指数调样窗口日历标注测试。

2026-06-12 / 2026-12-11 是第二个周五；生效日=其后周一（6/15、12/14），
窗口=生效日起5个交易日（周一至周五近似）。
"""
from __future__ import annotations


def test_second_friday_not_in_window(script_loader):
    mod = script_loader("06_report.py")
    # 第二个周五本身在公告日，生效日是其下一交易日 → 不命中
    assert mod._rebalance_note("510300", "20260612") is None
    assert mod._rebalance_note("510300", "20261211") is None


def test_window_hit_june(script_loader):
    mod = script_loader("06_report.py")
    for d in ("20260615", "20260616", "20260617", "20260618", "20260619"):
        note = mod._rebalance_note("510300", d)
        assert note is not None, d
        assert "沪深300" in note
        assert "仅提示，不改判定" in note


def test_window_hit_december_all_mapped(script_loader):
    mod = script_loader("06_report.py")
    expect = {"510300": "沪深300", "510050": "上证50", "510500": "中证500",
              "588000": "科创50", "159915": "创业板指"}
    for code, name in expect.items():
        note = mod._rebalance_note(code, "20261214")
        assert note is not None, code
        assert name in note


def test_outside_window(script_loader):
    mod = script_loader("06_report.py")
    # 20261130 不在任何调样窗口（阶段6全流程验证同日期）
    assert mod._rebalance_note("510300", "20261130") is None
    # 窗口结束后一天
    assert mod._rebalance_note("510300", "20260622") is None
    assert mod._rebalance_note("510300", "20261221") is None


def test_unmapped_code(script_loader):
    mod = script_loader("06_report.py")
    assert mod._rebalance_note("512880", "20261214") is None
    assert mod._rebalance_note("999999", "20261214") is None
    assert mod._rebalance_note("518880", "20261214") is None


def test_bad_date(script_loader):
    mod = script_loader("06_report.py")
    assert mod._rebalance_note("510300", "") is None
    assert mod._rebalance_note("510300", "not-a-date") is None
