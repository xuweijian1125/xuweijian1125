"""项目路径定位。

目录关系：
scripts/code/common/paths.py
  COMMON_DIR   = scripts/code/common
  CODE_DIR     = scripts/code
  PROJECT_ROOT = scripts
  CONFIG_DIR   = scripts/config
  DEFAULT_CONFIG_FILE = scripts/config/settings.json

两融数据目录（在项目外）由 get_margin_dir() 统一给出，
不再在各模块硬编码盘符路径。
"""

from __future__ import annotations

import os
from pathlib import Path

COMMON_DIR = Path(__file__).resolve().parent
CODE_DIR = COMMON_DIR.parent
PROJECT_ROOT = CODE_DIR.parent
CONFIG_DIR = PROJECT_ROOT / "config"
DEFAULT_CONFIG_FILE = CONFIG_DIR / "settings.json"

# 两融数据目录名（相对项目根的上两级，即与项目同级的工作区）
MARGIN_DIR_NAME = "融资融券数据"


def get_margin_dir() -> Path:
    """定位两融数据目录，按优先级取第一个有效来源。

    优先级：
      1. 环境变量 OPTION_MARGIN_DIR（便于临时切换/测试）
      2. settings.json 的 mechanism.margin_dir（此前该项是声明性的、不生效）
      3. 默认：项目根上两级 / 融资融券数据

    刻意不抛异常：本函数会被模块顶层调用，且 update_map.py 会 exec 顶层，
    配置损坏不应导致架构文档生成失败。读不到配置就回落默认值。
    """
    env = os.environ.get("OPTION_MARGIN_DIR", "").strip()
    if env:
        return Path(env)

    try:
        from common.config import load_settings
        s = load_settings()
        cfg = (s.get("mechanism", {}) or {}).get("margin_dir", "")
        if cfg and str(cfg).strip():
            return Path(str(cfg).strip())
    except Exception:
        pass

    # PROJECT_ROOT = .../project/scripts → 上两级 = 工作区根
    return PROJECT_ROOT.parent.parent / MARGIN_DIR_NAME