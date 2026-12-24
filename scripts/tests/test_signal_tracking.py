"""期权方向信号追踪的测试（v0.2.0）。

背景（真实踩过的坑）：
    第一次实现时，把 16 个 features_pct_*.parquet 全部 concat，
    得到 2662 行。但 features_pct_{date}.parquet 是**累积快照**——
    每个文件都含全部历史，不是只含当日。结果同一 (code,date)
    重复 7.6 次，"历史 20 个点"其实只有 2~3 个不同日期，
    PCT_MIN_HISTORY 门槛形同虚设，算出 bull 命中率 19% 这种假结果。

本文件锁住三件事：
    1. 必须去重（无论调用方怎么拼接）
    2. 分位必须无前视偏差（只用当日及之前）
    3. 样本不足时必须如实标"无样本"，不给假命中率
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
    p = _ROOT / "code" / "common" / "option_direction.py"
    if str(_ROOT / "code") not in sys.path:
        sys.path.insert(0, str(_ROOT / "code"))
    spec = importlib.util.spec_from_file_location("_t_od_track", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t_od_track"] = mod
    spec.loader.exec_module(mod)
    return mod


def _mk_hist(n_days=30, codes=("A",), seed=0):
    """造一份标准历史数据。"""
    rng = np.random.default_rng(seed)
    rows = []
    dates = [f"202601{i:02d}" for i in range(1, n_days + 1)]
    for c in codes:
        price = 1.0
        for d in dates:
            price *= (1 + rng.normal(0, 0.01))
            rows.append({
                "code": c, "date": d, "close": price,
                "near_skew": rng.normal(0, 0.05),
                "near_pcr": rng.uniform(0.5, 1.0),
                "proxy_skew": rng.normal(0, 0.05),
                "proxy_pcr": rng.uniform(0.5, 1.0),
                "near_gex": rng.normal(1e10, 1e9),
                "has_option": 1 if c == "A" else 0,
                "direction_tag": "中性",
            })
    return pd.DataFrame(rows)


# ---------- 去重（最关键） ----------

def test_duplicates_are_removed():
    """同一 (code,date) 重复多行时必须去重。"""
    m = _load()
    h = _mk_hist(n_days=25)
    doubled = pd.concat([h, h, h], ignore_index=True)
    assert len(doubled) == len(h) * 3

    out = m.build_signal_history(doubled)
    # 去重后行数应等于原始行数（每标的天数 × 标的数）
    assert len(out) == len(h), \
        f"去重后应 {len(h)} 行，实得 {len(out)}"


def test_concat_of_snapshots_equals_single_snapshot():
    """拼接多个累积快照 与 单个最新快照 结果必须一致。

    这是实测踩坑的核心场景：features_pct 每个文件都是累积快照。
    """
    m = _load()
    h = _mk_hist(n_days=25)
    # 模拟累积快照：第1个含前10天，第2个含前20天，第3个含全部
    s1 = h[h["date"] <= "20260110"]
    s2 = h[h["date"] <= "20260120"]
    s3 = h
    concat = pd.concat([s1, s2, s3], ignore_index=True)

    a = m.build_signal_history(concat)
    b = m.build_signal_history(s3)
    assert len(a) == len(b), \
        f"拼接快照应得 {len(b)} 行，实得 {len(a)}"


def test_dedup_keeps_latest():
    """重复行去重时保留最后一条（keep='last'）。"""
    m = _load()
    h = _mk_hist(n_days=25)
    h2 = h.copy()
    h2.loc[0, "close"] = 999.0     # 第一条被改成 999
    dup = pd.concat([h, h2], ignore_index=True)
    out = m.build_signal_history(dup)
    first = out[(out["code"] == h.loc[0, "code"]) &
                (out["date"] == h.loc[0, "date"])]
    assert len(first) == 1
    assert abs(float(first["close"].iloc[0]) - 999.0) < 1e-6, \
        "应保留最后一条（keep='last'）"


# ---------- 门槛与样本不足 ----------

def test_below_threshold_all_x():
    """天数 < PCT_MIN_HISTORY 时全部判 X。"""
    m = _load()
    h = _mk_hist(n_days=m.PCT_MIN_HISTORY - 5)
    out = m.build_signal_history(h)
    assert (out["grade"] == "X").all(), "不足门槛应全部判 X"


def test_below_threshold_no_direction():
    """不足门槛时不得产生任何方向信号。"""
    m = _load()
    h = _mk_hist(n_days=m.PCT_MIN_HISTORY - 5)
    out = m.build_signal_history(h)
    assert not out["direction"].isin(["bull", "bear"]).any(), \
        "样本不足不得出方向"


def test_above_threshold_can_produce_signals():
    """满足门槛后应能产生信号（不再是全 X）。"""
    m = _load()
    h = _mk_hist(n_days=40, seed=3)
    out = m.build_signal_history(h)
    assert (out["grade"] != "X").any(), "满足门槛后应有非 X 结果"


# ---------- 前视偏差 ----------

def test_no_lookahead_in_percentile():
    """分位只能用当日及之前的数据（改未来数据不得影响当日判定）。"""
    m = _load()
    h = _mk_hist(n_days=35, seed=7)
    out1 = m.build_signal_history(h)

    # 把最后 5 天的 skew 全部改成极端值
    h2 = h.copy()
    last5 = sorted(h2["date"].unique())[-5:]
    h2.loc[h2["date"].isin(last5), "near_skew"] = 99.0
    out2 = m.build_signal_history(h2)

    # 更早那些天的判定不应受影响
    early = sorted(h2["date"].unique())[:20]
    a = out1[out1["date"].isin(early)].sort_values(["code", "date"])
    b = out2[out2["date"].isin(early)].sort_values(["code", "date"])
    assert list(a["direction"]) == list(b["direction"]), \
        "改未来数据不应改变历史日期的判定（存在前视偏差）"


def test_fwd5_uses_future_only():
    """fwd5 必须是未来 5 日，末尾 5 天应为空。"""
    m = _load()
    h = _mk_hist(n_days=30)
    out = m.build_signal_history(h)
    for _code, g in out.groupby("code"):
        g = g.sort_values("date")
        # 末尾 5 行 fwd5 应为 NaN
        assert g["fwd5"].tail(5).isna().all(), "末尾5日不应有 fwd5"
        # 前面的应有值
        assert g["fwd5"].head(5).notna().all(), "前面应有 fwd5"


# ---------- 汇总统计 ----------

def test_summary_no_fake_hit_rate_on_small_sample():
    """样本不足时不得给出命中率数字。"""
    m = _load()
    h = _mk_hist(n_days=m.PCT_MIN_HISTORY - 5)
    samples = m.build_signal_history(h)
    st = m.summarize_signal_tracking(samples)
    assert st["ready"] is False
    for r in st["by_grade"]:
        assert r["hit_rate"] is None, "样本不足不得给命中率"


def test_summary_marks_not_ready():
    """未达门槛时 ready 必须为 False。"""
    m = _load()
    h = _mk_hist(n_days=10)
    samples = m.build_signal_history(h)
    st = m.summarize_signal_tracking(samples)
    assert st["ready"] is False
    assert "还差" in st["pending"]


def test_summary_excludes_d_and_x():
    """汇总表只列 A/B/C，不列 D/X（它们本就不产信号）。"""
    m = _load()
    h = _mk_hist(n_days=40, seed=5)
    samples = m.build_signal_history(h)
    st = m.summarize_signal_tracking(samples)
    grades = {r["grade"] for r in st["by_grade"]}
    assert grades == {"A", "B", "C"}


def test_summary_counts_days_correctly():
    """历史天数统计必须准确（去重后）。"""
    m = _load()
    h = _mk_hist(n_days=25)
    dup = pd.concat([h, h], ignore_index=True)
    samples = m.build_signal_history(dup)
    st = m.summarize_signal_tracking(samples)
    assert st["total_days"] == 25, f"应为 25 天，实得 {st['total_days']}"


# ---------- 空值与健壮性 ----------

def test_empty_input():
    m = _load()
    assert m.build_signal_history(pd.DataFrame()).empty


def test_missing_required_columns():
    m = _load()
    df = pd.DataFrame({"code": ["A"], "date": ["20260101"]})   # 无 close
    assert m.build_signal_history(df).empty


def test_none_input():
    m = _load()
    assert m.build_signal_history(None).empty


def test_summary_on_empty():
    m = _load()
    st = m.summarize_signal_tracking(pd.DataFrame())
    assert st["ready"] is False
    assert st["by_grade"] == []


def test_mixed_a_and_b_zone():
    """A区读 near_*，B区读 proxy_*，不能混。"""
    m = _load()
    h = _mk_hist(n_days=30, codes=("A", "B"), seed=11)
    out = m.build_signal_history(h)
    assert set(out["is_a"].unique()) == {True, False}
    assert len(out) == 60


# ---------- 常量契约 ----------

def test_hit_min_per_grade_constant():
    m = _load()
    assert m.HIT_MIN_PER_GRADE == 20


def test_pct_min_history_still_20():
    """分位门槛不得被悄悄改动。"""
    m = _load()
    assert m.PCT_MIN_HISTORY == 20


# ---------- 真实数据 ----------

def test_real_data_all_x_currently():
    """当前真实数据（16天 < 20门槛）应全部判 X。"""
    m = _load()
    feat = _ROOT / "data" / "features"
    pcts = sorted(feat.glob("features_pct_*.parquet"))
    if not pcts:
        pytest.skip("无真实数据")
    frames = []
    for f in pcts:
        d = pd.read_parquet(f)
        d["date"] = d["date"].astype(str)
        frames.append(d)
    h = pd.concat(frames, ignore_index=True)
    h = h.drop_duplicates(subset=["date", "code"], keep="last")
    out = m.build_signal_history(h)
    if h["date"].nunique() < m.PCT_MIN_HISTORY:
        assert (out["grade"] == "X").all(), \
            f"真实数据 {h['date'].nunique()} 天 < 门槛，应全部 X"


# ---------- 残日剔除（2026-11-30 用户指出的真实问题） ----------
#
# 背景：raw 里删掉的某天（20261106），其下游产物仍残留在 features 目录。
# 那天 near_skew / near_atm_iv 全空，只有 close 完整。
# 若不剔除，会「用空数据提前放行」PCT_MIN_HISTORY 门槛，产出假信号。

def _mk_with_gap(n_days=25, gap_at=9):
    """造一份含残日（skew 全空）的数据。"""
    rng = np.random.default_rng(42)
    rows = []
    for i in range(n_days):
        for c in ("A",):
            date = f"202601{i + 1:02d}"
            is_gap = (i == gap_at)
            rows.append({
                "code": c, "date": date, "close": 1.0 + rng.normal(0, 0.01),
                "near_skew": np.nan if is_gap else rng.normal(0, 0.05),
                "near_pcr": rng.uniform(0.5, 1.0),
                "proxy_skew": np.nan if is_gap else rng.normal(0, 0.05),
                "proxy_pcr": rng.uniform(0.5, 1.0),
                "near_gex": rng.normal(1e10, 1e9),
                "has_option": 1, "direction_tag": "中性",
            })
    return pd.DataFrame(rows)


def test_gap_day_excluded_from_count():
    """skew 全空的残日不得计入历史天数。"""
    m = _load()
    h = _mk_with_gap(n_days=25, gap_at=9)
    out = m.build_signal_history(h)
    n_days = out["date"].nunique()
    assert n_days == 24, f"25 天含 1 残日，应统计 24 天，实得 {n_days}"


def test_gap_day_not_counted_toward_threshold():
    """残日不得帮助满足 PCT_MIN_HISTORY 门槛。

    这是核心：门槛按「有效观测数」而非「日历行数」算。
    """
    m = _load()
    # 19 天有效 + 1 天残日 = 20 行，但有效只有 19 < 20，必须仍判 X
    h = _mk_with_gap(n_days=20, gap_at=5)
    out = m.build_signal_history(h)
    assert (out["grade"] == "X").all(), \
        "19 有效天 + 1 残日不应满足 20 天门槛"


def test_all_valid_days_kept():
    """无残日时不得误删任何一天。"""
    m = _load()
    h = _mk_hist(n_days=25)
    out = m.build_signal_history(h)
    assert out["date"].nunique() == 25


def test_gap_day_excluded_for_b_zone():
    """B区（proxy_skew 为空）同样要剔除残日。"""
    m = _load()
    rows = []
    rng = np.random.default_rng(7)
    for i in range(20):
        rows.append({
            "code": "B", "date": f"202601{i + 1:02d}",
            "close": 1.0 + rng.normal(0, 0.01),
            "near_skew": rng.normal(0, 0.05),
            "near_pcr": 0.7,
            "proxy_skew": np.nan if i == 3 else rng.normal(0, 0.05),
            "proxy_pcr": rng.uniform(0.5, 1.0),
            "near_gex": 1e10, "has_option": 0, "direction_tag": "中性",
        })
    h = pd.DataFrame(rows)
    out = m.build_signal_history(h)
    assert out["date"].nunique() == 19, "B区残日也应剔除"


def test_real_data_day_count_matches_raw():
    """真实数据的天数必须与 raw 目录一致（防止残留产物虚增）。"""
    m = _load()
    feat = _ROOT / "data" / "features"
    raw = _ROOT / "data" / "raw"
    pcts = sorted(feat.glob("features_pct_*.parquet"))
    if not pcts or not raw.exists():
        pytest.skip("无真实数据")

    frames = []
    for f in pcts:
        d = pd.read_parquet(f)
        d["date"] = d["date"].astype(str)
        frames.append(d)
    h = pd.concat(frames, ignore_index=True)
    h = h.drop_duplicates(subset=["date", "code"], keep="last")
    out = m.build_signal_history(h)

    # raw 里出现过的日期
    import re
    raw_dates = set()
    for p in raw.rglob("*"):
        if p.is_file():
            mt = re.search(r"(20\d{6})", p.name)
            if mt:
                raw_dates.add(mt.group(1))
    if not raw_dates:
        pytest.skip("raw 目录无日期数据")

    extra = set(out["date"].unique()) - raw_dates
    assert not extra, \
        f"统计里出现 raw 中不存在的日期（残留产物未清）：{sorted(extra)}"


# ---------- P2 口径统一（E6/E11/E13，2026-12-01） ----------

def test_pct_in_series_matches_realtime_caliber():
    """E6：回放分位函数必须与实时口径一致（严格小于+滚动20窗+门槛）。"""
    m = _load()
    # 21 个点：1..20 加当前值 10.5。实时口径只看最近 20 点(2..20+10.5)，
    # 严格小于 10.5 的有 2..10 共 9 个 → 9/20*100=45.0
    s = pd.Series([float(i) for i in range(1, 21)] + [10.5])
    got = m._pct_in_series(s.iloc[:-1], 10.5)
    # 传入不含当日的前 20 点(1..20)：<10.5 的有 1..10 共 10 个 → 50.0
    assert abs(got - 50.0) < 1e-9
    # 与实时函数逐点一致
    h = _mk_hist(n_days=30, seed=9)
    rt = m.compute_percentile_by_code(h, "near_skew")
    g = h.sort_values("date")
    v = g["near_skew"]
    for i in range(len(v)):
        if pd.isna(rt.iloc[i]):
            continue
        past = v.iloc[: i + 1]
        rp = m._pct_in_series(past, v.iloc[i])
        assert abs(rp - rt.iloc[i]) < 1e-9, f"第{i}点回放与实时分位不一致"


def test_pct_in_series_blocks_short_history():
    """E6：有效点不足 min_history 时回放分位必须为 NaN。"""
    m = _load()
    s = pd.Series([0.1] * (m.PCT_MIN_HISTORY - 1))
    assert np.isnan(m._pct_in_series(s, 0.1))


def test_pcr_vote_uses_pcr_constant():
    """E11：回放 PCR 票必须用 PCR_DIR_LOW（源码级锁定，防再误传）。"""
    src = (_ROOT / "code" / "common" / "option_direction.py").read_text(
        encoding="utf-8")
    assert "_vote_from_pct(pcr_pct, PCR_DIR_LOW)" in src
    assert "_vote_from_pct(pcr_pct, SKEW_DIR_LOW)" not in src


def test_fwd5_calendar_aligned_across_gap():
    """E13：残日夹在中间时 fwd5 仍按真实交易日历计 5 日。

    构造：25 天，第 10 天(index 9)为残日（期权指标缺失但 close 完整，
    仍是真实交易日）。第 5 天(index 4)往后数 5 个交易日 = index 9
    （残日当天），fwd5 应等于 closes[9] 相对 closes[4] 的涨幅。
    原实现按剔后行序 shift(-5) 会跳过残日、错取到 index 10（跨 6 日）。
    """
    m = _load()
    h = _mk_with_gap(n_days=25, gap_at=9)
    out = m.build_signal_history(h).sort_values("date").reset_index(drop=True)
    closes = h.sort_values("date")["close"].tolist()
    # out 已剔残日：out 第 4 行 = 原第 5 天(index 4)
    row = out.iloc[4]
    expect = (closes[9] - closes[4]) / closes[4] * 100.0
    wrong = (closes[10] - closes[4]) / closes[4] * 100.0
    assert pd.notna(row["fwd5"])
    assert abs(row["fwd5"] - expect) < 1e-9, \
        f"fwd5 应按日历对齐到第5个交易日：期望 {expect}，实得 {row['fwd5']}"
    assert abs(row["fwd5"] - wrong) > 1e-9, "不得沿用剔后行序的跨期错位值"
    # 末尾 5 个有效观测之后不足 5 个交易日 → NaN
    assert out["fwd5"].tail(5).isna().all()