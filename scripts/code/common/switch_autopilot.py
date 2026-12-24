"""common/switch_autopilot.py (v0.1.0) — 开关自动治理 + 变更告知通报。

用户要求（2026-11-23）：
  「所有开关属性设置当达到开启条件时自动开启，但开启的同时出一个告知通报，
    让我知道哪些功能被开启了或者切换成什么样了。进度自动化但需要告知。」

设计原则：
1. **只自动化有客观开启条件的开关**，纯偏好/需人决策的数值不自动改。
2. **每次自动变更必须写通报**：改了什么、从什么到什么、依据什么条件、
   影响什么、如何回退。通报落盘 + 控制台打印，绝不静默切换。
3. **可回退**：改配置前备份 settings.json.bak；通报里写明回退方法。
4. **幂等**：已开启的不重复通报；条件不满足不动。
5. **失败不阻断**：任何异常只提示，不影响主流程出日报。

开关分类（2026-11-23 全量清点，共 7 项）：
  可自动化：
    mechanism.deleverage_use_percentile — 两融去杠杆改用自身历史分位口径
      开启条件：该标的 margin_deleverage_5d_pct 有 ≥MIN_VALID 个有效值
  已开启无需动：
    mechanism.enabled = true（机制层总闸）
  死开关（不可开，开了会坏）：
    display.use_direction_v2 — 03 从未产出 direction_*_v2 列
    scorecard.use_gex_std_v2 — 代码中已无对应实现
  纯偏好（无客观条件）：
    display.term_style — 术语文案风格
  需人决策的数值（非布尔）：
    pricing.risk_free_rate / dividend_yield — 真实利率需用户给定
    mechanism.deleverage_veto — 阈值须经统计验证后再调
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
from .paths import get_reports_dir, get_latest_reports_dir

SCRIPT_VERSION = "0.1.0"

SCRIPT_DIR = Path(__file__).resolve().parent          # code/common
CODE_DIR = SCRIPT_DIR.parent                          # code
PROJECT_ROOT = CODE_DIR.parent                        # scripts
CONFIG_FILE = PROJECT_ROOT / "config" / "settings.json"
NOTICE_DIR = get_reports_dir(PROJECT_ROOT) / "开关变更通报"
LATEST_NOTICE = get_latest_reports_dir(PROJECT_ROOT) / "最新开关变更通报.md"

# 分位口径开启门槛：与 04 的 _pct_of 最小有效样本一致
MIN_VALID_PCT = 10

MODULE_INFO = {
    "name": "common/switch_autopilot.py",
    "version": "0.1.0",
    "inputs": ["config/settings.json", "data/features/features_pct_{date}.parquet"],
    "outputs": ["日报/期权观测系统/归档/开关变更通报/{date}.md", "日报/期权观测系统/最新/最新开关变更通报.md",
               "config/settings.json（仅在达条件时改，改前备份 .bak）"],
    "key_functions": ["run_autopilot", "inventory", "_check_deleverage_percentile"],
    "preserved_features": [
        "只自动化有客观条件的开关，偏好与需人决策数值不动",
        "每次变更必出通报：改了什么/依据/影响/如何回退",
        "改配置前备份 settings.json.bak，可回退",
        "幂等：已开启不重复通报",
        "任何异常只提示不阻断主流程",
    ],
    "known_pitfalls": [
        "死开关 use_direction_v2 / use_gex_std_v2 不得自动开启，对应列/实现不存在",
        "分位口径是逐标的生效：整体开关开启后，只有分位可用的标的才实际切换",
        "通报必须落盘，不能只打印——用户可能不看控制台",
    ],
}


def _load_cfg() -> Dict[str, Any]:
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def _save_cfg(cfg: Dict[str, Any]) -> None:
    """写配置前备份，保证可回退。"""
    if CONFIG_FILE.exists():
        shutil.copy2(CONFIG_FILE, CONFIG_FILE.with_suffix(".json.bak"))
    CONFIG_FILE.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _latest_pct_file(data_date: Optional[str]) -> Optional[Path]:
    feat = PROJECT_ROOT / "data" / "features"
    if data_date:
        p = feat / f"features_pct_{data_date}.parquet"
        return p if p.exists() else None
    cands = sorted(feat.glob("features_pct_*.parquet"))
    return cands[-1] if cands else None


def _check_deleverage_percentile(cfg: Dict[str, Any],
                                 data_date: Optional[str]) -> Optional[Dict[str, Any]]:
    """按用户真实性原则（2026-11-23）：**永不自动开启**分位判定口径。

    原则：稀有小概率事件是环境的真实面貌，系统职责是如实记录，
    而不是调阈值/换口径把信号变常见。分位口径会把判定锚从固定绝对值
    （-9%）变成随滚动窗口漂移的相对值，既稀释单信号信息量（实测触发
    频率 10.32%→33.33%），又破坏结论跨期可比性（有效期持久性）。
    故判定层保留固定绝对锚；分位只作**展示/研究**列（04 仍产出），
    不参与否决/打分。此开关退出自动化，返回 None。
    """
    return None


def inventory(cfg: Dict[str, Any]) -> List[Dict[str, str]]:
    """全量开关清点（供通报与看板展示，说明每项为何不自动化）。"""
    disp = cfg.get("display", {}) or {}
    sc = cfg.get("scorecard", {}) or {}
    mech = cfg.get("mechanism", {}) or {}
    pricing = cfg.get("pricing", {}) or {}
    return [
        {"key": "mechanism.enabled", "value": str(mech.get("enabled", True)),
         "kind": "总闸", "auto": "已开启，无需自动化"},
        {"key": "mechanism.deleverage_use_percentile",
         "value": str(mech.get("deleverage_use_percentile", False)),
         "kind": "仅展示/研究",
         "auto": "⏸ 不自动开启（真实性原则）：判定保留固定绝对锚 -9%，"
                 "稀有小概率事件如实记录、不调阈凑信号；分位只作展示列，"
                 "不参与否决/打分，避免漂移锚破坏跨期可比性"},
        {"key": "display.use_direction_v2", "value": str(disp.get("use_direction_v2", False)),
         "kind": "待开发（空转）",
         "auto": "⏸ 不开启，只判进度：03 未产出 direction_*_v2 列，"
                 "开了会 fallback 读旧列（无效果，不报错）；实现落地后出提示公告"},
        {"key": "scorecard.use_gex_std_v2", "value": str(sc.get("use_gex_std_v2", False)),
         "kind": "待开发（空转）",
         "auto": "⏸ 不开启，只判进度：代码中无对应实现，开了无效果；"
                 "实现落地后出提示公告"},
        {"key": "display.term_style", "value": str(disp.get("term_style", "weather")),
         "kind": "文案偏好", "auto": "❌ 不自动：无客观开启条件，属个人偏好"},
        {"key": "pricing.risk_free_rate", "value": str(pricing.get("risk_free_rate", 0.0)),
         "kind": "估算兜底值",
         "auto": "ℹ️ 角色已变（v0.2.38）：verified 日 02 自动用真实验证利率；"
                 "此值仅作未验证日的兜底，无需手动给定。设非0只影响未来估算日"},
        {"key": "mechanism.deleverage_veto", "value": str(mech.get("deleverage_veto", 0.6)),
         "kind": "阈值参数",
         "auto": "⚠️ 需验证：应经 05 统计检验后再调，不自动改。"
                 "且与分位口径耦合——触发条件决定信号频率，进而决定打分样本量与有效期；"
                 "改口径/改阈值必须连同触发频率一起评估，不得单独切换"},
    ]


def check_pending_switches(data_date: Optional[str] = None) -> List[Dict[str, Any]]:
    """两个待开发开关的**进度判断**：只探测、只提示，**永不开启**。

    用户要求（2026-11-23）：当前不做开动，只在开关处做进度判断，
    达到可开启条件时给出「可进入下一步开发阶段」的提示公告。

    可开启条件 = 对应实现真正落地（不是配置值变了）：
      display.use_direction_v2  → 03 产出 direction_tag_v2/direction_score_v2
                                  列，且历史表里能读到非空值
      scorecard.use_gex_std_v2  → 07 出现 gex_std_v2 的实际取列实现
                                  （如 _get_gex_std_col 函数或对该列的引用）
    """
    out: List[Dict[str, Any]] = []
    code = CODE_DIR
    hist = PROJECT_ROOT / "data" / "features" / "features_history.parquet"

    # ① direction v2：需要 03 真的产出 v2 列
    try:
        src03 = (code / "03_spot_features.py").read_text(encoding="utf-8")
        produces = ("direction_tag_v2" in src03) or ("direction_score_v2" in src03)
        has_data = False
        if hist.exists():
            h = pd.read_parquet(hist)
            for c in ("direction_tag_v2", "direction_score_v2"):
                if c in h.columns and h[c].notna().any():
                    has_data = True
                    break
        ready = produces and has_data
        out.append({
            "key": "display.use_direction_v2",
            "name": "方向分 v2 口径",
            "scope": "日报各标的的方向标签（偏强/偏弱/中性）与方向分 -5~+5",
            "ready": ready,
            "progress": f"03 产出 v2 列：{'是' if produces else '否'}；"
                        f"历史表有非空 v2 数据：{'是' if has_data else '否'}",
            "next_step": "在 03 实现 direction_score_v2 算法并落列 → 全量回填 → "
                         "对照新旧方向分差异 → 确认后再开启开关",
            "current_behavior": "当前开启也无效果：06 的 _get_direction_tag 读不到 v2 列会 "
                                "fallback 读旧列（不报错，纯空转）",
        })
    except Exception as e:
        out.append({"key": "display.use_direction_v2", "name": "方向分 v2 口径",
                    "ready": False, "progress": f"探测失败: {type(e).__name__}",
                    "scope": "", "next_step": "", "current_behavior": ""})

    # ② gex_std v2：需要 07 真的有取 v2 列的实现
    try:
        src07 = (code / "07_scorecard.py").read_text(encoding="utf-8")
        impl = ("gex_std_v2" in src07) or ("_get_gex_std_col" in src07)
        has_col = False
        if hist.exists():
            h = pd.read_parquet(hist)
            has_col = "gex_std_v2" in h.columns and h["gex_std_v2"].notna().any()
        ready = impl and has_col
        out.append({
            "key": "scorecard.use_gex_std_v2",
            "name": "GEX 标准差 v2 口径",
            "scope": "07 评分卡 gex_std 维度（正GEX压波动/负GEX放大波动 的命中率）",
            "ready": ready,
            "progress": f"07 有 v2 取列实现：{'是' if impl else '否'}；"
                        f"历史表有非空 gex_std_v2：{'是' if has_col else '否'}",
            "next_step": "在 04/03 定义并落 gex_std_v2 列 → 07 增加取列分支 → "
                         "全量回填 → 对照新旧命中率 → 确认后再开启开关",
            "current_behavior": "当前开启也无效果：代码中无任何实现引用该开关（纯空转）",
        })
    except Exception as e:
        out.append({"key": "scorecard.use_gex_std_v2", "name": "GEX 标准差 v2 口径",
                    "ready": False, "progress": f"探测失败: {type(e).__name__}",
                    "scope": "", "next_step": "", "current_behavior": ""})
    return out


def _write_pending_notice(items: List[Dict[str, Any]],
                          data_date: Optional[str]) -> None:
    """达标项出「可进入下一步开发阶段」提示公告（落盘+打印）。"""
    ready = [x for x in items if x.get("ready")]
    if not ready:
        return
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tag = data_date or datetime.now().strftime("%Y%m%d")
    L = [f"# 待开发开关·进度达标提示 {tag}\n",
         f"> 生成时间：{stamp}",
         "> 由 common/switch_autopilot.py 自动探测。**开关未被开启**，仅提示可进入下一步开发。\n",
         "## 已达可开启条件的开关\n"]
    for i, x in enumerate(ready, 1):
        L.append(f"### {i}. {x['name']}（`{x['key']}`）\n")
        L.append(f"- **影响功能**：{x['scope']}")
        L.append(f"- **进度**：{x['progress']}")
        L.append(f"- **建议下一步**：{x['next_step']}")
        L.append(f"- **注意**：本次**未自动开启**，需你确认后再置 true。\n")
    L.append("## 说明\n")
    L.append("- 这两个开关对应的 v2 口径属「设计未落地」，此前开启为空转（无效果、不报错）。")
    L.append("- 探测到达标只说明**实现与数据已就位**，是否切换口径仍由你决定。")
    content = "\n".join(L)
    try:
        NOTICE_DIR.mkdir(parents=True, exist_ok=True)
        (NOTICE_DIR / f"待开发开关达标_{tag}.md").write_text(content, encoding="utf-8")
        (get_latest_reports_dir(PROJECT_ROOT) / "最新待开发开关提示.md").write_text(content, encoding="utf-8")
    except Exception as e:
        print(f"[提示] 达标公告落盘失败: {type(e).__name__}: {e}")
    print("\n" + "*" * 62)
    print("  [待开发开关·进度达标] 以下功能可进入下一步开发阶段（开关未开启）：")
    for x in ready:
        print(f"    · {x['name']}  ({x['key']})")
        print(f"      下一步：{x['next_step']}")
    print(f"  详情见：{get_latest_reports_dir(PROJECT_ROOT) / '最新待开发开关提示.md'}")
    print("*" * 62 + "\n")


def run_autopilot(data_date: Optional[str] = None,
                  dry_run: bool = False) -> List[Dict[str, Any]]:
    """检查所有可自动化开关；达条件则开启并出通报。返回变更列表。

    另外对两个待开发开关做进度判断（永不开启），达标则出提示公告。
    """
    # 待开发开关：只判进度、只提示，绝不开启
    try:
        _write_pending_notice(check_pending_switches(data_date), data_date)
    except Exception as e:
        print(f"[提示] 待开发开关进度探测失败（跳过）: {type(e).__name__}: {e}")

    changes: List[Dict[str, Any]] = []
    try:
        cfg = _load_cfg()
    except Exception as e:
        print(f"[提示] 开关治理读配置失败（不影响主流程）: {type(e).__name__}: {e}")
        return changes

    try:
        c = _check_deleverage_percentile(cfg, data_date)
        if c:
            changes.append(c)
    except Exception as e:
        print(f"[提示] 分位开关条件检查失败（跳过）: {type(e).__name__}: {e}")

    if not changes:
        return changes

    if not dry_run:
        for c in changes:
            sec, _, key = c["key"].partition(".")
            cfg.setdefault(sec, {})[key] = c["new"]
        try:
            _save_cfg(cfg)
        except Exception as e:
            print(f"[提示] 开关写回失败（本次不生效）: {type(e).__name__}: {e}")
            return []

    _write_notice(changes, cfg, data_date, dry_run)
    return changes


def _write_notice(changes: List[Dict[str, Any]], cfg: Dict[str, Any],
                  data_date: Optional[str], dry_run: bool) -> None:
    """落盘 + 打印告知通报。绝不静默切换。"""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tag = data_date or datetime.now().strftime("%Y%m%d")
    L: List[str] = []
    L.append(f"# 开关自动变更通报 {tag}\n")
    L.append(f"> 生成时间：{stamp}")
    L.append(f"> 模式：{'预演（未真正改配置）' if dry_run else '已自动生效'}")
    L.append("> 本通报由 common/switch_autopilot.py 自动生成。"
             "原则：进度自动化，但每次变更必须告知。\n")
    L.append("## 本次自动变更\n")
    for i, c in enumerate(changes, 1):
        L.append(f"### {i}. {c['name']}\n")
        L.append(f"- **配置项**：`{c['key']}`")
        L.append(f"- **变更**：`{c['old']}` → **`{c['new']}`**")
        L.append(f"- **触发依据**：{c['reason']}")
        L.append(f"- **影响**：{c['effect']}")
        L.append(f"- **如何回退**：{c['rollback']}\n")
    L.append("## 全部开关现状（含未自动化项及原因）\n")
    L.append("| 配置项 | 当前值 | 性质 | 自动化策略 |")
    L.append("|---|---|---|---|")
    for it in inventory(cfg):
        L.append(f"| `{it['key']}` | {it['value']} | {it['kind']} | {it['auto']} |")
    L.append("")
    L.append("## 说明\n")
    L.append("- **死开关**（use_direction_v2 / use_gex_std_v2）对应的列或实现在当前代码中"
             "不存在，自动开启会导致取不到数据，故永久排除在自动化之外。")
    L.append("- **数值类**（真实利率、否决阈值）不是布尔开关，涉及口径变更与历史重跑，"
             "须由你决策，系统不自动改。")
    L.append("- 配置改动前已备份 `config/settings.json.bak`，可随时回退。")
    content = "\n".join(L)

    try:
        NOTICE_DIR.mkdir(parents=True, exist_ok=True)
        (NOTICE_DIR / f"开关变更_{tag}.md").write_text(content, encoding="utf-8")
        LATEST_NOTICE.write_text(content, encoding="utf-8")
    except Exception as e:
        print(f"[提示] 通报落盘失败: {type(e).__name__}: {e}")

    print("\n" + "!" * 62)
    print("  [开关自动变更通报] 以下功能已自动开启/切换：")
    for c in changes:
        print(f"    · {c['name']}")
        print(f"      {c['key']}: {c['old']} -> {c['new']}")
        print(f"      依据：{c['reason']}")
    print(f"  详情与回退方法见：{LATEST_NOTICE}")
    print("!" * 62 + "\n")
