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


# ---- 真实项目根解析（2026-12-25 批次2-2）----

def get_project_root() -> Path:
    """真实项目根（scripts/），按优先级取第一个有效来源。

    优先级：
      1. 环境变量 OPTION_PROJECT_ROOT，**且其下确有 code/ 与 releases/current.txt**
      2. 从本模块 PROJECT_ROOT 向上探测：第一个同时含 code/ 与 releases/current.txt 的祖先
      3. 兜底：本模块 PROJECT_ROOT（由 __file__ 推算）

    为什么需要这个函数：update_map.py / export_structure.py 等工具脚本原先用
    `SCRIPT_DIR.parent` 当项目根。从 releases/<版本>/code/ 副本运行时会算出
    releases/<版本>/ ⇒ 在版本副本里**新建第二份 SYSTEM_MAP.md 与 工作区/**，
    与真实根那份分叉，且分叉出来的那份永远不会被体检发现（双目录检查只比 .py）。

    判据为什么用「code/ + releases/current.txt」双条件：releases/<版本>/ 下
    同样有 code/，单看 code/ 会把副本根误判为项目根；而副本根下没有
    releases/current.txt。双条件对以下三种场景都回到真实根：
      · 从 code/ 运行（PROJECT_ROOT 本就是真实根）
      · 从 releases/<版本>/code/ 运行（向上探测命中 scripts/）
      · OPTION_PROJECT_ROOT 被误设成副本根（第 1 步校验不过，落到第 2 步）

    刻意不抛异常、不建目录：与 get_margin_dir / get_long_history_dir 同口径——
    本函数会被工具脚本在**模块顶层**调用，一旦抛异常脚本连 import 都过不去。
    """
    def _is_project_root(p: Path) -> bool:
        return (p / "code").is_dir() and (p / "releases" / "current.txt").is_file()

    env = os.environ.get("OPTION_PROJECT_ROOT", "").strip()
    if env:
        cand = Path(env)
        if _is_project_root(cand):
            return cand
        # env 指向副本根或无效路径时不直接采信，继续向上探测（与
        # get_long_history_dir 对「env 误设」场景的处理口径一致）。
        for anc in cand.parents:
            if _is_project_root(anc):
                return anc

    if _is_project_root(PROJECT_ROOT):
        return PROJECT_ROOT
    for anc in PROJECT_ROOT.parents:
        if _is_project_root(anc):
            return anc
    return PROJECT_ROOT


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

# ---- 长历史数据目录（2026-12-25 批3 接线：data/long_history 只读资产）----

LONG_HISTORY_SUBPATH = ("data", "long_history")


def get_long_history_dir() -> Path:
    """定位长历史（11 年 IV 序列）目录，按优先级取第一个有效来源。

    优先级：
      1. 环境变量 OPTION_LONG_HISTORY_DIR（便于临时切换/测试）
      2. 候选根 + 向上探测（与 get_margin_dir 同范式）：
         候选根依次试 OPTION_PROJECT_ROOT、本模块 PROJECT_ROOT，
         对每个根先看其下 data/long_history 是否存在，再沿祖先向上探测。
         ★为什么必须探测：本模块 PROJECT_ROOT 由 __file__ 推算，发布副本
           运行时指向 releases/<版本>/，而实测该目录下只有 data/rates、
           没有 data/long_history；OPTION_PROJECT_ROOT 也可能被设成副本根。
           向上探测能让 releases/<版本> → releases → scripts 命中真实数据，
           对「发布副本运行」和「env 误设」两种场景都成立。
      3. 兜底：OPTION_PROJECT_ROOT（无则 PROJECT_ROOT）/ data / long_history，
         即使不存在也返回该标准路径，由调用方决定降级。

    刻意不抛异常、也不建目录：与 get_margin_dir 同口径——本函数会被脚本
    模块顶层调用，且长历史按 README §四.2 是**只读资产**，任何情况下都
    不应由路径解析函数去创建或写入它。is_dir() 仅做只读存在性判断。
    """
    env = os.environ.get("OPTION_LONG_HISTORY_DIR", "").strip()
    if env:
        return Path(env)

    root_env = os.environ.get("OPTION_PROJECT_ROOT", "").strip()
    roots = []
    if root_env:
        roots.append(Path(root_env))
    roots.append(PROJECT_ROOT)

    for r in roots:
        cand = r.joinpath(*LONG_HISTORY_SUBPATH)
        if cand.is_dir():
            return cand
        for anc in r.parents:
            cand2 = anc.joinpath(*LONG_HISTORY_SUBPATH)
            if cand2.is_dir():
                return cand2

    base = Path(root_env) if root_env else PROJECT_ROOT
    return base.joinpath(*LONG_HISTORY_SUBPATH)


