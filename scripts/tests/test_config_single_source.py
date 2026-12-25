"""配置单一来源一致性测试（技术债 #5/#4，2026-11-29）。

背景：阈值在"模块常量默认值"与"settings.json.thresholds"两处出现，
当前靠 _load_thresholds() 启动即覆盖保证一致，但只改一边就会口径分裂。
本测试锁死：两处值必须相同；版本号多处必须一致。
"""
from __future__ import annotations

import re

import pytest


@pytest.fixture
def settings():
    from common.config import load_settings
    return load_settings()


def test_min_sample_matches_module_default(settings, script_loader):
    """04 的 MIN_SAMPLE 默认值须与 settings.thresholds.min_sample 相同。"""
    from common.config import get_threshold
    mod = script_loader("04_percentile.py")
    src = (mod.__file__)
    import pathlib
    text = pathlib.Path(src).read_text(encoding="utf-8")
    m = re.search(r"^MIN_SAMPLE\s*=\s*(\d+)", text, re.M)
    assert m, "04 找不到 MIN_SAMPLE 常量"
    default = int(m.group(1))
    cfg = int(get_threshold(settings, "min_sample", -1))
    assert default == cfg, (
        f"min_sample 两处不一致：模块默认 {default} vs settings {cfg}；"
        f"只改一边会导致口径分裂")


def test_min_days_for_group_matches(settings, script_loader):
    """05 的 MIN_DAYS_FOR_GROUP 默认值须与 settings 相同。"""
    from common.config import get_threshold
    mod = script_loader("05_validate_leadlag.py")
    import pathlib
    text = pathlib.Path(mod.__file__).read_text(encoding="utf-8")
    m = re.search(r"^MIN_DAYS_FOR_GROUP\s*=\s*(\d+)", text, re.M)
    assert m
    default = int(m.group(1))
    cfg = int(get_threshold(settings, "min_days_for_group", -1))
    assert default == cfg, (
        f"min_days_for_group 两处不一致：模块默认 {default} vs settings {cfg}")


def test_windows_match(settings, script_loader):
    mod = script_loader("04_percentile.py")
    import pathlib
    text = pathlib.Path(mod.__file__).read_text(encoding="utf-8")
    m = re.search(r"^WINDOWS\s*=\s*(\[[^\]]*\])", text, re.M)
    assert m
    import ast
    default = ast.literal_eval(m.group(1))
    from common.config import get_threshold
    cfg = list(get_threshold(settings, "windows", []))
    assert default == cfg, f"windows 两处不一致：{default} vs {cfg}"


def test_script_version_equals_module_info(script_loader):
    """技术债 #4：每个带版本的脚本，SCRIPT_VERSION 须等于 MODULE_INFO.version。"""
    import pathlib
    bad = []
    for name in ("02_compute_indicators.py", "03_spot_features.py",
                 "04_percentile.py", "05_validate_leadlag.py",
                 "05b_structure_validation.py", "06_report.py",
                 "06b_b2b_report.py", "07_scorecard.py"):
        mod = script_loader(name)
        p = pathlib.Path(mod.__file__)
        text = p.read_text(encoding="utf-8")
        sv = re.search(r"^SCRIPT_VERSION\s*=\s*['\"]([^'\"]+)", text, re.M)
        mv = re.search(r"['\"]version['\"]\s*:\s*['\"]([^'\"]+)", text)
        if not sv:
            continue
        if mv and sv.group(1) != mv.group(1):
            bad.append(f"{name}: SCRIPT_VERSION={sv.group(1)} vs MODULE_INFO={mv.group(1)}")
    assert not bad, "版本号两处不一致：" + "; ".join(bad)


# ---------------------------------------------------------------------------
# P4（2026-12-01）：B区代理权重配置单一来源
# 原四处硬编码（03 / mechanism_state / settings.json / config.DEFAULT_SETTINGS）
# 归一为 settings.json 单源；03 与 mechanism_state 均经 load_settings_strict 读取。
# ---------------------------------------------------------------------------

def test_proxy_weights_single_source(script_loader):
    """03.PROXY_WEIGHTS == mechanism_state.get_proxy_weights() == settings.json 直读值。"""
    import json
    import pathlib
    from common import config as cc
    from common import mechanism_state as ms
    mod = script_loader("03_spot_features.py")
    # settings.json 直读（不经任何加载函数），作为唯一事实基准
    # config.py 位于 code/common/，parents[2] 才是 scripts 根（config/ 与 code/ 同级）
    cfg_path = pathlib.Path(cc.__file__).resolve().parents[2] / "config" / "settings.json"
    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    pw = raw["proxy_weights"]
    assert mod.PROXY_WEIGHTS == pw, "03.PROXY_WEIGHTS 与 settings.json 不一致"
    assert ms.get_proxy_weights() == pw, "mechanism_state 与 settings.json 不一致"
    assert mod.PROXY_WEIGHTS == ms.get_proxy_weights(), "03 与 mechanism_state 不同源"
    assert len(pw) == 15, f"代理权重标的数应为15，实际{len(pw)}"


