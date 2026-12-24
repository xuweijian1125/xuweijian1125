# -*- coding: utf-8 -*-
"""接线3：06_report 形态透传行渲染测试（不参与判定，仅展示）。"""
from __future__ import annotations

import numpy as np
import pandas as pd


def test_shape_normal(script_loader):
    mod = script_loader("06_report.py")
    r = pd.Series({"shape_s": "多头", "shape_m": "震荡", "shape_l": "空头"})
    line = mod._fmt_shape_line(r)
    assert "形态编码：短多头｜中震荡｜长空头" in line
    assert "不参与判定" in line


def test_shape_numeric_codes(script_loader):
    """v0.6.17（字典内置化）：数字编码对照内置字典官方名称渲染。

    官方对照由用户提供 SHAPE_SHORT 官方说明定案（2026-12-01）：
    13=下跌盘整、1=倒V型反转。仍保留"含义以采集源为准"与不参与判定。
    """
    mod = script_loader("06_report.py")
    r = pd.Series({"shape_s": "13", "shape_m": "13", "shape_l": "1"})
    line = mod._fmt_shape_line(r)
    assert "短13(下跌盘整)｜中13(下跌盘整)｜长1(倒V型反转)" in line
    assert "含义以采集源为准" in line
    assert "不参与判定" in line


def test_shape_numeric_out_of_range(script_loader):
    """值域外的数字（如0/15）不猜名称，原样透传。"""
    mod = script_loader("06_report.py")
    r = pd.Series({"shape_s": "15", "shape_m": "0", "shape_l": "5"})
    line = mod._fmt_shape_line(r)
    assert "短15｜中0｜长5(盘整)" in line


def test_shape_nan_and_empty(script_loader):
    mod = script_loader("06_report.py")
    r = pd.Series({"shape_s": np.nan, "shape_m": "", "shape_l": "nan"})
    line = mod._fmt_shape_line(r)
    assert "短—｜中—｜长—" in line


def test_shape_missing_keys(script_loader):
    """行里完全没有 shape 列（历史数据）也不报错。"""
    mod = script_loader("06_report.py")
    r = pd.Series({"close": 4.0})
    line = mod._fmt_shape_line(r)
    assert "短—｜中—｜长—" in line


def test_shape_none(script_loader):
    mod = script_loader("06_report.py")
    r = pd.Series({"shape_s": None, "shape_m": "None", "shape_l": "上行"})
    line = mod._fmt_shape_line(r)
    assert "短—｜中—｜长上行" in line
