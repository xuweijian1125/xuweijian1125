"""P3 数据链修复回归锁（2026-12-01）。

E16 乘数缺失禁止 fillna(1) 顶替（真实乘数=10000，顶替会差约万倍）；
E3  HV 主路径接采集簿 hv_raw（单位%），全0视为未算完，CSV 只补缺不覆盖；
E2  max_pain 认购/认沽损失公式对调修正（手算对照）；
E4  term_near_far 只在同 option_type 内比较近远月 IV。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest


# ---------- E16 乘数阻断 ----------

def _gex_df(mult=10000.0):
    return pd.DataFrame({
        "underlying_code": ["TEST", "TEST"],
        "option_type_norm": ["CALL", "PUT"],
        "spot_price": [4.0, 4.0],
        "strike_price": [4.0, 4.0],
        "iv": [0.25, 0.25],
        "dte": [30 / 365.0, 30 / 365.0],
        "days_to_expiry": [30, 30],
        "oi": [1000.0, 1000.0],
        "contract_multiplier": [mult, mult],
        "expire_date": ["20261231", "20261231"],
    })


def test_gex_multiplier_nan_blocks(script_loader):
    mod = script_loader("02_compute_indicators.py")
    with pytest.raises(ValueError, match="E16"):
        mod._compute_gex(_gex_df(mult=float("nan")))


def test_gex_multiplier_nonpositive_blocks(script_loader):
    mod = script_loader("02_compute_indicators.py")
    with pytest.raises(ValueError, match="E16"):
        mod._compute_gex(_gex_df(mult=0.0))


def test_gex_multiplier_valid_passes(script_loader):
    mod = script_loader("02_compute_indicators.py")
    out = mod._compute_gex(_gex_df())
    assert out["gex_raw"].notna().all()


def _agg_ind(mult=10000.0):
    return pd.DataFrame({
        "underlying_code": ["T"],
        "expire_date": ["20261223"],
        "_expire_date": ["20261223"],
        "option_type_norm": ["CALL"],
        "strike_price": [1.40],
        "spot_price": [1.354],
        "iv": [0.44],
        "oi": [1000.0],
        "gex_raw": [1e6],
        "gex": [1e6],
        "contract_multiplier": [mult],
        "moneyness": [1.40 / 1.354],
    })


def test_aggregate_multiplier_nan_blocks(script_loader):
    mod = script_loader("03_spot_features.py")
    with pytest.raises(ValueError, match="E16"):
        mod.aggregate_option_features(_agg_ind(mult=float("nan")),
                                      pd.DataFrame(), pd.DataFrame())


def test_aggregate_multiplier_valid_gex_std_scale(script_loader):
    """乘数=10000 时 gex_std = gex加权 / (oi*mult*spot)，不得被 fillna(1) 放大万倍。"""
    mod = script_loader("03_spot_features.py")
    f = mod.aggregate_option_features(_agg_ind(), pd.DataFrame(), pd.DataFrame())
    r = f.iloc[0]
    expect = 1e6 / (1000.0 * 10000.0 * 1.354)
    assert abs(r["gex_std"] - expect) < 1e-12


# ---------- E3 hv_raw 主路径 ----------

def _validated_rows(hv_raw_values, codes=None):
    codes = codes or ["510050"] * len(hv_raw_values)
    rows = []
    for i, (u, hv) in enumerate(zip(codes, hv_raw_values)):
        rows.append({
            "contract_code": f"C{i}",
            "underlying_code": u,
            "option_type": "C",
            "strike_price": 4.0,
            "expire_date": "2026-12-23",
            "iv": 0.25,
            "oi": 1000.0,
            "volume": 100.0,
            "contract_multiplier": 10000.0,
            "spot_price": 4.0,
            "hv_raw": hv,
            "data_date": "2026-11-30",
        })
    return pd.DataFrame(rows)


def _run_compute_on(mod, tmp_path, df, hist_close=None):
    vdir = tmp_path / "validated"
    vdir.mkdir()
    df.to_parquet(vdir / "validated_2026-11-30.parquet", index=False)
    odir = tmp_path / "out"
    m = mod.run_compute(vdir, odir, "2026-11-30", hist_close_path=hist_close)
    assert not m.errors, f"run_compute 报错: {m.errors}"
    out = pd.read_parquet(m.output_file)
    return m, out


def test_hv_raw_percent_converted(script_loader, tmp_path):
    """采集簿 hv_raw=11.84（%）→ hv=0.1184，iv_hv_ratio 恢复可算。"""
    mod = script_loader("02_compute_indicators.py")
    m, out = _run_compute_on(mod, tmp_path, _validated_rows(["11.84", "11.84"]))
    assert np.allclose(out["hv"].astype(float), 0.1184)
    assert out["iv_hv_ratio"].notna().all()


def test_hv_raw_all_zero_treated_missing(script_loader, tmp_path):
    """全 0 = 采集端未算完：HV 置缺失并告警，不得当成 0 波动。"""
    mod = script_loader("02_compute_indicators.py")
    m, out = _run_compute_on(mod, tmp_path, _validated_rows(["0", "0"]))
    assert out["hv"].isna().all()
    assert any("全为 0" in w for w in m.warnings)


def test_hv_raw_partial_missing_warns(script_loader, tmp_path):
    mod = script_loader("02_compute_indicators.py")
    df = _validated_rows(["11.84", "0"], codes=["510050", "510300"])
    m, out = _run_compute_on(mod, tmp_path, df)
    a = out[out["underlying_code"] == "510050"]["hv"].astype(float)
    b = out[out["underlying_code"] == "510300"]["hv"]
    assert np.allclose(a, 0.1184)
    assert b.isna().all()
    assert any("510300" in w for w in m.warnings)


def test_hist_close_csv_fills_only_missing(script_loader, tmp_path):
    """CSV 只补 hv_raw 缺失的标的，不覆盖采集簿值。"""
    mod = script_loader("02_compute_indicators.py")
    df = _validated_rows(["11.84", "0"], codes=["510050", "510300"])
    dates = pd.bdate_range("2026-10-01", periods=30)
    rows = []
    for u, base in [("510050", 4.0), ("510300", 5.0)]:
        for i, d in enumerate(dates):
            rows.append({"date": d.strftime("%Y-%m-%d"), "code": u,
                         "close": base * (1 + 0.001 * ((-1) ** i))})
    csv = tmp_path / "hist.csv"
    pd.DataFrame(rows).to_csv(csv, index=False)
    m, out = _run_compute_on(mod, tmp_path, df, hist_close=str(csv))
    a = out[out["underlying_code"] == "510050"]["hv"].astype(float)
    assert np.allclose(a, 0.1184), "采集簿值不得被 CSV 覆盖"
    b = out[out["underlying_code"] == "510300"]["hv"].astype(float)
    assert b.notna().all() and (b > 0).all(), "缺失标的应由 CSV 补上"


# ---------- E2 max_pain 手算对照 ----------

def test_max_pain_hand_computed(script_loader):
    """CALL oi=100@K2、PUT oi=100@K4：
    k=2 时损失=0+200=200；k=4 时损失=200+0=200？不——
    call 损失=max(k−2,0)*100：k=2→0，k=4→200；
    put 损失=max(4−k,0)*100：k=2→200，k=4→0；
    两点并列取先遍历的小值 2。旧公式对调后同样并列，
    故另用非对称持仓区分：CALL oi=100@K2、PUT oi=300@K4：
    k=2→0+600=600；k=4→200+0=200 → 痛点=4（旧公式会选 2）。
    """
    mod = script_loader("03_spot_features.py")
    g = pd.DataFrame({
        "option_type_norm": ["CALL", "PUT"],
        "strike_price": [2.0, 4.0],
        "oi": [100.0, 300.0],
    })
    assert mod._max_pain(g) == 4.0


def test_max_pain_symmetric_tie_takes_lower(script_loader):
    mod = script_loader("03_spot_features.py")
    g = pd.DataFrame({
        "option_type_norm": ["CALL", "PUT"],
        "strike_price": [2.0, 4.0],
        "oi": [100.0, 100.0],
    })
    assert mod._max_pain(g) == 2.0


def test_max_pain_empty_is_nan(script_loader):
    mod = script_loader("03_spot_features.py")
    assert np.isnan(mod._max_pain(pd.DataFrame()))


# ---------- E4 term_near_far 同类型比较 ----------

def _ts_df():
    return pd.DataFrame({
        "underlying_code": ["T"] * 4,
        "option_type": ["CALL", "CALL", "PUT", "PUT"],
        "dte": [10, 40, 10, 40],
        "iv": [0.30, 0.20, 0.50, 0.45],
    })


def test_term_same_type_call_preferred(script_loader):
    """CALL 近远差 0.30−0.20=0.10；旧混类型行为会得 0.30−0.45=−0.15。"""
    mod = script_loader("03_spot_features.py")
    f = mod.aggregate_option_features(_agg_ind(), pd.DataFrame(), _ts_df())
    got = float(f.iloc[0]["term_near_far"])
    assert abs(got - 0.10) < 1e-12
    assert abs(got - (-0.15)) > 1e-6, "不得退回跨类型首尾相减"


def test_term_put_fallback_when_call_single(script_loader):
    mod = script_loader("03_spot_features.py")
    ts = _ts_df()
    ts = ts[~((ts["option_type"] == "CALL") & (ts["dte"] == 40))]
    f = mod.aggregate_option_features(_agg_ind(), pd.DataFrame(), ts)
    assert abs(float(f.iloc[0]["term_near_far"]) - 0.05) < 1e-12


def test_term_legacy_no_type_column(script_loader):
    """旧格式 ts 无 option_type 列时退回旧行为（向后兼容）。"""
    mod = script_loader("03_spot_features.py")
    ts = _ts_df().drop(columns=["option_type"])
    f = mod.aggregate_option_features(_agg_ind(), pd.DataFrame(), ts)
    got = float(f.iloc[0]["term_near_far"])
    assert abs(got - (0.30 - 0.45)) < 1e-12


# ---------- 执行顺序：纯字典序（因果检验层已于 2026-12-24 整体移除） ----------

def test_run_all_discover_is_lexicographic(script_loader, tmp_path, monkeypatch):
    """证据脚本提前逻辑已随因果层移除，执行序恢复纯字典序。"""
    mod = script_loader("run_all.py")
    names = ["00_validate.py", "02_compute_indicators.py", "03_spot_features.py",
             "04_percentile.py", "05_validate_leadlag.py", "05b_structure_validation.py",
             "06_report.py", "06b_b2b_report.py", "06r_interpret_report.py",
             "07_scorecard.py"]
    for n in names:
        (tmp_path / n).write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr(mod, "SCRIPT_DIR", tmp_path)
    got = [p.name for p in mod.discover_scripts(set())]
    assert got == names, f"执行序须为纯字典序，实得 {got}"
    assert got == sorted(got)
    # skip 仍生效
    got2 = [p.name for p in mod.discover_scripts({"06"})]
    assert "06_report.py" not in got2 and "06r_interpret_report.py" not in got2


def test_run_all_and_backfill_order_aligned(script_loader):
    """一键流程与全量补跑的相对顺序必须一致（日报先于其消费方）。"""
    ra = script_loader("run_all.py")
    rb = script_loader("run_backfill.py")
    assert ra.EVIDENCE_SCRIPTS == set(), "证据脚本集合应已清空（因果层移除）"
    order = rb.SCRIPT_ORDER
    # 06r 经 06_report._load_structure_map 取结构映射，故 06 须先于 06r
    assert order.index("06_report.py") < order.index("06r_interpret_report.py")
    # 补跑清单与一键发现的相对次序一致（06 家族三者）
    fam = [x for x in order if x.startswith("06")]
    assert fam == ["06_report.py", "06b_b2b_report.py", "06r_interpret_report.py"]
