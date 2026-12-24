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


# ---------- E10 执行顺序：证据脚本先于消费方 ----------

def test_run_all_evidence_before_consumers(script_loader, tmp_path, monkeypatch):
    """06v 必须先于 06r/06_report；其余脚本保持字典序。"""
    mod = script_loader("run_all.py")
    names = ["00_validate.py", "02_compute_indicators.py", "03_spot_features.py",
             "04_percentile.py", "05_validate_leadlag.py", "05b_structure_validation.py",
             "06_report.py", "06b_b2b_report.py", "06r_interpret_report.py",
             "06v_causal_check.py", "07_scorecard.py"]
    for n in names:
        (tmp_path / n).write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr(mod, "SCRIPT_DIR", tmp_path)
    got = [p.name for p in mod.discover_scripts(set())]
    assert got.index("06v_causal_check.py") < got.index("06r_interpret_report.py")
    assert got.index("06v_causal_check.py") < got.index("06_report.py")
    assert got == ["06v_causal_check.py",
                   "00_validate.py", "02_compute_indicators.py", "03_spot_features.py",
                   "04_percentile.py", "05_validate_leadlag.py", "05b_structure_validation.py",
                   "06_report.py", "06b_b2b_report.py", "06r_interpret_report.py",
                   "07_scorecard.py"]
    # skip 仍生效
    got2 = [p.name for p in mod.discover_scripts({"06"})]
    assert "06v_causal_check.py" not in got2
    assert "06_report.py" not in got2 and "06r_interpret_report.py" not in got2


def test_run_all_and_backfill_order_aligned(script_loader):
    """一键流程与全量补跑的相对顺序必须一致（06v 先于全部消费方）。"""
    ra = script_loader("run_all.py")
    rb = script_loader("run_backfill.py")
    order = rb.SCRIPT_ORDER
    for consumer in ("06_report.py", "06b_b2b_report.py", "06r_interpret_report.py"):
        assert order.index("06v_causal_check.py") < order.index(consumer)
    assert "06v_causal_check.py" in ra.EVIDENCE_SCRIPTS


# ---------- E10/E14：因果结果日期校验 + 文案数值数据化 ----------

import json

_REAL_ROOT = Path(__file__).resolve().parents[1]


def _latest_causal():
    """读最新 causal json，返回 (data_date, by_id)。

    测试用它算期望值，与被测代码同源——数据变化时自动跟随，不再把某个
    时点的数值写死（写死时点数值＝定时炸弹，见 124/136 号体检教训）。
    """
    cand = sorted((_REAL_ROOT / "data" / "validation").glob("causal_check_*.json"))
    if not cand:
        return None, {}
    d = json.loads(cand[-1].read_text(encoding="utf-8"))
    by = {r.get("id"): r for r in d.get("results", [])}
    return str(d.get("data_date", "")).replace("-", ""), by


def _pin_root(monkeypatch, mod, root):
    """固定被测模块的项目根与运行日期属性，隔离环境与其他用例。"""
    monkeypatch.delenv("OPTION_PROJECT_ROOT", raising=False)
    monkeypatch.setattr(mod, "PROJECT_ROOT", root)
    monkeypatch.setattr(mod.get_causal_payload, "_current_date", None,
                        raising=False)


def _write_causal(tmp_path, date_str, results=None):
    d = tmp_path / "data" / "validation"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"causal_check_{date_str}.json"
    p.write_text(json.dumps({"version": "t", "data_date": date_str,
                             "n_days": 16, "n_codes": 22,
                             "results": results if results is not None else []},
                            ensure_ascii=False), encoding="utf-8")
    return p


def test_get_causal_payload_date_check(script_loader, tmp_path, monkeypatch):
    """E10：最新结果与报告日期不符→(None, path)；相符→正常返回。"""
    mod = script_loader("06r_interpret_report.py")
    _pin_root(monkeypatch, mod, tmp_path)
    p = _write_causal(tmp_path, "20261129")
    payload, path = mod.get_causal_payload("20261130")
    assert payload is None and path == p
    payload, path = mod.get_causal_payload("20261129")
    assert isinstance(payload, dict) and path == p
    # run() 经函数属性传日期，同样生效（连字符写法兼容）
    monkeypatch.setattr(mod.get_causal_payload, "_current_date", "2026-11-30")
    payload, _ = mod.get_causal_payload()
    assert payload is None
    monkeypatch.setattr(mod.get_causal_payload, "_current_date", "20261129")
    payload, _ = mod.get_causal_payload()
    assert isinstance(payload, dict)


