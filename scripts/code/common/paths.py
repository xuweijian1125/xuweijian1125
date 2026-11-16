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
      2. settings.json 的 mechanism.margin_dir
      3. 自动探测：沿目录树向上找第一个包含 MARGIN_DIR_NAME 的祖先目录
      4. 兜底：PROJECT_ROOT 上四级 / MARGIN_DIR_NAME（并提示未探测到）

    为什么用「向上探测」而不是固定层级：
    项目可能被放在不同深度的目录下（例如带「测试」一层的备份副本），
    固定 parent.parent 会在层级不同的部署中算出错误路径，
    导致配置缺失时找不到数据目录。向上探测对任意嵌套深度都成立。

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

    # 向上探测：找到第一个含目标目录名的祖先
    for anc in PROJECT_ROOT.parents:
        cand = anc / MARGIN_DIR_NAME
        if cand.is_dir():
            return cand

    # 兜底：沿用固定层级（对应标准部署 .../<工作区>/<项目>/project/scripts）
    try:
        fallback = PROJECT_ROOT.parents[3] / MARGIN_DIR_NAME
    except IndexError:
        fallback = PROJECT_ROOT.parent / MARGIN_DIR_NAME
    if not getattr(get_margin_dir, "_warned", False):
        get_margin_dir._warned = True
        print(f"[提示] 未探测到「{MARGIN_DIR_NAME}」目录，回退到: {fallback}")
        print("       可在 config/settings.json 的 mechanism.margin_dir 中指定实际位置。")
    return fallback