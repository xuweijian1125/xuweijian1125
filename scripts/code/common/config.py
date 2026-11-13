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
        "max_null_rate": 0.30,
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