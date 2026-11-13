"""项目路径定位。

目录关系：
scripts/code/common/paths.py
  COMMON_DIR   = scripts/code/common
  CODE_DIR     = scripts/code
  PROJECT_ROOT = scripts
  CONFIG_DIR   = scripts/config
  DEFAULT_CONFIG_FILE = scripts/config/settings.json
"""

from __future__ import annotations

from pathlib import Path

COMMON_DIR = Path(__file__).resolve().parent
CODE_DIR = COMMON_DIR.parent
PROJECT_ROOT = CODE_DIR.parent
CONFIG_DIR = PROJECT_ROOT / "config"
DEFAULT_CONFIG_FILE = CONFIG_DIR / "settings.json"