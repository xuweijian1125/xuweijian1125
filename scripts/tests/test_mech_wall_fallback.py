"""墙位回退 + 覆盖率守卫的回归测试。

锁住 2026-11-14 实测缺陷：
proxy_wall_score 只对行业ETF(B区)算，宽基(A区)恒 NaN。
原 _wall_score 只读该列 → 宽基 wall 缺失 → _weighted 剔除后归一
→ buffer 只剩 gamma → 正Gamma 得"牵制1.00"，
而 159915/510300 当时已破PutWall，方向说反。
"""
from __future__ import annotations

import importlib.util as ilu
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[1]
_CACHE: dict = {}


def _ms():
    if "m" not in _CACHE:
        p = _ROOT / "code" / "common" / "mechanism_state.py"
        spec = ilu.spec_from_file_location("_ms_wall", p)
        m = ilu.module_from_spec(spec)
        sys.modules["_ms_wall"] = m
        spec.loader.exec_module(m)
        _CACHE["m"] = m
    return _CACHE["m"]


# ---------- 墙位回退 ----------

def test_wall_falls_back_to_near_wall_state():
    """proxy 缺失时必须回退读 near_wall_state，不得直接 NaN。"""
    m = _ms()
    # 宽基情形：无 proxy_wall_score，但有自身墙态
    assert m._wall_score({"near_wall_state": "破PutWall"}) == 1.0
    assert m._wall_score({"near_wall_state": "钉区间"}) == 0.0
    assert m._wall_score({"near_wall_state": "破CallWall"}) == 0.5


def test_wall_prefers_proxy_when_present():
    """有 proxy 值时优先用它（行业ETF的加权代理口径）。"""
    m = _ms()
    got = m._wall_score({"proxy_wall_score": -0.9, "near_wall_state": "钉区间"})
    assert abs(got - 0.95) < 1e-9, "应优先用 proxy 值而非自身墙态"


def test_wall_old_column_fallback():
    """旧列名 wall_state 也应能兜底。"""
    m = _ms()
    assert m._wall_score({"wall_state": "破PutWall"}) == 1.0


def test_wall_all_missing_is_nan():
    """全都拿不到才 NaN，不填 0 伪造。"""
    m = _ms()
    assert pd.isna(m._wall_score({}))
    assert pd.isna(m._wall_score({"near_wall_state": "Wall缺失"}))


# ---------- 核心回归：破位不得牵制满分 ----------

def test_broken_wall_not_buffer_full_score():
    """已破PutWall + 正Gamma，buffer 必须 <1（原先错误地给 1.00）。"""
    m = _ms()
    out = m.compute_mechanism_state({
        "proxy_gamma_score": np.nan,   # 宽基该列为 NaN
        "near_gex": 3.2e9,             # 正Gamma
        "proxy_wall_score": np.nan,    # 宽基该列为 NaN
        "near_wall_state": "破PutWall",
        "share_chg_5d": 0.04, "ret5": 3.2, "liquid_ratio": 0.89,
    })
    assert out["mech_wall_score"] == 1.0, "破位信息必须进评分"
    assert out["mech_buffer_score"] < 1.0, "破位不应牵制满分"
    assert "mech_wall_score" not in out["mech_state_missing"], "wall 不该再登记缺失"


def test_pinned_range_can_be_full_buffer():
    """钉区间 + 正Gamma → 牵制满分是正确的，不能一律压低。"""
    m = _ms()
    out = m.compute_mechanism_state({
        "near_gex": 8.2e9, "near_wall_state": "钉区间",
        "share_chg_5d": -0.032, "ret5": 2.1, "liquid_ratio": 0.91,
    })
    assert out["mech_wall_score"] == 0.0
    assert out["mech_buffer_score"] == 1.0
    assert out["mech_regime_label"] == "buffer"


def test_real_wide_base_values():
    """用 11-13 真实数据验证：两个破位宽基不得满分，钉区间的可以。"""
    p = _ROOT / "data" / "features" / "features_pct_20261113.parquet"
    if not p.exists():
        pytest.skip("无该日数据")
    f = pd.read_parquet(p)
    f = f[f["date"] == "20261113"]
    m = _ms()
    for c in ("159915", "510300"):
        row = f[f["code"] == c]
        if row.empty:
            continue
        r = row.iloc[0].to_dict()
        if str(r.get("near_wall_state")) != "破PutWall":
            continue
        o = m.compute_mechanism_state(r)
        assert o["mech_wall_score"] == 1.0
        assert o["mech_buffer_score"] < 1.0


# ---------- 覆盖率守卫 ----------

def test_coverage_full_when_both_present():
    m = _ms()
    out = m.compute_mechanism_state({
        "near_gex": 1e9, "near_wall_state": "钉区间", "liquid_ratio": 0.9,
    })
    assert out["mech_buffer_coverage"] == 1.0
    assert out["mech_state_status"] == "ok"


def test_coverage_partial_when_wall_missing():
    """wall 真拿不到时，覆盖率<1 且状态须标 partial。"""
    m = _ms()
    out = m.compute_mechanism_state({
        "near_gex": 1e9,          # 只有 gamma
        "liquid_ratio": 0.9,
        # 无任何墙位信息
    })
    cov = out["mech_buffer_coverage"]
    assert pd.notna(cov) and cov < 1.0
    assert out["mech_state_status"].startswith("partial_buffer_coverage")


def test_coverage_column_registered():
    m = _ms()
    assert "mech_buffer_coverage" in m.MECH_COLUMNS
    out = m.compute_mechanism_state({"near_gex": 1e9, "near_wall_state": "钉区间"})
    assert "mech_buffer_coverage" in out


# ---------- 日报必须标注不完整口径 ----------

def test_report_passes_coverage(script_loader):
    mod = script_loader("06_report.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    assert "mech_buffer_coverage" in src, "映射需透传覆盖率"


def test_report_marks_partial_coverage(script_loader):
    mod = script_loader("06_report.py")
    s = mod._mech_suffix({
        "mech_regime_label": "buffer", "mech_state_status": "partial_buffer_coverage_0.60",
        "mech_amplifier_score": 0.1, "mech_buffer_score": 1.0,
        "mech_buffer_coverage": 0.6,
    })
    assert "口径不全" in s
    assert "60%" in s


def test_report_no_mark_when_full(script_loader):
    mod = script_loader("06_report.py")
    s = mod._mech_suffix({
        "mech_regime_label": "buffer", "mech_state_status": "ok",
        "mech_amplifier_score": 0.1, "mech_buffer_score": 1.0,
        "mech_buffer_coverage": 1.0,
    })
    assert "口径不全" not in s


def test_proxy_suffix_marks_partial(script_loader):
    mod = script_loader("06_report.py")
    items = [(1.0, "510300", {
        "mech_regime_label": "buffer", "mech_state_status": "ok",
        "mech_amplifier_score": 0.1, "mech_buffer_score": 1.0,
        "mech_buffer_coverage": 0.6,
    })]

    def w(k):
        return items[0][2].get(k)

    s = mod._mech_proxy_suffix(items, w)
    assert "口径不全" in s


def test_module_version_bumped():
    m = _ms()
    assert m.MODULE_INFO["version"] >= "0.1.1"
    pits = " ".join(m.MODULE_INFO["known_pitfalls"])
    assert "proxy_wall_score" in pits, "缺陷须登记进 known_pitfalls"