def test_get_causal_payload_no_files(script_loader, tmp_path, monkeypatch):
    mod = script_loader("06r_interpret_report.py")
    _pin_root(monkeypatch, mod, tmp_path)
    assert mod.get_causal_payload("20261130") == (None, None)


def test_build_causal_section_stale_marked_not_ready(script_loader, tmp_path,
                                                     monkeypatch):
    """E10：隔日结果不得渲染旧结论表，须标「未就绪」。"""
    mod = script_loader("06r_interpret_report.py")
    _pin_root(monkeypatch, mod, tmp_path)
    _write_causal(tmp_path, "20261129",
                  results=[{"id": "C1", "claim": "测试", "verdict": "无法判定"}])
    monkeypatch.setattr(mod.get_causal_payload, "_current_date", "20261130")
    text = "\n".join(mod.build_causal_section())
    assert "未就绪" in text and "causal_check_20261129.json" in text
    assert "| C1 " not in text
    # 当日结果→正常渲染表格
    _write_causal(tmp_path, "20261130",
                  results=[{"id": "C1", "claim": "测试", "verdict": "无法判定"}])
    text = "\n".join(mod.build_causal_section())
    assert "| C1 " in text and "未就绪" not in text


def test_verdict_a_callwall_live_numbers(script_loader, monkeypatch):
    """E14：破CallWall+正GEX 的样本需求/现有样本读 06v 当日 C1。

    2026-12-24 改为同源对账：原断言写死 48.35/30/5 与「历史5次，可验证0次」，
    那是 15 个交易日时的时点数值；数据补到 33 日后必然全变，属定时炸弹而非回归。
    现由测试自己读最新 causal json 算期望串，锁的是「渲染必须反映当日数据」这一契约。
    """
    dd, by = _latest_causal()
    if not by:
        pytest.skip("无 causal_check 结果文件")
    c1 = by.get("C1")
    assert c1 is not None and c1.get("n_needed") is not None
    mod = script_loader("06r_interpret_report.py")
    _pin_root(monkeypatch, mod, _REAL_ROOT)
    r = pd.Series({"near_wall_state": "破CallWall", "near_gex": 9e9,
                   "dist_call_pct": -1.49})
    verdict, ev = mod._verdict_a(r, {}, ([], []))
    # 样本需求/现有样本须与 json 同源
    assert f"{float(c1['n_needed']):.0f}" in verdict
    assert (f"当前{int(c1.get('n1') or 0)}/{int(c1.get('n2') or 0)}" in verdict)
    assert "尚未被证实" in verdict
    # 证据计数须与 C4/C5 同源（见 _evidence_breakwall）
    rs = [x for x in (by.get("C4"), by.get("C5")) if x]
    n_hist = max(int(x.get("n1") or 0) for x in rs)
    n_ver = sum(1 for x in rs if x.get("effect") is not None)
    assert f"历史{n_hist}次，可验证{n_ver}次" in ev


def test_verdict_a_putwall_live_effect(script_loader, monkeypatch):
    """E14：破PutWall 效应值读当日 C3。

    2026-12-24 改为同源对账：原写死 +0.23%/n=11（15 日时点值），33 日后必变。
    方向措辞按 C3 effect 符号分支，测试随 json 同源计算。
    """
    dd, by = _latest_causal()
    c3 = by.get("C3")
    if not c3 or c3.get("effect") is None:
        pytest.skip("C3 效应值未就绪，无同源基准可对账")
    eff = float(c3["effect"])
    n1 = int(c3.get("n1") or 0)
    mod = script_loader("06r_interpret_report.py")
    _pin_root(monkeypatch, mod, _REAL_ROOT)
    r = pd.Series({"near_wall_state": "破PutWall", "near_gex": -1e9})
    verdict, ev = mod._verdict_a(r, {}, ([], []))
    # 措辞分支须与 effect 符号一致
    if eff > 0:
        assert "方向相反" in verdict and "高" in verdict
    else:
        assert "方向与教科书一致" in verdict and "低" in verdict
    assert f"{abs(eff) * 100:.2f}%" in verdict
    assert f"n={n1}" in ev