# ---- 报告输出目录（2026-12-24 迁移：给人看的报告统一落到「日报」文件夹）----

REPORT_ROOT_NAME = "日报"
REPORT_SUBDIR = "期权观测系统"
REPORTS_DIR_NAME = "归档"
LATEST_REPORTS_DIR_NAME = "最新"


def _ensure_dir(p):
    """建目录，失败只提示不抛。

    与 get_margin_dir 同口径：本模块函数会被各报告脚本在**模块顶层**调用
    （DEFAULT_REPORTS_DIR = str(get_reports_dir(PROJECT_ROOT))），
    一旦抛异常整个脚本连 import 都过不去。目录建不出来时返回原路径，
    让调用方在自己的 write_text 处报真实错误，而不是在 import 期炸掉。
    """
    try:
        Path(p).mkdir(parents=True, exist_ok=True)
    except Exception as e:
        print(f"[提示] 报告目录创建失败（{type(e).__name__}）: {p}")
    return Path(p)


def _find_report_root(project_root):
    """向上探测名为「日报」的祖先同级目录，找不到返回 None。

    ★刻意不以本模块的 PROJECT_ROOT 兜底：该值由 __file__ 推算，发布副本运行时
    指向 releases/<版本>/，用它兜底会把报告写进版本目录里。

    project_root 由调用方传入——各报告脚本的 PROJECT_ROOT 优先读
    OPTION_PROJECT_ROOT（口径正确），本模块不读该 env，故必须由调用方给。
    探测失败即回落调用方既有默认值，向后兼容。

    测试隔离：夹具的假树/tmp_path 祖先里没有「日报」，自动走回落分支，
    不会把测试报告写进真实日报目录。
    """
    for anc in Path(project_root).parents:
        cand = anc / REPORT_ROOT_NAME
        if cand.is_dir():
            return cand
    return None


def get_reports_dir(project_root=None):
    """报告归档目录（按日期留存的 daily_report_*.md / b2b_report_*.md 等）。

    优先级：env OPTION_REPORTS_DIR > 探测「日报」 > project_root/reports（兼容）。
    """
    env = os.environ.get("OPTION_REPORTS_DIR", "").strip()
    if env:
        return _ensure_dir(Path(env))
    pr = Path(project_root) if project_root else PROJECT_ROOT
    root = _find_report_root(pr)
    if root is not None:
        return _ensure_dir(root / REPORT_SUBDIR / REPORTS_DIR_NAME)
    return _ensure_dir(pr / "reports")


def get_latest_reports_dir(project_root=None):
    """「最新*」报告目录——给人看的那批，含 md/pdf/png。

    优先级：env OPTION_LATEST_REPORTS_DIR > 探测「日报」 > project_root（兼容旧根目录行为）。
    """
    env = os.environ.get("OPTION_LATEST_REPORTS_DIR", "").strip()
    if env:
        return _ensure_dir(Path(env))
    pr = Path(project_root) if project_root else PROJECT_ROOT
    root = _find_report_root(pr)
    if root is not None:
        return _ensure_dir(root / REPORT_SUBDIR / LATEST_REPORTS_DIR_NAME)
    return _ensure_dir(pr)
