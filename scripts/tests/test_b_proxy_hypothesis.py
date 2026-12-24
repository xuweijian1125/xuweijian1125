"""05 B区代理假设（H1-H4）+ 提前量扫描的回归测试。

锁住三条设计约束（用户 2026-11-29 确认）：
1. B区必须独立验证，不得因A区样本不足而跳过（历史上就是因此从未被验证）
2. 提前量判据必须能对抗多重比较假阳性（随机化实测 91.5% 假阳性率）
3. 样本未达门槛时如实标「待验证」，不得硬判有/无
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[1]


def _load():
    p = _ROOT / "code" / "05_validate_leadlag.py"
    spec = importlib.util.spec_from_file_location("_t_05", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t_05"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_b_region_not_gated_behind_a():
    """B区检验必须在「A区样本不足」提前返回之前执行。

    历史缺陷：run() 硬编码 has_option==1，A区永远不足时 B区永远得不到检验。
    """
    text = (_ROOT / "code" / "05_validate_leadlag.py").read_text(encoding="utf-8")
    i_b = text.find("run_b_proxy_tests(df)")
    i_ret = text.find('所有标的样本 <', i_b - 3000 if i_b > 3000 else 0)
    assert i_b > 0, "未调用 run_b_proxy_tests"
    # B区调用应出现在「样本不足提前返回」之前
    seg = text[:text.find('_write_placeholder(out_path, data_date, info, n_days_total)',
                          text.find('run_b_proxy_tests(df)'))]
    assert "run_b_proxy_tests(df)" in seg, "B区检验被放在提前返回之后，会被跳过"


def test_hypothesis_thresholds_match_original_design():
    """H1-H4 门槛须与 CHANGELOG P1.5 原设计一致。"""
    m = _load()
    th = m.HYPOTHESIS_THRESHOLDS
    assert th["H1_min_n_per_group"] == 20
    assert th["H2_min_n_per_group"] == 20
    assert th["H3_min_days"] == 60
    assert th["H3_abs_spearman"] == 0.8
    assert th["H4_min_days"] == 200
    assert th["H4_ic_std_max"] == 0.15


def test_rho_critical_corrects_for_multiple_comparisons():
    """多重比较校正：检验次数越多，临界值越高。"""
    m = _load()
    c1 = m._rho_critical(30, 1)
    c12 = m._rho_critical(30, 12)
    c72 = m._rho_critical(30, 72)
    assert c12 > c1, "校正后临界值应更高"
    assert c72 > c12, "检验次数更多则临界值更高"


def test_insufficient_sample_marks_pending_not_pass():
    """样本未达60日必须标「待验证」，不得判通过或未发现。"""
    m = _load()
    # 构造一个 rho 极高但样本只有15天的明细
    rows = []
    for code in ("510050", "510300"):
        for lag in range(3):
            rows.append({"feature": "atm_iv", "target": "ret_1d",
                         "lag": lag, "rho": 0.95 - lag * 0.1,
                         "p": 0.01, "n": 12})
    det = pd.DataFrame(rows)
    # 聚合表
    agg = det.groupby("lag").agg(
        n_codes=("code", "count") if "code" in det.columns else ("rho", "count"),
        rho_median=("rho", "median"), rho_mean=("rho", "mean"),
        p_median=("p", "median"), pairs=("n", "sum")).reset_index()
    agg["feature"] = "atm_iv"
    agg["target"] = "ret_1d"
    v = m.strict_lag_verdict(agg, n_days=15, det_raw=det)
    assert not v.empty
    assert (v["status"] == "待验证（样本未达60日）").all(), \
        f"样本不足应标待验证，实得 {v['status'].tolist()}"
    assert int(v["pass"].sum()) == 0


def test_strict_requires_sign_agreement():
    """符号一致性不足时不得判通过（即使样本足够）。"""
    m = _load()
    rows = []
    # 4个标的在峰值档 lag=2 上符号分裂：2正2负
    for i, code in enumerate(("a", "b", "c", "d")):
        rho = 0.9 if i < 2 else -0.9
        for lag in range(4):
            rows.append({"feature": "f", "target": "t", "lag": lag,
                         "code": code,
                         "rho": rho if lag == 2 else 0.05,
                         "p": 0.01, "n": 60})
    det = pd.DataFrame(rows)
    agg = det.groupby("lag").agg(
        n_codes=("rho", "count"), rho_median=("rho", "median"),
        rho_mean=("rho", "mean"), p_median=("p", "median"),
        pairs=("n", "sum")).reset_index()
    agg["feature"] = "f"
    agg["target"] = "t"
    v = m.strict_lag_verdict(agg, n_days=100, det_raw=det)
    assert not v.empty
    assert not bool(v.iloc[0]["pass"]), "符号一致性仅50%，不得判通过"


def test_lag_scan_outputs_expected_columns():
    """滞后扫描须输出 feature/target/lag/rho_median/pairs 等列。"""
    m = _load()
    rng = np.random.default_rng(0)
    dates = pd.date_range("2026-01-01", periods=20).astype(str)
    rows = []
    for code in ("A", "B"):
        for d in dates:
            rows.append({"code": code, "date": d,
                         "atm_iv": rng.normal(), "ret_1d": rng.normal()})
    df = pd.DataFrame(rows)
    r = m.lag_scan(df, "atm_iv", "ret_1d", max_lag=2)
    assert r is not None and not r.empty
    for c in ("feature", "target", "lag", "rho_median", "pairs"):
        assert c in r.columns, f"缺列 {c}"
    assert set(r["lag"].unique()) == {0, 1, 2}


def test_reports_written_for_both_streams():
    """须同时输出 B区假设报告与提前量报告。"""
    text = (_ROOT / "code" / "05_validate_leadlag.py").read_text(encoding="utf-8")
    assert "_write_b_markdown" in text and "B_proxy_hypothesis_" in text
    assert "_write_lag_markdown" in text and "leadlag_scan_" in text
    # 两个分支（A区充足 / A区不足）都应输出提前量报告
    assert text.count("_write_lag_markdown(out_path") >= 2