def test_default_proxy_and_no_proxy_single_source(script_loader):
    """DEFAULT_PROXY / NO_PROXY_CODES 亦须与 settings.json 同源。"""
    import json
    import pathlib
    from common import config as cc
    mod = script_loader("03_spot_features.py")
    cfg_path = pathlib.Path(cc.__file__).resolve().parents[2] / "config" / "settings.json"
    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert mod.DEFAULT_PROXY == raw["default_proxy"]
    assert mod.NO_PROXY_CODES == set(raw["no_proxy_codes"])
    assert mod.NO_PROXY_CODES == {"518880"}, "黄金无权益代理，NO_PROXY_CODES 应仅含518880"


def test_proxy_weights_bad_config_blocks(monkeypatch, tmp_path):
    """坏配置必须在调用期抛 ConfigError 阻断，绝不静默回退默认权重。"""
    from common import config as cc
    from common import mechanism_state as ms
    bad = tmp_path / "settings.json"
    bad.write_text('{"proxy_weights": ', encoding="utf-8")  # 截断的非法JSON
    monkeypatch.setattr(cc, "DEFAULT_CONFIG_FILE", bad)
    with pytest.raises(cc.ConfigError):
        ms.get_proxy_weights()


def test_proxy_weights_no_hardcoded_dict(script_loader):
    """03 与 mechanism_state 不得再残留硬编码代理权重字典（防回归到双源）。"""
    import pathlib
    import re
    mod03 = script_loader("03_spot_features.py")
    from common import mechanism_state as ms
    for mod in (mod03, ms):
        text = pathlib.Path(mod.__file__).read_text(encoding="utf-8")
        # 硬编码特征：形如 "510050": { 的权重字典字面量
        assert not re.search(r'["\']5\d{5}["\']\s*:\s*\{', text), (
            f"{pathlib.Path(mod.__file__).name} 仍含硬编码代理权重字典，应改读 settings.json")


# ---------------------------------------------------------------------------
# 批6-2（2026-12-25）：max_null_rate 死配置三处同步锁
# 背景：max_null_rate 在 settings.json / config.DEFAULT_SETTINGS / 00_validate.MAX_NULL_RATE
# 三处出现，但 settings.json 那份是死配置（00_validate 从不 import config，真正生效的
# 闸是模块常量 MAX_NULL_RATE）。三处值必须一致，否则将来把 00 接线到配置时，
# 空值闸会被静默放宽（例如从 0.0 退回 0.30），原始数据带缺损混入却无人察觉。
# ---------------------------------------------------------------------------

def test_max_null_rate_three_way_sync(script_loader):
    """settings.json 直读 == config.DEFAULT_SETTINGS == 00_validate.MAX_NULL_RATE，且为 0.0。"""
    import json
    import pathlib
    from common import config as cc
    mod = script_loader("00_validate.py")
    # 1) settings.json 直读（不经任何加载函数，唯一事实基准）
    cfg_path = pathlib.Path(cc.__file__).resolve().parents[2] / "config" / "settings.json"
    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    sj = raw["thresholds"]["max_null_rate"]
    # 2) config.DEFAULT_SETTINGS 兜底值
    ds = cc.DEFAULT_SETTINGS["thresholds"]["max_null_rate"]
    # 3) 00_validate 模块常量（真正生效的空值闸）
    text = pathlib.Path(mod.__file__).read_text(encoding="utf-8")
    m = re.search(r"^MAX_NULL_RATE\s*=\s*([0-9.eE+-]+)", text, re.M)
    assert m, "00_validate 找不到 MAX_NULL_RATE 常量"
    mv = float(m.group(1))
    assert sj == ds == mv, (
        f"max_null_rate 三处不一致：settings.json={sj} / DEFAULT_SETTINGS={ds} / "
        f"00_validate.MAX_NULL_RATE={mv}；只改一边会在接线时静默放宽空值闸")
    assert mv == 0.0, f"原始数据空值闸必须为 0%（100% 完整、缺损即阻断），实际 {mv}"