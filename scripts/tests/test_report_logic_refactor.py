"""解读逻辑重构（v0.5.0）的回归测试。

锁住本次修复的矛盾与重复：
- 天气解读层删除（纯复述），持续性保留为单行
- 一句话瘦身为纯结论，不复述数据区数字
- 墙态括号解释随状态变化，破墙不再配"钉区间"解释
- 代理墙标签三段分档，文字与分数一致
- 方向行标注多日综合口径
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parents[1]
_CODE = _ROOT / "code"


def _load(name, rel):
    p = _CODE / rel
    if not p.exists():
        pytest.skip(f"缺少 {rel}")
    spec = importlib.util.spec_from_file_location(name, p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------- 代理墙标签三段分档（03 v0.4.2） ----------

def _proxy(wall_states_weights):
    m = _load("_t03", "03_spot_features.py")
    weights = {c: w for c, (w, _) in wall_states_weights.items()}
    a_dict = {c: {"near_gex": 1e9, "near_wall_state": st,
                  "near_skew": 0.0, "near_pcr": 0.6}
              for c, (_, st) in wall_states_weights.items()}
    return m.compute_proxy_conduction(weights, a_dict)


def test_proxy_wall_pinned_when_near_zero():
    out = _proxy({"510300": (1.0, "钉区间")})
    assert out["proxy_wall_state"] == "整体钉区间"


def test_proxy_wall_slight_band_not_full_pin():
    """515880 场景：10%权重代理破墙 → score=-0.10，应标略偏下而非钉区间。"""
    out = _proxy({"588000": (0.1, "破PutWall"),
                  "510300": (0.6, "钉区间"),
                  "159915": (0.3, "钉区间")})
    assert abs(out["proxy_wall_score"] - (-0.1)) < 1e-6
    assert "略偏下方" in out["proxy_wall_state"]
    assert "多数仍钉区间" in out["proxy_wall_state"]
    assert out["proxy_wall_state"] != "整体钉区间", "不得与负分数打架"


def test_proxy_wall_break_when_strong():
    out = _proxy({"588000": (0.7, "破PutWall"),
                  "510300": (0.3, "钉区间")})
    assert "偏下方破位" in out["proxy_wall_state"]


# ---------- 墙态括号解释（06 _wall_gloss） ----------

def test_wall_gloss_matches_state():
    mod = _load("_t06w", "06_report.py")
    assert "箱体" in mod._wall_gloss("钉区间")
    assert "跌破" in mod._wall_gloss("破PutWall")
    assert "涨破" in mod._wall_gloss("破CallWall")
    # 破墙时绝不能配"钉区间"解释
    assert "钉区间" not in mod._wall_gloss("破PutWall")
    assert "夹在两墙之间" not in mod._wall_gloss("破PutWall")


# ---------- 天气层删除 + 持续性保留 ----------

def _b_row():
    return pd.Series({
        "code": "159516", "name": "测试ETF", "has_option": 0,
        "close": 0.5, "chg": -1.0, "ret5": -2.0, "ret20": -8.0,
        "volratio": 1.1, "mainnet": -0.5, "ma5dist": -1.0,
        "direction_tag": "偏弱", "direction_score": -3,
        "share_signal": "无显著信号", "share_chg_5d": 0.01,
        "momentum_decay": -1.0, "volratio_trend": 1.3,
        "proxy_n": 0, "date": "20261113",
    })


def test_weather_layer_removed_persist_kept():
    mod = _load("_t06b", "06_report.py")
    lines = []
    mod.build_b_section(pd.DataFrame([_b_row()]), lines, None)
    txt = "\n".join(lines)
    assert "天气解读" not in txt
    assert "当前天气" not in txt
    assert "资金解读" not in txt
    assert "持续性" in txt, "持续性是唯一增量，须保留"


def test_persist_text_has_momentum_and_caliber_note():
    mod = _load("_t06p", "06_report.py")
    txt = mod._persist_text(_b_row())
    assert "动量" in txt
    assert "口径不同" in txt, "须注明与方向打分的口径差异"


def test_direction_line_caliber_note():
    mod = _load("_t06d", "06_report.py")
    lines = []
    mod.build_b_section(pd.DataFrame([_b_row()]), lines, None)
    txt = "\n".join(lines)
    assert "多日综合" in txt
    assert "非当日快照" in txt


# ---------- 一句话与信号清单同源（v0.6.0） ----------

def test_one_liner_covers_all_signals():
    """一句话=方向+机制+信号清单全部看多/风险，与清单完全同源。

    v0.6.0 设计：不再"至多一个异常"把看多挤掉，也不"各至多一条"漏掉
    其他信号；清单里每一条都在一句话呈现，保证两处完全对得上。
    """
    mod = _load("_t06o", "06_report.py")
    r = {"share_signal": "顺势加仓", "share_chg_5d": 0.071,
         "direction_tag": "中性", "has_option": 0, "proxy_n": 0,
         "mainnet": 0.5, "ret5": 3.0}
    txt = mod.interpret_row(r, False, None)
    assert "份额顺势加仓" in txt
    # v0.6.1: 份额类看多称"看多旁证"（非确认），方向类才称"看多"
    assert "看多旁证：" in txt or "看多：" in txt
    bull, risk = mod._collect_signals_for(r, None)
    for s0, _ in bull:
        assert s0 in txt, f"一句话须覆盖看多信号 {s0}"
    for s0, _ in risk:
        assert s0 in txt, f"一句话须覆盖风险信号 {s0}"


def test_one_liner_multiple_risks_all_shown():
    """方向偏弱+份额派发两条风险都要呈现，不能只显首条。"""
    mod = _load("_t06m", "06_report.py")
    r = {"share_signal": "横盘派发", "share_chg_5d": -0.0932,
         "direction_tag": "偏弱", "has_option": 0, "proxy_n": 0,
         "ret5": -2.0, "ret20": -3.0}
    txt = mod.interpret_row(r, False, None)
    assert "方向偏弱" in txt
    assert "份额横盘派发" in txt, "第二条风险不得被首条挤掉"


# ---------- E12：代理 skew/pcr 真 0 保留（03 v0.4.8，2026-12-01） ----------

def test_proxy_skew_true_zero_kept():
    """各代理 skew 全 0（真实中性观测）时输出 0.0，不得记 None。"""
    out = _proxy({"510300": (1.0, "钉区间")})   # _proxy 里 near_skew=0.0
    assert out["proxy_skew"] == 0.0, "真 0 被误记缺失会让下游弃权"
    assert out["proxy_pcr"] == 0.6


def test_proxy_skew_cancel_to_zero_kept():
    """正负相消加权恰好为 0 也是有效观测，不得记 None。"""
    m = _load("_t03z", "03_spot_features.py")
    a_dict = {
        "510050": {"near_gex": 1e9, "near_wall_state": "钉区间",
                   "near_skew": 0.05, "near_pcr": 0.6},
        "510300": {"near_gex": 1e9, "near_wall_state": "钉区间",
                   "near_skew": -0.05, "near_pcr": 0.6},
    }
    out = m.compute_proxy_conduction({"510050": 0.5, "510300": 0.5}, a_dict)
    assert out["proxy_skew"] == 0.0


def test_proxy_skew_all_missing_is_none():
    """全部代理 skew 缺失时才记 None（缺失语义不变）。"""
    m = _load("_t03n", "03_spot_features.py")
    a_dict = {
        "510050": {"near_gex": 1e9, "near_wall_state": "钉区间",
                   "near_skew": float("nan"), "near_pcr": float("nan")},
    }
    out = m.compute_proxy_conduction({"510050": 1.0}, a_dict)
    assert out["proxy_skew"] is None
    assert out["proxy_pcr"] is None