def test_verdict_a_putwall_not_ready_fallback(script_loader, tmp_path,
                                              monkeypatch):
    """结果未就绪时不编数值，只写状态（保留「方向相反」历史措辞）。"""
    mod = script_loader("06r_interpret_report.py")
    _pin_root(monkeypatch, mod, tmp_path)
    r = pd.Series({"near_wall_state": "破PutWall", "near_gex": -1e9})
    verdict, ev = mod._verdict_a(r, {}, ([], []))
    assert "未就绪" in verdict and "方向相反" in verdict
    # 未就绪分支不得出现任何同源效应数值
    _, by = _latest_causal()
    c3 = by.get("C3")
    if c3 and c3.get("effect") is not None:
        assert f"{abs(float(c3['effect'])) * 100:.2f}%" not in verdict
    assert "未就绪" in ev


def test_evidence_breakwall_from_data(script_loader, monkeypatch):
    """破墙证据计数与最新 C4/C5 同源（原写死「历史5次，可验证0次」）。"""
    dd, by = _latest_causal()
    rs = [x for x in (by.get("C4"), by.get("C5")) if x]
    if not rs:
        pytest.skip("C4/C5 结果未就绪")
    mod = script_loader("06r_interpret_report.py")
    _pin_root(monkeypatch, mod, _REAL_ROOT)
    n_hist = max(int(x.get("n1") or 0) for x in rs)
    n_ver = sum(1 for x in rs if x.get("effect") is not None)
    assert mod._evidence_breakwall() == f"历史{n_hist}次，可验证{n_ver}次"


def test_appendix_rows_from_data(script_loader, monkeypatch):
    """E14：证据强度总表三行与当日 C3/C4/C5 同源，不写死历史数字。

    2026-12-24 改：原写死 11/55、+0.23%、5/0（15 日时点值）；且
    build_appendix 的 sample_max 形参原被写死为 15，现由测试传入同源天数。
    """
    dd, by = _latest_causal()
    if not by:
        pytest.skip("无 causal_check 结果文件")
    mod = script_loader("06r_interpret_report.py")
    _pin_root(monkeypatch, mod, _REAL_ROOT)

    def _exp(r):
        """复刻 build_appendix._row 的三列输出。"""
        if not r:
            return "—", "—", "**未验证**"
        n1 = int(r.get("n1") or 0)
        eff = r.get("effect")
        if eff is None:
            return str(n1), "0", "**未验证**（待数据）"
        return str(n1), str(int(r.get("n") or 0)), None  # 状态列随 C3 特判

    c3, c4, c5 = by.get("C3"), by.get("C4"), by.get("C5")
    h4, v4, _ = _exp(c4)
    h5, v5, _ = _exp(c5)
    h3, v3, _ = _exp(c3)
    text = "\n".join(mod.build_appendix(None, {}, 23, 23, 33))
    assert f"| 破PutWall（下方失守） | {h3} | {v3} |" in text
    assert f"| 破CallWall + 正GEX（不宜追高） | {h4} | {v4} |" in text
    assert f"| 破CallWall + 负GEX（可顺势） | {h5} | {v5} |" in text
    if c3 and c3.get("effect") is not None:
        assert f"{float(c3['effect']) * 100:+.2f}%" in text
        assert f"n={h3}" in text
    else:
        assert "**未验证**（待数据）" in text
    # 表头样本天数须与传入的 sample_max 同源
    assert "**33 个交易日**样本" in text


