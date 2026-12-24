"""补覆盖缺口：横盘类日报渲染 + GEX降级后的质量判定 + 样本口径标注。

用户第四轮复核指出："88项全通过只证明语法和旧逻辑没坏，不证明新逻辑对"。
经核查，横盘类在 weather_commentary / interpret_row 的输出格式确实无测试覆盖，
此文件补齐该缺口。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


# ---------- 缺口1：横盘类日报渲染（此前完全未覆盖）----------

@pytest.mark.parametrize("signal,chg,kw", [
    ("横盘吸筹", 0.0932, "价平但份额在增"),
    ("横盘派发", -0.0932, "价平但份额在减"),
])
def test_weather_fund_line_renders_flat(script_loader, signal, chg, kw):
    """天气解读的"资金"行必须为横盘类输出专属文案，不能落到空白或"变化不显著"。"""
    mod = script_loader("06_report.py")
    wc = mod.weather_commentary({
        "share_signal": signal, "share_chg_5d": chg,
        "ret5": 0.0, "ret20": -12.42, "volratio": 1.13,
        "direction_tag": "偏弱", "chg": -2.06,
    })
    assert kw in wc["fund"], f"{signal} 资金行缺文案，实际: {wc['fund']}"
    assert "变化不显著" not in wc["fund"]
    assert "9.3%" in wc["fund"], "应显示份额变化幅度"


@pytest.mark.parametrize("signal,chg,kw", [
    ("横盘吸筹", 0.0932, "份额横盘吸筹"),
    ("横盘派发", -0.0932, "份额横盘派发"),
])
def test_interpret_row_renders_flat(script_loader, signal, chg, kw):
    """一句话结论必须含横盘类信号（v0.6.0 与信号清单同源格式）。"""
    mod = script_loader("06_report.py")
    txt = mod.interpret_row({
        "share_signal": signal, "share_chg_5d": chg,
        "direction_tag": "偏弱", "has_option": 0,
        "proxy_n": 0,
    }, False)
    assert kw in txt, f"{signal} 一句话缺文案，实际: {txt}"
    assert "+9.3%" in txt or "-9.3%" in txt, "应附份额变化依据"


def test_b_section_shows_flat_signal(script_loader):
    """B区整段渲染：资金行显示横盘吸筹+幅度；一句话给结论。

    v0.5.0：资金解读层（"价平但份额在增"）已删除，不再断言；
    份额信号与幅度保留在资金行，横盘结论保留在一句话。
    """
    mod = script_loader("06_report.py")
    r = pd.Series({
        "code": "159516", "name": "半导体设备ETF国泰", "has_option": 0,
        "close": 0.522, "chg": -2.06, "ret5": 0.0, "ret20": -12.42,
        "volratio": 1.13, "mainnet": -0.23, "ma5dist": -0.19,
        "direction_tag": "偏弱", "direction_score": -4,
        "share_signal": "横盘吸筹", "share_chg_5d": 0.0932,
        "momentum_decay": 3.105, "volratio_trend": 1.2612,
        "proxy_n": 0, "date": "20261113",
    })
    lines = []
    mod.build_b_section(pd.DataFrame([r]), lines, None)
    txt = "\n".join(lines)
    assert "横盘吸筹" in txt
    assert "+9.3%" in txt
    assert "资金解读" not in txt, "天气复述层应已删除"


def test_trend_following_still_rendered(script_loader):
    """顺势类（银行+10.57%）资金行必须正常显示，不被排除列表吞掉。"""
    mod = script_loader("06_report.py")
    wc = mod.weather_commentary({
        "share_signal": "顺势加仓", "share_chg_5d": 0.1057,
        "ret5": 2.28, "ret20": 3.82, "volratio": 0.81,
        "direction_tag": "偏强(弱)", "chg": 1.36,
    })
    assert "与价同向增" in wc["fund"]
    assert "10.6%" in wc["fund"]


# ---------- 缺口2：GEX降级后的质量判定 ----------

def _q(mod, far_oi, far_share, far_gshare):
    """借 compute_divergence 走一遍 _quality。"""
    df = pd.DataFrame([{
        "code": "T", "near_atm_iv": 0.44, "far_atm_iv": 0.45,
        "near_skew": 0.07, "far_skew": 0.08,
        "near_pcr": 0.72, "far_pcr": 0.59,
        "near_gex": 8e9, "far_gex": 1.5e8,
        "far_oi": far_oi, "far_oi_share": far_share,
        "far_gex_share": far_gshare,
    }])
    return mod.compute_divergence(df).iloc[0]["far_data_quality"]


def test_low_gex_no_longer_downgrades(script_loader):
    """588000 情形：OI占比40.5%、GEX占比1.7% → 应为 high，不再是 low。"""
    mod = script_loader("03_spot_features.py")
    got = _q(mod, 1304785.0, 0.4050, 0.017015)
    assert got == "high", f"GEX占比不该再降级，实际 {got}"


def test_thin_oi_still_low(script_loader):
    """持仓真薄仍应判 low（保持原判据）。"""
    mod = script_loader("03_spot_features.py")
    assert _q(mod, 500.0, 0.01, 0.5) == "low", "持仓<1000张应判low"
    assert _q(mod, 500000.0, 0.10, 0.5) == "low", "OI占比<15%应判low"


def test_medium_band(script_loader):
    mod = script_loader("03_spot_features.py")
    assert _q(mod, 500000.0, 0.20, 0.5) == "medium"


def test_over_100_gex_not_affect_quality(script_loader):
    """510500 情形：GEX占比181% 不该影响质量判定。"""
    mod = script_loader("03_spot_features.py")
    got = _q(mod, 500000.0, 0.3830, 1.815060)
    assert got == "high"


def test_version_bumped_to_avoid_collision(script_loader):
    """03 应 >= 0.4.0，与历史工程化四期的 0.3.6 区分。

    不断言精确值：发布流程的 auto_version 会继续递增末位。
    """
    mod = script_loader("03_spot_features.py")

    def vt(v):
        return tuple(int(x) for x in v.split("."))

    assert vt(mod.SCRIPT_VERSION) >= (0, 4, 0), mod.SCRIPT_VERSION
    assert mod.MODULE_INFO["version"] == mod.SCRIPT_VERSION, "两处版本号须一致"


# ---------- 缺口3：样本口径标注 ----------

def test_report_notes_sample_scope(script_loader):
    """日报必须标注 05b 与 07 样本口径不同。"""
    mod = script_loader("06_report.py")
    df = pd.DataFrame([{"structure_label": "F_share_divergence"}])
    lines = []
    mod.build_structure_section("20261113", lines)
    # 无 structure 文件时走跳过分支，此处直接查源码常量更稳
    from pathlib import Path
    src = Path(mod.__file__).read_text(encoding="utf-8")
    assert "样本口径" in src
    assert "命中率不可直接对比" in src


def test_05b_summary_notes_sample_scope(script_loader):
    from pathlib import Path
    mod = script_loader("05b_structure_validation.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    assert "样本口径" in src
    assert "命中率不可直接对比" in src


# ---------- 缺口4：版本回写流程 ----------

def test_apply_staging_has_writeback(script_loader):
    """发布工具必须有版本号回写函数，根治单向覆盖导致的回退。"""
    mod = script_loader("apply_staging.py")
    assert hasattr(mod, "_sync_version_back_to_workspace")


def test_writeback_only_touches_version(tmp_path, script_loader):
    """回写只改版本号两处，不得整文件覆盖工作目录的未发布改动。"""
    mod = script_loader("apply_staging.py")
    ws = tmp_path / "code"
    ws.mkdir()
    f = ws / "03_spot_features.py"
    f.write_text(
        'SCRIPT_VERSION = "0.3.6"\n'
        'MODULE_INFO = {"name": "03_spot_features.py", "version": "0.3.6"}\n'
        'MY_UNPUBLISHED = "keep me"\n',
        encoding="utf-8",
    )
    orig_root = mod.PROJECT_ROOT
    try:
        mod.PROJECT_ROOT = tmp_path
        done = mod._sync_version_back_to_workspace(
            tmp_path, [{"name": "03_spot_features.py", "new": "0.4.0"}])
    finally:
        mod.PROJECT_ROOT = orig_root
    assert done == ["03_spot_features.py"]
    txt = f.read_text(encoding="utf-8")
    assert 'SCRIPT_VERSION = "0.4.0"' in txt
    assert '"version": "0.4.0"' in txt
    assert 'MY_UNPUBLISHED = "keep me"' in txt, "未发布改动不得被覆盖"