"""2026-11-14 日报字段核查修复的回归测试。

把核查报告的九项结论锁进测试，防止被改回旧行为。
每项都对应一个真实观测到的错误现象，不是假想场景。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


# ---------- #1 OI占比少乘100 ----------

def test_pct_ratio_multiplies_by_100(script_loader):
    """0.4755 必须显示 47.6%，不能是 0%。"""
    mod = script_loader("06_report.py")
    assert mod.pct_ratio(0.4755177788) == "47.6%"
    assert mod.pct_ratio(0.0121753804) == "1.2%"


def test_pct_still_for_already_scaled(script_loader):
    """分位列上游已×100，pct() 不得再乘（防全局改 pct 把分位放大100倍）。"""
    mod = script_loader("06_report.py")
    assert mod.pct(75.0) == "75%"
    assert mod.pct(0.0) == "0%"


def test_pct_ratio_handles_nan(script_loader):
    mod = script_loader("06_report.py")
    assert mod.pct_ratio(np.nan) == "—"
    assert mod.pct_ratio(None) == "—"


# ---------- #2 份额零涨幅边界 ----------

@pytest.mark.parametrize("ret5,sc,expect", [
    (0.0, 0.0932, "横盘吸筹"),      # 159516 实例：原先落空成"无显著信号"
    (0.0, -0.0932, "横盘派发"),
    (-0.01, 0.0932, "逆势申购"),
    (2.11, -0.0318, "获利赎回"),     # 588000 实例
    (3.21, 0.0399, "顺势加仓"),      # 515880 实例
    (-1.0, -0.05, "顺势减仓"),
    (0.0, 0.01, "无显著信号"),       # 噪声阈值内仍记噪声
    (0.0, -0.029, "无显著信号"),
])
def test_share_signal_boundary(script_loader, ret5, sc, expect):
    mod = script_loader("04_percentile.py")
    got = mod.share_signal_of({"ret5": ret5, "share_chg_5d": sc})
    assert got == expect, f"ret5={ret5} sc={sc} 期望 {expect}，实际 {got}"


def test_share_signal_nan_is_no_data(script_loader):
    mod = script_loader("04_percentile.py")
    assert mod.share_signal_of({"ret5": np.nan, "share_chg_5d": 0.09}) == "无份额数据"
    assert mod.share_signal_of({"ret5": 1.0, "share_chg_5d": np.nan}) == "无份额数据"


def test_05b_reuses_04_judgement(script_loader):
    """05b 必须与 04 判定完全一致（曾两处各存一份、各自漂移）。"""
    m4 = script_loader("04_percentile.py")
    m5 = script_loader("05b_structure_validation.py")
    for ret5, sc in [(0.0, 0.0932), (0.0, -0.0932), (2.11, -0.0318),
                     (3.21, 0.0399), (-1.0, -0.05), (0.0, 0.01)]:
        row = {"ret5": ret5, "share_chg_5d": sc}
        assert m5._share_signal_shared(row) == m4.share_signal_of(row)


# ---------- #3 远月分桶 ----------

def _four_expiry_df():
    """构造 4 个到期月，持仓分布模拟 588000 真实形态。"""
    rows = []
    spec = [
        ("20261125", 1500000),  # 首月
        ("20261223", 1300000),  # 次月：原口径被丢弃
        ("20270324", 350000),   # 第3月
        ("20270623", 40000),    # 末月：原 far
    ]
    for exp, oi in spec:
        for typ in ("CALL", "PUT"):
            rows.append({
                "underlying_code": "T", "expire_date": exp,
                "_expire_date": exp, "option_type_norm": typ,
                "strike_price": 1.30 if typ == "PUT" else 1.40,
                "spot_price": 1.354, "iv": 0.44, "oi": oi / 2,
                "gex_raw": 1e8 if exp == "20261125" else 1e6,
                "contract_multiplier": 10000.0,
                "moneyness": (1.30 if typ == "PUT" else 1.40) / 1.354,
            })
    return pd.DataFrame(rows)


def test_far_is_second_month_not_last(script_loader):
    """far 必须是次月；末月另存 last_*，一个持仓都不丢。"""
    mod = script_loader("03_spot_features.py")
    b = mod._classify_expiry_bucket(_four_expiry_df())
    got = b.groupby("expiry_bucket")["oi"].sum().to_dict()
    assert got["near"] == 1500000
    assert got["far"] == 1300000, "far 应为次月，不是末月"
    assert got["mid"] == 390000
    assert b["is_last_expiry"].sum() == 2, "末月应被标记（CALL+PUT 两行）"


def test_coverage_and_all_totals(script_loader):
    """近远月覆盖率应约 88%，全到期合计等于总持仓。"""
    mod = script_loader("03_spot_features.py")
    f = mod.aggregate_option_features(_four_expiry_df(), pd.DataFrame(), pd.DataFrame())
    r = f.iloc[0]
    total = 1500000 + 1300000 + 350000 + 40000
    assert r["all_oi"] == total
    assert r["n_expiries"] == 4
    assert abs(r["near_far_oi_coverage"] - (2800000 / total)) < 1e-9
    assert r["last_oi"] == 40000
    assert r["last_expiry_date"] == "20260623" or r["last_expiry_date"] == "20270623"


def test_two_expiry_unchanged(script_loader):
    """只有 2 个到期月时，新旧口径必须一致（向后兼容）。"""
    mod = script_loader("03_spot_features.py")
    df = _four_expiry_df()
    df = df[df["expire_date"].isin(["20261125", "20261223"])].copy()
    b = mod._classify_expiry_bucket(df)
    got = b.groupby("expiry_bucket")["oi"].sum().to_dict()
    assert got == {"near": 1500000, "far": 1300000}


def test_single_expiry_no_far(script_loader):
    mod = script_loader("03_spot_features.py")
    df = _four_expiry_df()
    df = df[df["expire_date"] == "20261125"].copy()
    b = mod._classify_expiry_bucket(df)
    assert set(b["expiry_bucket"].unique()) == {"near"}


# ---------- #4 已破位不报安全垫 ----------

def test_broken_wall_not_called_buffer(script_loader):
    """159915 现价2.442已破PutWall2.50，不得再显示安全垫。"""
    mod = script_loader("06_report.py")
    txt = mod._buffer_text({"buffer": 0.68, "spot": 2.442, "putwall": 2.50})
    assert "已破PutWall" in txt
    assert "安全垫" not in txt.replace("不是安全垫", "")


def test_intact_wall_keeps_buffer(script_loader):
    """未破位时安全垫文案与阈值不变。"""
    mod = script_loader("06_report.py")
    assert "安全垫 8.6%（安全）" == mod._buffer_text(
        {"buffer": 8.6, "spot": 1.354, "putwall": 1.30})
    assert "关注" in mod._buffer_text({"buffer": 3.0, "spot": 4.083, "putwall": 3.90})
    assert "危险" in mod._buffer_text({"buffer": 1.0, "spot": 4.083, "putwall": 3.90})


# ---------- #5 动量语义 ----------

@pytest.mark.parametrize("ret5,ret20,expect_kw,forbid_kw", [
    (2.11, -5.32, "跌速已放缓", "涨势加速"),
    (0.0, -12.42, "跌速已放缓", "涨势加速"),
    (3.21, -19.92, "跌速已放缓", "涨势加速"),
    (-10.0, -5.0, "跌速在加快", "涨势加速"),
    (10.0, 5.0, "涨速在加快", "涨势加速"),
    (1.0, 5.0, "涨速已放缓", "涨势加速"),
])
def test_momentum_phrase_direction(script_loader, ret5, ret20, expect_kw, forbid_kw):
    """动量措辞只描述速度，不得暗示"涨势加速/延续"。

    v0.6.13：历史检验判定「反向」（r=-0.22，动量最强组后续反而更差
    1.82pct，22标的中20个负相关），故删除"涨势加速"类延续暗示。
    """
    mod = script_loader("06_report.py")
    md = ret5 - ret20 / 4
    txt = mod._momentum_phrase(md, ret20, ret5)
    assert expect_kw in txt, f"应含 {expect_kw}，实际 {txt}"
    assert forbid_kw not in txt, f"不应含 {forbid_kw}，实际 {txt}"
    assert "不预示后续方向" in txt, "动量描述须声明不预示方向"


def test_momentum_no_direction_claim(script_loader):
    """动量措辞不得含任何"延续/加速"式方向断言。"""
    mod = script_loader("06_report.py")
    for ret5, ret20 in [(10.0, 5.0), (-10.0, -5.0), (2.11, -5.32), (1.0, 5.0)]:
        txt = mod._momentum_phrase(ret5 - ret20 / 4, ret20, ret5)
        for bad in ("涨势加速", "跌势加速", "趋势延续", "强势延续"):
            assert bad not in txt, f"不得含方向断言 {bad}：{txt}"


def test_momentum_marks_rebound(script_loader):
    mod = script_loader("06_report.py")
    txt = mod._momentum_phrase(2.11 - (-5.32) / 4, -5.32, 2.11)
    assert "反弹" in txt


# ---------- #6 量比改名 ----------

def test_volratio_trend_renamed(script_loader):
    """持续性段必须叫"量比趋势"，不能与头部"量比"同名。"""
    mod = script_loader("06_report.py")
    wc = mod.weather_commentary({
        "volratio": 1.09, "volratio_trend": 1.4119,
        "momentum_decay": 3.44, "ret5": 2.11, "ret20": -5.32,
        "direction_tag": "偏弱(弱)", "chg": -1.96,
    })
    assert "量比趋势" in wc["persist"]
    # v0.2.5 起分母改为前5日(不含今日)，措辞随之更新
    assert "较前5日放量" in wc["persist"]
    assert "量比1.09" in wc["current"]


def test_volratio_trend_mid_band_silent(script_loader):
    """0.8~1.2 之间不输出放量/缩量（515880 实例，属预期）。"""
    mod = script_loader("06_report.py")
    wc = mod.weather_commentary({
        "volratio": 1.04, "volratio_trend": 1.0156,
        "momentum_decay": 8.19, "ret5": 3.21, "ret20": -19.92,
        "direction_tag": "偏弱(弱)", "chg": -5.64,
    })
    assert "放量" not in wc["persist"]
    assert "缩量" not in wc["persist"]


# ---------- #9 持平打分 ----------

def test_direction_score_flat_is_neutral(script_loader):
    """ret5=0 不再白拿空头票：159516 应为 -4 而非 -5。"""
    mod = script_loader("03_spot_features.py")
    tag, s = mod.direction_score({
        "ret20": -12.42, "ret5": 0.0, "mainnet": -0.23,
        "ma5dist": -0.19, "updays": -1,
    })
    assert s == -4, f"持平应记0，实际总分 {s}"


def test_vote_missing_is_abstain(script_loader):
    """v0.3.7（真实性原则 2026-11-29）：缺失弃权返回 None，不再记 0 中性票。

    旧行为把"不知道"当成"中性"，会稀释真实信号、让全缺失标的显得方向中性。
    """
    mod = script_loader("03_spot_features.py")
    assert mod._vote(None) is None
    assert mod._vote(np.nan) is None
    assert mod._vote(0) == 0        # 恰好持平仍算中性
    assert mod._vote(0.5) == 1
    assert mod._vote(-0.5) == -1


def test_direction_score_all_flat(script_loader):
    mod = script_loader("03_spot_features.py")
    tag, s = mod.direction_score({
        "ret20": 0, "ret5": 0, "mainnet": 0, "ma5dist": 0, "updays": 0,
    })
    assert s == 0
    assert tag == "中性"