def test_report_load_causal_stats_real(script_loader, monkeypatch):
    """E14：06_report 术语表数字来源＝**最新**因果结果，错日期返回 None。

    2026-12-24 改：原写死日期 "20261130" 与 48.35/30/5 等 15 日时点数值。
    _load_causal_stats 取 glob 后最新文件并做日期校验，故须传 json 自身的
    data_date 才能命中；断言值全部与 json 同源。
    """
    dd, by = _latest_causal()
    if not dd or not by:
        pytest.skip("无 causal_check 结果文件")
    c1, c3, c4, c10 = by.get("C1"), by.get("C3"), by.get("C4"), by.get("C10")
    if not (c1 and c3 and c4 and c10):
        pytest.skip("C1/C3/C4/C10 未齐，_load_causal_stats 按设计返回 None")
    mod = script_loader("06_report.py")
    monkeypatch.delenv("OPTION_PROJECT_ROOT", raising=False)
    monkeypatch.setattr(mod, "PROJECT_ROOT", _REAL_ROOT)
    cs = mod._load_causal_stats(dd)
    assert cs is not None
    assert abs(cs["c1_need"] - float(c1["n_needed"])) < 1e-9
    assert cs["c1_n1"] == int(c1.get("n1") or 0)
    assert cs["c1_n2"] == int(c1.get("n2") or 0)
    assert abs(cs["c3_effect"] - float(c3["effect"])) < 1e-12
    assert cs["c3_n1"] == int(c3.get("n1") or 0)
    assert cs["c4_n1"] == int(c4.get("n1") or 0)
    assert abs(cs["c10_r"] - float(c10["effect"])) < 1e-12
    assert cs["c10_n"] == int(c10.get("n") or 0)
    # note 里的两个分组均值须被正则解析出来（同源）
    if c1.get("note"):
        mm = __import__("re").search(
            r"([+-]?\d+\.\d+)\s*vs\s*([+-]?\d+\.\d+)", str(c1["note"]))
        if mm:
            assert cs["c1_means"] == (float(mm.group(1)), float(mm.group(2)))
    # 日期不符必须返回 None（不拿旧日期数字冒充当日）
    assert mod._load_causal_stats("20990101") is None


def test_report_glossary_lines_dynamic(script_loader, monkeypatch):
    """术语速查表 6 行与最新因果结果同源；未就绪时退回不带数值的保守文案。"""
    dd, by = _latest_causal()
    c1, c3, c4, c10 = by.get("C1"), by.get("C3"), by.get("C4"), by.get("C10")
    if not (dd and c1 and c3 and c4 and c10):
        pytest.skip("C1/C3/C4/C10 未齐，无同源基准可对账")
    mod = script_loader("06_report.py")
    monkeypatch.delenv("OPTION_PROJECT_ROOT", raising=False)
    monkeypatch.setattr(mod, "PROJECT_ROOT", _REAL_ROOT)
    cs = mod._load_causal_stats(dd)
    assert cs is not None
    lines = mod._causal_glossary_lines(cs)
    assert len(lines) == 6
    text = "\n".join(lines)
    # 样本需求/现有样本：与 C1 同源
    assert f"需每组{float(c1['n_needed']):.0f}样本" in text
    assert f"现有{cs['c1_n2']}" in text
    assert f"仅{cs['c1_n2']}个" in text
    # 两个分组均值（若 note 可解析）
    if cs["c1_means"]:
        m_pos, m_neg = cs["c1_means"]
        assert f"{m_pos:.4f} vs 负GEX {m_neg:.4f}" in text
    # 破PutWall 效应值与 n：与 C3 同源
    eff3 = float(c3["effect"])
    if eff3 > 0:
        assert f"高{eff3 * 100:.2f}%" in text
    else:
        assert f"低{abs(eff3) * 100:.2f}%" in text
    assert f"n={cs['c3_n1']}" in text
    # 破CallWall 样本数：与 C4 同源
    assert f"仅{cs['c4_n1']}例" in text
    # 动量衰减相关系数：与 C10 同源
    assert f"r={float(c10['effect']):.2f}（n={cs['c10_n']}）" in text
    # 未就绪 fallback：六行、不带任何同源数值、保留状态词
    fb = mod._causal_glossary_lines(None)
    assert len(fb) == 6
    fb_text = "\n".join(fb)
    assert "未验证" in fb_text and "未就绪" in fb_text
    assert f"{eff3 * 100:.2f}%" not in fb_text
    assert f"r={float(c10['effect']):.2f}" not in fb_text