"""P5 箱体识别与评分卡回归测试（N1/N2/E7/E8，2026-12-01）。

覆盖：
- N1 03.compute_box_features：20天门槛、置信分级、三条件判定、
  连续天数、完结箱体寿命中位数、空表/缺列降级；
- E7 07.prepare 自算 momentum_decay（features_history 无此列时不再空跑）；
- N2 07.score_box_amp / score_box_life 命中判定；
- E8 07.run 的 cumulative 复用 _dims、detail_margin/detail_box_* sheet 写出。

全部用合成数据与 tmp_path，不触碰真实业务数据。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


# ---------------------------------------------------------------------------
# 合成数据工具
# ---------------------------------------------------------------------------

def _dates(n, start="2026-01-01"):
    return pd.date_range(start, periods=n).strftime("%Y-%m-%d").tolist()


def _osc_history(n, code="510300", amp=3.0, period=16, base=100.0):
    """正弦震荡序列：窄幅、无净趋势、上下沿反复测试 → 满足箱体三条件。"""
    close = base + amp * np.sin(np.arange(n) * 2 * np.pi / period)
    return pd.DataFrame({"code": code, "date": _dates(n), "close": close})


def _box_df(n=40, code="510300", band=6.0, life=np.nan, state="箱体"):
    """直接构造带 box 列的评分输入（不依赖 03，隔离测试 07 打分逻辑）。"""
    close = 100 + 3 * np.sin(np.arange(n) * 2 * np.pi / 16)
    df = pd.DataFrame({
        "code": code, "date": _dates(n), "close": close,
        "ret5": np.full(n, 1.5), "ret20": np.full(n, 2.0),
        "box_state": [state] * n,
        "box_band_pct": np.full(n, band),
        "box_life_pred": np.full(n, life),
    })
    return df


# ---------------------------------------------------------------------------
# N1：03.compute_box_features
# ---------------------------------------------------------------------------

def test_box_insufficient_under_20_days(script_loader):
    m = script_loader("03_spot_features.py")
    hist = _osc_history(15)
    out = m.compute_box_features(hist, ["510300"], "2026-01-15")
    assert out.loc[0, "box_state"] == "样本不足"
    assert out.loc[0, "box_conf"] == "样本不足"
    for c in ("box_band_pct", "box_days", "box_amp_pred", "box_life_pred"):
        assert pd.isna(out.loc[0, c])


def test_box_empty_and_missing_close(script_loader):
    m = script_loader("03_spot_features.py")
    out = m.compute_box_features(pd.DataFrame(), ["510300"], "2026-01-15")
    assert out.loc[0, "box_state"] == "样本不足"
    hist = _osc_history(30).drop(columns=["close"])
    out2 = m.compute_box_features(hist, ["510300"], "2026-01-30")
    assert out2.loc[0, "box_state"] == "样本不足"


def test_box_cold_start_conf_20_to_59(script_loader):
    m = script_loader("03_spot_features.py")
    hist = _osc_history(30)
    out = m.compute_box_features(hist, ["510300"], "2026-01-30")
    assert out.loc[0, "box_conf"] == "低(冷启动)"
    assert out.loc[0, "box_state"] == "箱体"


def test_box_normal_conf_at_60(script_loader):
    m = script_loader("03_spot_features.py")
    hist = _osc_history(70)
    out = m.compute_box_features(hist, ["510300"], "2026-03-11")
    assert out.loc[0, "box_conf"] == "正常"
    assert out.loc[0, "box_state"] == "箱体"
    assert out.loc[0, "box_band_pct"] > 0
    assert out.loc[0, "box_amp_pred"] == out.loc[0, "box_band_pct"]
    # 正弦在极值拐点处 20 日净涨幅会暂时超 0.4×band，streak 随之重置，
    # 故末日连续天数不必≥20；只要求当日确为箱体（streak≥1）。
    assert out.loc[0, "box_days"] >= 1


def test_box_trend_not_box(script_loader):
    """单边趋势：净涨幅远超 0.4×band → 非箱体，box_days=0，amp=NaN。"""
    m = script_loader("03_spot_features.py")
    n = 70
    close = 100 * (1.01 ** np.arange(n))  # 每日+1%，20日净涨约22%
    hist = pd.DataFrame({"code": "510300", "date": _dates(n), "close": close})
    out = m.compute_box_features(hist, ["510300"], "2026-03-11")
    assert out.loc[0, "box_state"] == "非箱体"
    assert out.loc[0, "box_days"] == 0
    assert pd.isna(out.loc[0, "box_amp_pred"])


def test_box_life_median_needs_3_completed(script_loader):
    """完结箱体<3段 → life_pred=NaN；≥3段 → 中位数。

    用直接构造的 is_box 序列不便（函数内部算），改以多段震荡+趋势交替
    的真实 close 序列驱动：震荡段满足箱体、趋势段破箱。
    """
    m = script_loader("03_spot_features.py")
    # 构造 4 段震荡（每段30天）夹 3 段趋势（每段25天），共 195 天
    parts = []
    t = 0
    base = 100.0
    for seg in range(4):
        n_osc = 30
        close = base + 3 * np.sin(np.arange(n_osc) * 2 * np.pi / 16)
        parts.append(close)
        base = close[-1]
        if seg < 3:
            n_tr = 25
            tr = base * (1.012 ** np.arange(1, n_tr + 1))
            parts.append(tr)
            base = tr[-1]
    close = np.concatenate(parts)
    n = len(close)
    hist = pd.DataFrame({"code": "510300", "date": _dates(n), "close": close})
    out = m.compute_box_features(hist, ["510300"], "2026-07-14")
    # 末日处于第4段震荡 → 箱体；前面3段震荡均已完结 → life_pred 有值
    assert out.loc[0, "box_state"] == "箱体"
    assert pd.notna(out.loc[0, "box_life_pred"])
    assert out.loc[0, "box_life_pred"] > 0


def test_box_per_code_insufficient(script_loader):
    """全局≥20天但单标的<20天 → 该标的样本不足，其他正常。"""
    m = script_loader("03_spot_features.py")
    h1 = _osc_history(70, code="510300")
    h2 = _osc_history(10, code="510500")
    hist = pd.concat([h1, h2], ignore_index=True)
    out = m.compute_box_features(hist, ["510300", "510500"], "2026-03-11")
    r1 = out[out["code"] == "510300"].iloc[0]
    r2 = out[out["code"] == "510500"].iloc[0]
    assert r1["box_state"] == "箱体" and r1["box_conf"] == "正常"
    assert r2["box_state"] == "样本不足"


# ---------------------------------------------------------------------------
# E7：07.prepare 自算 momentum_decay
# ---------------------------------------------------------------------------

def test_prepare_computes_momentum_decay(script_loader):
    m = script_loader("07_scorecard.py")
    df = _box_df(40).drop(columns=["box_state", "box_band_pct", "box_life_pred"])
    assert "momentum_decay" not in df.columns
    out = m.prepare(df)
    assert "momentum_decay" in out.columns
    # ret5=1.5, ret20=2.0 → 1.5 - 2.0/4 = 1.0
    assert np.allclose(out["momentum_decay"].values, 1.0)
    # 修复空跑：score_momentum 现在能出数
    d = m.score_momentum(out)
    assert len(d) > 0


def test_prepare_momentum_decay_missing_ret_degrades(script_loader):
    m = script_loader("07_scorecard.py")
    df = _box_df(40).drop(columns=["ret5", "ret20", "box_state",
                                   "box_band_pct", "box_life_pred"])
    out = m.prepare(df)
    assert out["momentum_decay"].isna().all()
    assert len(m.score_momentum(out)) == 0


def test_prepare_keeps_existing_momentum_decay(script_loader):
    """已有 momentum_decay 列时不覆盖（尊重上游口径）。"""
    m = script_loader("07_scorecard.py")
    df = _box_df(40).drop(columns=["box_state", "box_band_pct", "box_life_pred"])
    df["momentum_decay"] = 99.0
    out = m.prepare(df)
    assert np.allclose(out["momentum_decay"].values, 99.0)


# ---------------------------------------------------------------------------
# N2：07.score_box_amp / score_box_life
# ---------------------------------------------------------------------------

def test_box_amp_missing_cols_empty(script_loader):
    m = script_loader("07_scorecard.py")
    df = _box_df(40).drop(columns=["box_state", "box_band_pct", "box_life_pred"])
    assert m.score_box_amp(df).empty
    assert m.score_box_life(df).empty


def test_box_amp_hit_within_30pct(script_loader):
    m = script_loader("07_scorecard.py")
    # 正弦 close 未来5日振幅约 2~3%；band=2.5 → 相对误差≤0.3 命中
    df = _box_df(40, band=2.5)
    d = m.score_box_amp(df)
    assert len(d) == 40 - 5
    assert d["hit"].sum() > 0
    # band=6 → 实际振幅~2.5 远小于6 → 不命中
    df2 = _box_df(40, band=6.0)
    d2 = m.score_box_amp(df2)
    assert d2["hit"].sum() < len(d2)


def test_box_amp_skips_non_box(script_loader):
    m = script_loader("07_scorecard.py")
    df = _box_df(40, state="非箱体")
    assert m.score_box_amp(df).empty


def test_box_life_no_pred_still_box_at_T5(script_loader):
    m = script_loader("07_scorecard.py")
    df = _box_df(40, life=np.nan)  # 全程箱体
    d = m.score_box_life(df)
    assert len(d) == 40 - 5
    assert d["hit"].all()  # T+5 仍箱体
    assert (d["expected"] == "still_box_at_T5").all()


def test_box_life_no_pred_breaks(script_loader):
    m = script_loader("07_scorecard.py")
    df = _box_df(40, life=np.nan)
    # 第30天起破箱 → T<25 的 T+5 仍箱体命中，T>=25 不命中
    df.loc[df.index[30:], "box_state"] = "非箱体"
    d = m.score_box_life(df)
    early = d[d["date"] <= df["date"].iloc[24]]
    late = d[d["date"] >= df["date"].iloc[25]]
    assert early["hit"].all()
    assert (~late["hit"]).all()


def test_box_life_with_pred_tolerance(script_loader):
    m = script_loader("07_scorecard.py")
    df = _box_df(40, life=10.0)  # 全程箱体，remain 右删失
    d = m.score_box_life(df)
    assert (d["expected"] == "life_within_tol").all()
    # tol = max(3, 0.3*10) = 3；remain>=7 命中（前段），尾部 remain<7 不命中
    assert d["hit"].sum() > 0
    assert d["hit"].sum() < len(d)
    # 验证 tol 公式：remain=7, pred=10 → |7-10|=3<=3 命中
    row7 = d[d["remain_days"] == 7]
    if len(row7):
        assert row7["hit"].all()


# ---------------------------------------------------------------------------
# E8：07.run 累计复用 _dims + detail sheet（tmp_path 端到端）
# ---------------------------------------------------------------------------

def test_run_e8_cumulative_and_detail_sheets(script_loader, tmp_path):
    m = script_loader("07_scorecard.py")
    feat = tmp_path / "features"
    feat.mkdir()
    out = tmp_path / "scorecard"
    n = 40
    df = _box_df(n, band=2.5, life=np.nan)
    df["direction_tag"] = "偏强"
    df["wall_state"] = "钉区间"
    df["put_wall_oi"] = 90.0
    df["call_wall_oi"] = 110.0
    df["gex_std"] = 1.0
    df["margin_deleverage_5d"] = -0.10  # 触发去杠杆维
    df.to_parquet(feat / "features_history.parquet", index=False)
    rc = m.run(str(feat), str(out), "20260209")
    assert rc == 0
    xlsx = out / "scorecard_20260209.xlsx"
    assert xlsx.exists()
    sheets = pd.ExcelFile(xlsx).sheet_names
    # E8：margin 与 box 两维明细 sheet 必须写出
    assert "detail_margin" in sheets
    assert "detail_box_amp" in sheets
    assert "detail_box_life" in sheets
    # E8：cumulative 必须含 margin（原硬编码五维漏它）
    cum = pd.read_excel(xlsx, sheet_name="cumulative")
    dims = set(cum["dimension"].unique())
    assert "margin_deleverage" in dims
    assert "box_amplitude" in dims
    assert "box_life" in dims
    # summary 同样含条件维
    summ = pd.read_excel(xlsx, sheet_name="summary")
    sdims = set(summ["dimension"].unique())
    assert {"margin_deleverage", "box_amplitude", "box_life"} <= sdims


def test_run_no_box_cols_skips_gracefully(script_loader, tmp_path):
    """无 box/margin 列时 run 不报错，不写对应 detail sheet。"""
    m = script_loader("07_scorecard.py")
    feat = tmp_path / "features"
    feat.mkdir()
    out = tmp_path / "scorecard"
    n = 40
    close = 100 + 3 * np.sin(np.arange(n) * 2 * np.pi / 16)
    df = pd.DataFrame({
        "code": "510300", "date": _dates(n), "close": close,
        "ret5": np.full(n, 1.5), "ret20": np.full(n, 2.0),
        "direction_tag": "偏强",
    })
    df.to_parquet(feat / "features_history.parquet", index=False)
    rc = m.run(str(feat), str(out), "20260209")
    assert rc == 0
    sheets = pd.ExcelFile(out / "scorecard_20260209.xlsx").sheet_names
    assert "detail_box_amp" not in sheets
    assert "detail_margin" not in sheets
    # E7：momentum_decay 自算后动量维应出数
    summ = pd.read_excel(out / "scorecard_20260209.xlsx", sheet_name="summary")
    mom = summ[summ["dimension"] == "momentum_decay"]
    assert len(mom) == 1 and mom.iloc[0]["n"] > 0