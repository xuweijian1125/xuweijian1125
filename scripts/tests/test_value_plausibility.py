"""数值合理性校验测试（技术债 #8，2026-11-29）。

背景：此前只校验"文件在、格式对、字段非空"，不校验数值本身是否合理。
文件完整性门禁拦不住"字段都在但数值荒谬"（如 IV 全为占位常数、
行权价整列同值、持仓量整列填充）。

原则：只报警告，不修改任何数值——修正数值等于伪造事实。
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest


@pytest.fixture
def base_df():
    return pd.DataFrame({
        "underlying_code": ["510050"] * 30,
        "strike_price": [2.4 + i * 0.05 for i in range(30)],
        "iv": [0.20 + i * 0.001 for i in range(30)],
        "oi": [1000 + i * 37 for i in range(30)],
        "expire_date": (["2026-12-23"] * 10 + ["2027-03-23"] * 10
                        + ["2027-06-23"] * 10),
        "snapshot_time": ["2026-11-24 15:00:00"] * 30,
    })


def _warnings(mod, df):
    res = mod.ValidationResult()
    mod._validate_value_plausibility(df, date(2026, 11, 24), res)
    return res.warnings


def test_normal_data_no_warning(script_loader, base_df):
    """完整正常数据不得误报——这是校验可用性的前提。"""
    mod = script_loader("00_validate.py")
    assert _warnings(mod, base_df) == []


def test_iv_constant_detected(script_loader, base_df):
    mod = script_loader("00_validate.py")
    df = base_df.copy()
    df["iv"] = 0.0001
    w = "\n".join(_warnings(mod, df))
    assert "IV 取值种类过少" in w


def test_iv_too_low_detected(script_loader, base_df):
    mod = script_loader("00_validate.py")
    df = base_df.copy()
    df["iv"] = 0.0005
    w = "\n".join(_warnings(mod, df))
    assert "不应如此低" in w


def test_strike_all_same_detected(script_loader, base_df):
    mod = script_loader("00_validate.py")
    df = base_df.copy()
    df["strike_price"] = 2.5
    w = "\n".join(_warnings(mod, df))
    assert "行权价相同" in w


def test_oi_constant_detected(script_loader, base_df):
    mod = script_loader("00_validate.py")
    df = base_df.copy()
    df["oi"] = 8888
    w = "\n".join(_warnings(mod, df))
    assert "持仓量整列为同一值" in w


def test_expiry_too_many_detected(script_loader, base_df):
    mod = script_loader("00_validate.py")
    df = base_df.copy()
    # 用合法月份构造 13 个不同到期日（超过常规 3~6 个）
    months = [(2026, 12), (2027, 1), (2027, 2), (2027, 3), (2027, 4),
              (2027, 5), (2027, 6), (2027, 7), (2027, 8), (2027, 9),
              (2027, 10), (2027, 11), (2027, 12)]
    exp = ["%d-%02d-23" % ym for ym in months]
    df["expire_date"] = [exp[i % len(exp)] for i in range(30)]
    w = "\n".join(_warnings(mod, df))
    assert "到期月数量异常" in w


def test_snapshot_time_multiple_detected(script_loader, base_df):
    mod = script_loader("00_validate.py")
    df = base_df.copy()
    df["snapshot_time"] = ["2026-11-24 1%d:00:00" % (i % 9) for i in range(30)]
    w = "\n".join(_warnings(mod, df))
    assert "快照时间有" in w


def test_warning_does_not_mutate_data(script_loader, base_df):
    """校验只读：不得修改传入数值（原则：只报不修）。"""
    mod = script_loader("00_validate.py")
    df = base_df.copy()
    df["iv"] = 0.0001
    before = df["iv"].copy()
    _warnings(mod, df)
    assert df["iv"].equals(before), "合理性校验不得修改任何数值"