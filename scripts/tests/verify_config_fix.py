"""验证配置治理修复：参数真正生效 + 坏配置不再静默回退。

用临时配置文件测试，不修改项目真实 settings.json。
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

CODE = Path(__file__).resolve().parents[1] / "code"
sys.path.insert(0, str(CODE))

from common.config import (  # noqa: E402
    ConfigError, load_settings, load_settings_strict, get_threshold,
)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def main():
    print("=" * 70)
    print("配置治理修复验证")
    print("=" * 70)
    tmp = Path(tempfile.mkdtemp())
    checks = []

    # --- 1. 严格加载：坏 JSON 必须抛错 ---
    bad = tmp / "bad.json"
    bad.write_text('{"thresholds": {"min_sample": 60,}}', encoding="utf-8")  # 尾逗号
    try:
        load_settings_strict(bad)
        checks.append(("坏 JSON 严格加载抛 ConfigError", False))
        print("\n[1] 坏 JSON: 未抛错 <- 不符合预期")
    except ConfigError as e:
        checks.append(("坏 JSON 严格加载抛 ConfigError", True))
        print(f"\n[1] 坏 JSON 严格加载: 已抛 ConfigError")
        print(f"    {str(e).splitlines()[0]}")

    # --- 2. 宽松加载：坏 JSON 回退但不崩（update_map 依赖此行为）---
    s = load_settings(bad)
    ok_loose = get_threshold(s, "min_sample") == 60
    checks.append(("坏 JSON 宽松加载回退默认值（不崩）", ok_loose))
    print(f"\n[2] 坏 JSON 宽松加载: min_sample={get_threshold(s,'min_sample')} (默认 60)")

    # --- 3. 配置真正生效：改 windows/min_sample 应被 04 读到 ---
    good = tmp / "good.json"
    good.write_text(json.dumps({
        "thresholds": {"windows": [30, 90], "main_window": 90, "min_sample": 30,
                       "min_days_for_group": 45, "min_days_for_regression": 90,
                       "min_days_for_walkforward": 150, "horizons": [3, 10]},
        "market": {"code": "510300"},
        "pricing": {"risk_free_rate": 0.03, "dividend_yield": 0.01},
    }), encoding="utf-8")

    import common.config as cc
    orig = cc.DEFAULT_CONFIG_FILE
    cc.DEFAULT_CONFIG_FILE = good
    try:
        m04 = load("p04", CODE / "04_percentile.py")
        m04._load_thresholds(strict=True)
        ok04 = (m04.WINDOWS == [30, 90] and m04.MAIN_WINDOW == 90 and m04.MIN_SAMPLE == 30)
        checks.append(("04 窗口/门槛从配置生效", ok04))
        print(f"\n[3] 04: WINDOWS={m04.WINDOWS} MAIN={m04.MAIN_WINDOW} MIN_SAMPLE={m04.MIN_SAMPLE}")

        m05 = load("p05", CODE / "05_validate_leadlag.py")
        m05._load_thresholds(strict=True)
        ok05 = (m05.MIN_DAYS_FOR_GROUP == 45 and m05.MIN_DAYS_FOR_REGRESSION == 90
                and m05.MIN_DAYS_FOR_WALKFORWARD == 150 and m05.HORIZONS == [3, 10]
                and m05.MARKET_CODE == "510300"
                and "fwd_ret_3d" in m05.TARGETS)
        checks.append(("05 门槛/窗口/基准从配置生效", ok05))
        print(f"[4] 05: group={m05.MIN_DAYS_FOR_GROUP} reg={m05.MIN_DAYS_FOR_REGRESSION} "
              f"wf={m05.MIN_DAYS_FOR_WALKFORWARD}")
        print(f"       HORIZONS={m05.HORIZONS} MARKET={m05.MARKET_CODE} "
              f"TARGETS含fwd_ret_3d={'fwd_ret_3d' in m05.TARGETS}")

        m02 = load("p02", CODE / "02_compute_indicators.py")
        m02._load_pricing_params(strict=True)
        ok02 = abs(m02.RISK_FREE_RATE - 0.03) < 1e-12 and abs(m02.DIVIDEND_YIELD - 0.01) < 1e-12
        checks.append(("02 利率/分红率从配置生效", ok02))
        print(f"[5] 02: r={m02.RISK_FREE_RATE} q={m02.DIVIDEND_YIELD}")

        # --- 6. 业务入口遇到坏配置必须失败 ---
        cc.DEFAULT_CONFIG_FILE = bad
        m04b = load("p04b", CODE / "04_percentile.py")
        try:
            m04b._load_thresholds(strict=True)
            checks.append(("04 业务入口遇坏配置阻断", False))
        except ConfigError:
            checks.append(("04 业务入口遇坏配置阻断", True))
        print(f"\n[6] 04 业务入口遇坏配置: 已阻断")
    finally:
        cc.DEFAULT_CONFIG_FILE = orig

    print("\n" + "-" * 70)
    for name, ok in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}")
    print("-" * 70)
    all_ok = all(ok for _, ok in checks)
    print(f"总体: {'PASS' if all_ok else 'FAIL'}  ({sum(1 for _,o in checks if o)}/{len(checks)})")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
