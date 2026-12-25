"""配置读取。使用 JSON，避免引入 PyYAML 依赖。

四期版本：
- load_settings 带 try/except，配置损坏时回默认值并打印警告；
- 不依赖 config_schema（五期才加）；
- 保证 update_map.py exec 脚本顶层时不会因坏配置崩溃。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, Optional, Union

from .paths import DEFAULT_CONFIG_FILE

DEFAULT_SETTINGS: Dict[str, Any] = {
    "thresholds": {
        "iv_min": 0.0,
        "iv_max": 3.0,
        "strike_min": 1e-06,
        "multiplier_min": 1e-06,
        # ★死配置（2026-12-25 批6-2 核实）：全项目无任何消费者。生效的空值闸是
        # 00_validate.py 的模块常量 MAX_NULL_RATE=0.0；此处仅为口径一致而同步，
        # 改它不影响校验行为。tests/test_config_single_source.py 已锁三处必须相同。
        "max_null_rate": 0.0,
        "max_dup_rate": 0.05,
        "min_rows": 10,
        "min_hv_window": 20,
        "min_contracts_for_skew": 5,
        "gex_halflife_days": 10.0,
        "min_sample": 60,
        "main_window": 252,
        "windows": [60, 120, 252],
        "min_days_for_group": 60,
        "min_days_for_regression": 120,
        "min_days_for_walkforward": 200,
        "horizons": [5, 20],
        "gex_share_min_denom": 1.0,
        "gex_std_min_notional": 1.0,
        "direction_missing_max": 2,
    },
    "market": {"code": "510500"},
    "pricing": {"risk_free_rate": 0.0, "dividend_yield": 0.0},
    "annualization": {"trading_days": 252, "calendar_days": 365},
    "display": {"use_direction_v2": False, "term_style": "weather"},
    "scorecard": {"use_gex_std_v2": False},
    "expected_exclude": ["588080", "159919", "159922", "159901"],
    "no_proxy_codes": ["518880"],
    "prefix_map": {
        "科创50ETF华夏": "588000",
        "科创板50ETF易方达": "588080",
        "沪深300ETF": "159919",
        "中证500ETF": "159922",
        "深证100ETF": "159901",
        "创业板ETF": "159915",
        "500ETF": "510500",
        "300ETF": "510300",
        "50ETF": "510050",
        "科创板50": "588080",
        "科创50": "588000",
    },
    "proxy_weights": {
        "159865": {"510300": 0.60, "510500": 0.20, "159915": 0.20},
        "159611": {"510300": 0.60, "510050": 0.30, "510500": 0.10},
        "159736": {"510300": 0.70, "510050": 0.20, "510500": 0.10},
        "512800": {"510050": 0.70, "510300": 0.30},
        "560280": {"510300": 0.60, "510500": 0.30, "510050": 0.10},
        "159859": {"159915": 0.50, "510300": 0.30, "588000": 0.20},
        "159516": {"588000": 0.70, "510300": 0.20, "159915": 0.10},
        "515210": {"510050": 0.50, "510300": 0.40, "510500": 0.10},
        "560860": {"510300": 0.50, "510500": 0.30, "510050": 0.20},
        "159870": {"510300": 0.60, "510500": 0.30, "510050": 0.10},
        "512200": {"510050": 0.50, "510300": 0.40, "510500": 0.10},
        "512000": {"510300": 0.60, "510050": 0.20, "159915": 0.20},
        "561360": {"510050": 0.70, "510300": 0.30},
        "515220": {"510050": 0.60, "510300": 0.40},
        "515880": {"159915": 0.60, "510300": 0.30, "588000": 0.10},
    },
    "default_proxy": {"510300": 1.0},
    "paths": {"derived_history": "data/features/features_derived_history.parquet"},
}


def _deep_update(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_update(base[k], v)
        else:
            base[k] = v
    return base


def load_settings(path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """宽松加载：配置缺失/损坏时回退默认值并打印警告。

    保留此行为是为了 update_map.py exec 脚本顶层时不因坏配置崩溃。
    业务脚本请改用 load_settings_strict()，避免口径静默漂移。
    """
    result = copy.deepcopy(DEFAULT_SETTINGS)
    p = Path(path) if path is not None else DEFAULT_CONFIG_FILE
    if p.exists():
        try:
            with open(p, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                _deep_update(result, loaded)
        except Exception as e:
            print(f"[警告] 读配置失败，使用默认值: {p} ({e})")
    return result


class ConfigError(RuntimeError):
    """配置文件存在但无法解析/结构非法。"""


def load_settings_strict(path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    """严格加载：配置文件存在但损坏时抛 ConfigError，绝不静默回退。

    为什么需要它：
    2026-11-11 曾因 settings.json 漏一个逗号，整份配置静默回退默认值，
    日报口径漂移却无人察觉。业务脚本必须让这种错误显式失败。

    配置文件「不存在」仍允许回退默认值（首次运行/最小部署场景），
    但会打印明确提示。
    """
    result = copy.deepcopy(DEFAULT_SETTINGS)
    p = Path(path) if path is not None else DEFAULT_CONFIG_FILE
    if not p.exists():
        print(f"[提示] 未找到配置文件，使用内置默认值: {p}")
        return result
    try:
        with open(p, "r", encoding="utf-8") as f:
            loaded = json.load(f)
    except Exception as e:
        raise ConfigError(
            f"配置文件解析失败，已阻断运行（避免口径静默漂移）: {p}\n"
            f"  原因: {e}\n"
            f"  请修复 JSON 语法后重跑。"
        ) from e
    if not isinstance(loaded, dict):
        raise ConfigError(f"配置文件顶层必须是 JSON 对象: {p}")
    _deep_update(result, loaded)
    return result


def get_threshold(settings: Dict[str, Any], key: str, default: Any = None) -> Any:
    """从 thresholds 段取参数，缺失时回落到 DEFAULT_SETTINGS 再回落到 default。"""
    th = settings.get("thresholds", {}) or {}
    if key in th:
        return th[key]
    return DEFAULT_SETTINGS.get("thresholds", {}).get(key, default)