"""columns.py — 特征表列名注册与防撞名校验（v0.1.1，2026-11-29）。
从"空占位"升级为可用模块，目的：把列名撞名从"靠文档自觉"
变成"写列前机制校验"。现状 features_history 有 121 列 / 43 个前缀，
其中 near_*/mid_*/far_*/last_* 四套高度相似，新增时最易静默覆盖。

**两个入口，语义不同（调用前务必区分）**：
- `find_collisions(existing, new)` → **只返回名单，不抛异常**（查询式）；
- `check_new_columns(existing, new)` → **撞名抛 ColumnCollision**（守卫式）。

生产落列点用哪个：
- `03.append_history` 用的是 **find_collisions**，撞名只打印告警、**不阻断写入**
  ——因为历史主表被 04/05/05b/06/07 全链依赖，中断写入的代价高于一次告警。
- `check_new_columns` 供**单测与脚本内自检**使用（要立即失败的地方）。

设计原则：
- **不改变任何现有计算**，只提供校验工具；
- 只做"发现与拒绝"，不做自动改名（改名会改变下游依赖，须人工决策）；
- 前缀相似不误报（near_atm_iv 与 far_atm_iv 并存属正常）。

用法：
    # 生产：告警不阻断
    from common.columns import find_collisions, unknown_prefix_columns
    hits = find_collisions(hist.columns, new_cols)   # [] 表示无撞名
    # 自检：撞名即失败
    from common.columns import check_new_columns
    check_new_columns(existing_cols, ["near_atm_iv"])   # 抛 ColumnCollision
"""
from __future__ import annotations

from typing import Iterable, Sequence

SCRIPT_VERSION = "0.1.1"

MODULE_INFO = {
    "name": "common/columns.py",
    "version": "0.1.1",
    "inputs": ["既有列名集合", "待新增列名列表"],
    "outputs": ["校验结果 / 抛 ColumnCollision"],
    "key_functions": ["check_new_columns", "find_collisions", "FEATURE_PREFIXES"],
    "preserved_features": [
        "只校验不改名，不介入任何计算",
        "完全同名即报错，防静默覆盖",
        "前缀相似但不同名不报错（属正常设计）",
    ],
    "known_pitfalls": [
        "本模块不强制接入：02/03 需显式调用 check_new_columns 才生效",
        "FEATURE_PREFIXES 是快照清单，新增前缀需同步更新此常量",
        "v0.1.1(P5/N1): 新增 box 前缀（现货箱体 box_state/box_band_pct/box_days/"
        "box_amp_pred/box_life_pred/box_conf），与 03.compute_box_features 同循环注册",
    ],
}

# 已知前缀（按语义分组，来源：features_history 实测 121 列 / 43 前缀）。
# v0.1.2（2026-11-29）：此前清单只写 38 项且与实际不符（含已不存在的
# ret/oi/mech/sample/cold，缺 close/amount/put/call/max/verdict/divergence
# 等 10 项），导致对现有列误报"未知前缀"——变成噪音而非护栏。
# 现按实际数据对齐，并由 tests/test_columns_registry.py 的
# test_prefixes_match_actual_data 兜底：清单与真实列前缀不一致即测试失败。
FEATURE_PREFIXES = (
    # 期权结构四套（最易混淆）
    "near", "mid", "far", "last",
    # 现货行情与资金
    "close", "chg", "amount", "ret5", "ret20", "ret60",
    "volratio", "turnover", "mainnet", "ma5dist", "updays",
    "share", "shape",
    # 期权聚合与结构
    "atm", "hv", "iv", "pcr", "gex", "dist", "wall", "skew", "term",
    "put", "call", "max", "divergence", "verdict",
    # 代理与机制
    "proxy", "mech",
    # 两融
    "margin",
    # 现货箱体（P5/N1）
    "box",
    # 元数据
    "code", "name", "date", "rf", "direction", "has", "all", "n",
    "script", "run",
    # 预留：当前 features_history 尚未产出，但属已知语义组，不算未知前缀
    "sample", "cold", "mech",
)


class ColumnCollision(ValueError):
    """新增列与既有列完全同名——会静默覆盖，属错误。"""


def find_collisions(existing: Iterable[str],
                    new: Sequence[str]) -> list[str]:
    """返回 new 中与 existing 完全同名的列。"""
    ex = set(existing)
    return [c for c in new if c in ex]


def check_new_columns(existing: Iterable[str], new: Sequence[str]) -> None:
    """落列前校验：完全同名即抛 ColumnCollision，不做自动改名。

    只拦"完全同名"这一种确定的错误；前缀相似属正常设计（如
    near_atm_iv 与 far_atm_iv），不误报。
    """
    hits = find_collisions(existing, new)
    if hits:
        raise ColumnCollision(
            f"新增列与既有列撞名（会静默覆盖）: {hits}；"
            f"请先确认是否复制粘贴未改名，或改用具区分度的列名")
    # 新增列内部自查：同一批里重复
    dup = [c for c in set(new) if list(new).count(c) > 1]
    if dup:
        raise ColumnCollision(f"同一批新增列内部重复: {dup}")


def unknown_prefix_columns(cols: Iterable[str]) -> list[str]:
    """找出前缀不在 FEATURE_PREFIXES 清单里的列（提示用，不阻断）。

    新列若带全新前缀，说明 FEATURE_PREFIXES 需同步更新（技术债跟踪）。
    """
    out = []
    for c in cols:
        head = c.split("_")[0]
        if head not in FEATURE_PREFIXES and not c.startswith("_"):
            out.append(c)
    return out