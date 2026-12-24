"""体检项「B区验证链路可运行」的回归测试 + pairs 列名缺陷锁定。

背景（2026-11-29 用户要求）：
05 的 B区 H1-H4 与提前量扫描原先只有合成数据的单测覆盖。
若它在真实数据上崩溃，单测仍全绿、体检也只显示「测试通过」，
这条验证链路其实已断却无人知晓。故新增体检项。

本文件锁住两件事：
1. 该体检项必须存在、且能在真实数据上跑通
2. strict_lag_verdict 必须能识别 lag_scan 真实输出的 `pairs` 列
   （此前只认 `n` 列，导致 n_pairs 恒为 0、样本门槛永不达标）
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[1]
_TESTS = _ROOT / "tests"


def _load_05():
    p = _ROOT / "code" / "05_validate_leadlag.py"
    if str(_ROOT / "code") not in sys.path:
        sys.path.insert(0, str(_ROOT / "code"))
    spec = importlib.util.spec_from_file_location("_t_05b", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t_05b"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_verify_script_registered_in_checks():
    """体检项清单必须包含 B区验证链路。"""
    src = (_ROOT / "code" / "run_checks.py").read_text(encoding="utf-8")
    assert "verify_b_proxy_pipeline.py" in src, "未注册 B区验证链路体检项"
    assert "B区验证链路" in src


def test_verify_script_exists():
    """体检项引用的脚本必须真实存在，否则体检会记为文件缺失。"""
    assert (_TESTS / "verify_b_proxy_pipeline.py").exists()


def test_verify_script_runs():
    """该体检脚本须能在真实数据上跑通（退出码0）。"""
    r = subprocess.run(
        [sys.executable, str(_TESTS / "verify_b_proxy_pipeline.py")],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(_ROOT),
    )
    assert r.returncode == 0, f"体检脚本失败:\n{r.stdout[-2000:]}\n{r.stderr[-1000:]}"
    assert "总体:" in r.stdout


def test_pairs_column_from_lag_scan_is_honored():
    """strict_lag_verdict 必须认 `pairs` 列（lag_scan 的真实输出列名）。

    缺陷背景：原实现只读 `n` 列，而 lag_scan 聚合出的是 `pairs`，
    导致 n_pairs 恒为 0 → 「样本≥30配对」永远为假 → 永远判不出通过。
    """
    m = _load_05()
    # 构造一个 lag_scan 风格的聚合表：只有 pairs，没有 n
    rows = []
    for code in ("A", "B", "C", "D", "E"):
        for lag in range(3):
            rows.append({"feature": "f", "target": "t", "lag": lag, "code": code,
                         "rho": 0.9 if lag == 1 else 0.05, "p": 0.01, "n": 60})
    det = pd.DataFrame(rows)
    agg = det.groupby("lag").agg(
        n_codes=("rho", "count"), rho_median=("rho", "median"),
        rho_mean=("rho", "mean"), p_median=("p", "median"),
        pairs=("n", "sum")).reset_index()
    agg["feature"] = "f"
    agg["target"] = "t"
    assert "pairs" in agg.columns and "n" not in agg.columns

    v = m.strict_lag_verdict(agg, n_days=100, det_raw=det)
    assert not v.empty
    # n_pairs 不应为 0
    assert int(v.iloc[0]["n_pairs"]) > 0, "未从 pairs 列读到配对数"
    # 明显领先的构造样本应判通过
    assert bool(v.iloc[0]["pass"]), f"构造样本未判通过: {v.iloc[0]['status']}"


def test_pairs_column_fallback_to_n():
    """手搓聚合表只有 `n` 列时也要兼容。"""
    m = _load_05()
    rows = []
    for code in ("A", "B", "C", "D", "E"):
        for lag in range(3):
            rows.append({"feature": "f", "target": "t", "lag": lag, "code": code,
                         "rho": 0.9 if lag == 1 else 0.05, "p": 0.01})
    det = pd.DataFrame(rows)
    agg = det.groupby("lag").agg(
        n_codes=("rho", "count"), rho_median=("rho", "median"),
        rho_mean=("rho", "mean"), p_median=("p", "median"),
        n=("rho", "count")).reset_index()
    agg["feature"] = "f"
    agg["target"] = "t"
    v = m.strict_lag_verdict(agg, n_days=100, det_raw=det)
    assert not v.empty
    assert int(v.iloc[0]["n_pairs"]) > 0


def test_n_codes_not_hardcoded_to_one():
    """n_codes 应取聚合表的真实标的数，而不是恒为1。

    缺陷背景：原实现 `int(len(sub))`，sub 是按 lag 分组后的子表，
    长度恒为 1，导致输出的 n_codes 永远是 1。
    """
    m = _load_05()
    rows = []
    for code in ("A", "B", "C", "D", "E"):
        for lag in range(3):
            rows.append({"feature": "f", "target": "t", "lag": lag, "code": code,
                         "rho": 0.5, "p": 0.01, "n": 20})
    det = pd.DataFrame(rows)
    agg = det.groupby("lag").agg(
        n_codes=("rho", "count"), rho_median=("rho", "median"),
        rho_mean=("rho", "mean"), p_median=("p", "median"),
        pairs=("n", "sum")).reset_index()
    agg["feature"] = "f"
    agg["target"] = "t"
    v = m.strict_lag_verdict(agg, n_days=100, det_raw=det)
    assert int(v.iloc[0]["n_codes"]) == 5, \
        f"n_codes 应为5（5个标的），实得 {v.iloc[0]['n_codes']}"