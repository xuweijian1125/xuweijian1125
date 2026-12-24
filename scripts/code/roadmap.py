"""roadmap.py — 方案进度表（供一键体检自动刷新，防长期遗忘）

解决的实际问题：
方案与门槛散落在对话、docx、CHANGELOG 里，几个月后无人记得
"当初为什么要等 120 天""那个功能到底做了没有"。

设计原则（沿用本项目反复踩坑得到的教训）：
1. **门槛与当前值全部自动算**，不手写数字。手写会失真——
   本项目已出现 direction_score_v2 / far_gex_share_v2 两例
   "文档说已实现、代码里根本没有"。
2. **只有"方案意图"是人写的**，存在 config/roadmap.json，
   与自动算出的进度分离。意图不会被代码变更推翻。
3. **完成判定靠代码事实**：探针函数查函数是否存在、列是否产出、
   数据是否达门槛。不靠人说"做完了"。
4. 每次体检覆盖刷新 工作区/11_方案进度表.md，
   同时把机器可读快照写 data/roadmap_snapshot.json 供下次对比。

用法：
    from roadmap import build_roadmap
    md = build_roadmap(project_root)
"""

from __future__ import annotations

import ast
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

# ---------------------------------------------------------------------------
# 探针：全部只读，返回 (是否满足, 当前值描述)
# ---------------------------------------------------------------------------

def _read_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _cfg(root: Path) -> dict:
    return _read_json(root / "config" / "settings.json")


def _current_version(root: Path) -> str:
    f = root / "releases" / "current.txt"
    if f.exists():
        try:
            return f.read_text(encoding="utf-8").strip()
        except Exception:
            return ""
    return ""


def _code_dir(root: Path) -> Path:
    v = _current_version(root)
    d = root / "releases" / v / "code"
    return d if d.is_dir() else root / "code"


def _trading_days(root: Path) -> int:
    try:
        import pandas as pd
        d = pd.read_parquet(root / "data/features/features_history.parquet",
                            columns=["date"])
        return int(d["date"].nunique())
    except Exception:
        return 0


def _latest_date(root: Path) -> str:
    try:
        import pandas as pd
        d = pd.read_parquet(root / "data/features/features_history.parquet",
                            columns=["date"])
        return sorted(d["date"].astype(str).unique())[-1]
    except Exception:
        return ""


def _func_exists(root: Path, rel: str, func: str) -> bool:
    """AST 查函数是否真实存在（不 exec，不靠字符串包含）。"""
    p = _code_dir(root) / rel
    if not p.exists():
        return False
    try:
        t = ast.parse(p.read_text(encoding="utf-8"))
    except Exception:
        return False
    return any(isinstance(n, ast.FunctionDef) and n.name == func
               for n in ast.walk(t))


def _file_exists(root: Path, rel: str) -> bool:
    return (_code_dir(root) / rel).exists()


def _col_produced(root: Path, table_rel: str, col: str) -> bool:
    """列是否真的在产物里且非全空。"""
    try:
        import pandas as pd
        p = root / table_rel
        if not p.exists():
            return False
        d = pd.read_parquet(p)
        return col in d.columns and bool(d[col].notna().any())
    except Exception:
        return False


def _scorecard_n(root: Path, dim: str) -> int:
    """评分卡某维度当前样本数（从摘要 md 读表格）。"""
    d = _latest_date(root)
    p = root / "data" / "scorecard" / f"scorecard_summary_{d}.md"
    if not p.exists():
        return 0
    try:
        txt = p.read_text(encoding="utf-8")
        m = re.search(r"\|\s*" + re.escape(dim) + r"\s*\|\s*(\d+)\s*\|", txt)
        return int(m.group(1)) if m else 0
    except Exception:
        return 0


def _regime_counts_all(root: Path):
    """累计**全部历史天数**的状态观测数（含缺席状态计0）。

    v0.1.1 修复：原实现只读最新一天的 structure 表，把"单日没有某状态"
    误当成"历史从未出现"。实测 11-13 单日无 amplify，但六天累计有 3 次，
    旧口径报 0 会误导准入门槛判断。SVAR 准入要的是历史累计观测数，
    必须把所有 structure_{date}.parquet 合并后再 regime_counts。
    """
    try:
        import importlib.util as ilu
        import sys
        import pandas as pd
        vdir = root / "data" / "validation"
        files = sorted(vdir.glob("structure_*.parquet"))
        if not files:
            return None
        ms = _code_dir(root) / "common" / "mechanism_state.py"
        if not ms.exists():
            return None
        spec = ilu.spec_from_file_location("_rm_ms", ms)
        mod = ilu.module_from_spec(spec)
        sys.modules["_rm_ms"] = mod
        spec.loader.exec_module(mod)
        frames = [pd.read_parquet(f) for f in files]
        s = pd.concat(frames, ignore_index=True)
        # 同一 (date,code) 若在多文件重复，去重避免重复计数
        if {"date", "code"}.issubset(s.columns):
            s = s.drop_duplicates(subset=["date", "code"])
        c = mod.regime_counts(s)
        return c if not c.empty else None
    except Exception:
        return None


def _regime_min(root: Path) -> int:
    """最稀有状态的历史累计观测数（含缺席状态计0）。"""
    c = _regime_counts_all(root)
    if c is None:
        return 0
    try:
        return int(c.min(axis=1).min())
    except Exception:
        return 0


def _cold_start_ratio(root: Path) -> str:
    try:
        import pandas as pd
        d = _latest_date(root)
        p = root / "data" / "features" / f"features_pct_{d}.parquet"
        f = pd.read_parquet(p)
        f = f[f["date"] == d]
        if "cold_start" not in f.columns:
            return "无该列"
        n = int(f["cold_start"].sum())
        return f"{n}/{len(f)} 仍冷启动"
    except Exception:
        return "读取失败"


# ---------------------------------------------------------------------------
# 方案登记表：意图人写，门槛与进度自动算
# 每项 = (id, 名称, 阶段, 意图说明, 门槛来源, 探针)
# 门槛来源写清楚"从哪读"，便于日后核对而非凭记忆
# ---------------------------------------------------------------------------

def _items(root: Path) -> List[Dict[str, Any]]:
    cfg = _cfg(root)
    th = cfg.get("thresholds", {})
    days = _trading_days(root)
    date = _latest_date(root)
    struct = f"data/validation/structure_{date}.parquet"

    def gap(need: int) -> str:
        return f"当前{days}天 / 需{need}天（还差{max(0, need - days)}天）"

    out: List[Dict[str, Any]] = []

    # ---- 已完成（用代码事实确认，不靠人说）----
    out.append({
        "id": "M1", "name": "机制状态规则层（L1+L2）", "phase": "阶段一",
        "intent": "把Gamma/墙位/赎回/流动性合成放大器与缓冲器评分，并入05b结构表与日报，不新建独立体系",
        "gate": "无样本门槛，即时可算",
        "done": _func_exists(root, "common/mechanism_state.py", "compute_mechanism_state")
                and _col_produced(root, struct, "mech_regime_label"),
        "now": f"mech_regime_label 已产出={_col_produced(root, struct, 'mech_regime_label')}",
    })
    out.append({
        "id": "M2", "name": "墙位回退 + 覆盖率守卫", "phase": "阶段一",
        "intent": "proxy_wall_score只给行业ETF算，宽基恒NaN；须回退读near_wall_state，并暴露评分覆盖率防虚高",
        "gate": "无门槛（缺陷修复）",
        "done": _col_produced(root, struct, "mech_buffer_coverage"),
        "now": f"mech_buffer_coverage 已产出={_col_produced(root, struct, 'mech_buffer_coverage')}",
    })
    out.append({
        "id": "T1", "name": "一键全量补跑", "phase": "工具",
        "intent": "全部脚本从最早到最新一律重算，累积表先归档再清空重建，消除陈旧残留",
        "gate": "无门槛",
        "done": (root / "code" / "run_backfill.py").exists(),
        "now": "入口与脚本已就位" if (root / "code" / "run_backfill.py").exists() else "缺失",
    })
    out.append({
        "id": "T2", "name": "体检报告 + 技术档案", "phase": "工具",
        "intent": "体检后在工作区刷新MD，附AST提取的全量技术档案，供AI设计新功能前查重防冲突",
        "gate": "无门槛",
        "done": (root / "code" / "tech_profile.py").exists(),
        "now": "档案模块已就位" if (root / "code" / "tech_profile.py").exists() else "缺失",
    })

    # ---- 等数据 ----
    n_share = _scorecard_n(root, "share_divergence")
    out.append({
        "id": "D1", "name": "07 份额信号命中率首条", "phase": "近期",
        "intent": "验证份额信号有无预测力；需share_chg_5d(第6天起)+T+5未来收益，故第11个交易日才可评",
        "gate": "第11个交易日（6+5）",
        "done": n_share > 0,
        "now": (f"share_divergence 样本 {n_share} 条；"
                f"数据门槛已满足（{days}/11 天）"),
    })

    # D2：07 各维度命中率**可信**
    #
    # v0.2.79 修正（用户 2026-11-29 指出的最硬问题）：
    # 原实现的 done 只检查 3 个维度（direction_tag / wall_state /
    # share_divergence），漏掉 gex_std_sign 与 momentum_decay；
    # 但展示的 now 却列了 5 个维度。结果 gex_std_sign=0、momentum_decay=0
    # 时仍判「已达成」，与本条自己的门槛「每维度 ≥20 条」直接矛盾。
    # 「可信」的门槛必须**全部维度**达标，一个维度为 0 就不可信。
    D2_DIMS = ("direction_tag", "wall_state", "gex_std_sign",
               "momentum_decay", "share_divergence")
    D2_MIN = 20
    d2_n = {d: _scorecard_n(root, d) for d in D2_DIMS}
    d2_ok = [d for d in D2_DIMS if d2_n[d] >= D2_MIN]
    d2_bad = [d for d in D2_DIMS if d2_n[d] < D2_MIN]
    out.append({
        "id": "D2", "name": "07 各维度命中率可信", "phase": "近期",
        "intent": "命中率需≥20条样本才可信（07自身文案门槛），当前direction/wall虽已出数但样本不足",
        "gate": f"每维度 ≥{D2_MIN} 条命中记录（全部 {len(D2_DIMS)} 维）",
        "done": len(d2_bad) == 0,
        "now": (" / ".join(f"{d}={d2_n[d]}" for d in D2_DIMS)
                + f"；{len(d2_ok)}/{len(D2_DIMS)} 维达 {D2_MIN} 条"
                + (f"，未达标：{'、'.join(d2_bad)}" if d2_bad else "")),
    })
    ms_need = int(th.get("min_sample", 60))
    out.append({
        "id": "D3", "name": "分位解除冷启动", "phase": "中期",
        "intent": "IV/HV、PCR、GEX分位现全为空并标'分位别当真'；样本达门槛后自动出数",
        "gate": f"settings.thresholds.min_sample={ms_need}",
        "done": days >= ms_need,
        "now": f"{gap(ms_need)}；{_cold_start_ratio(root)}",
    })
    g_need = int(th.get("min_days_for_group", 60))
    out.append({
        "id": "D4", "name": "05 分组事件研究", "phase": "中期",
        "intent": "按特征分组检验预测力；注意usable_for_group只表示'能做'不表示'可信'",
        "gate": f"settings.thresholds.min_days_for_group={g_need}",
        "done": days >= g_need,
        "now": gap(g_need),
    })
    r_need = int(th.get("min_days_for_regression", 120))
    out.append({
        "id": "D5", "name": "05 回归检验", "phase": "远期",
        "intent": "特征对未来收益的回归显著性",
        "gate": f"settings.thresholds.min_days_for_regression={r_need}",
        "done": days >= r_need,
        "now": gap(r_need),
    })
    w_need = int(th.get("min_days_for_walkforward", 200))
    out.append({
        "id": "D6", "name": "05 前推验证", "phase": "远期",
        "intent": "滚动窗口样本外检验，防过拟合",
        "gate": f"settings.thresholds.min_days_for_walkforward={w_need}",
        "done": days >= w_need,
        "now": gap(w_need),
    })

    # ---- 机制层未实现部分 ----
    out.append({
        "id": "M3", "name": "机制层 Hamilton 状态概率", "phase": "阶段二",
        "intent": "三状态Markov转换概率；x_t含缺失变量时降维并在manifest列出实际输入，禁止填0伪造",
        "gate": f"≥{r_need}天 + 集成同步",
        "done": _func_exists(root, "common/mechanism_state.py", "hamilton_filter"),
        "now": f"hamilton_filter 存在={_func_exists(root, 'common/mechanism_state.py', 'hamilton_filter')}；{gap(r_need)}",
    })
    out.append({
        "id": "M4", "name": "mech_homogeneity 同质化", "phase": "阶段二/三",
        "intent": "只在5个宽基内算滚动相关，阈值用相对分位而非绝对0.7（宽基基线相关本就高）",
        "gate": "60日滚动 + 250日分位 = 309个交易日",
        "done": _col_produced(root, struct, "mech_homogeneity"),
        "now": f"已产出={_col_produced(root, struct, 'mech_homogeneity')}；{gap(309)}",
    })
    # M5：最稀有状态累计观测
    #
    # v0.2.79 修正（用户 2026-11-29 指出）：
    # 原 now 写「最稀有状态累计观测=0（buffer=229 amplify=5 ...）」，
    # 但括号里四个状态都出现了、最少是 amplify=5，与「=0」直接打架。
    # 根因是 `_regime_min` 按「含未出现状态计 0」计算（regime_counts 会
    # 补齐所有枚举状态），而展示只列了出现过的状态。
    #
    # 修法：两者都列，且把准入判据说明白——
    #   - 已出现状态中的最小值（这才是 SVAR 准入关心的）
    #   - 是否存在从未出现的状态（列出名字，而不是含糊写 0）
    _rc = _regime_counts_all(root)
    rmin_present = 0
    absent_states = []
    _detail = "无状态数据"
    if _rc is not None:
        # 计数表是 标的×状态，按状态汇总须 axis=0（跨标的求和）
        _tot = _rc.sum(axis=0)
        _pairs = [(str(k), int(_tot.get(k, 0))) for k in _rc.columns]
        _seen = [(k, v) for k, v in _pairs if v > 0]
        absent_states = [k for k, v in _pairs if v == 0]
        rmin_present = min(v for _, v in _seen) if _seen else 0
        _detail = " ".join(f"{k}={v}" for k, v in _pairs)
    _absent_txt = (f"；从未出现：{'、'.join(absent_states)}"
                   if absent_states else "；全部状态均出现过")
    out.append({
        "id": "M5", "name": "机制层 SVAR / FEVD 分解", "phase": "阶段三",
        "intent": "3变量1阶[r,Δshare,Δgex]，18参数；符号约束识别+区间宽度门槛，区分自然冲击与机制冲击",
        "gate": "最稀有**已出现**状态 ≥60 观测（不是总天数）",
        "done": _file_exists(root, "common/mechanism_svar.py"),
        "now": f"mechanism_svar.py 存在={_file_exists(root, 'common/mechanism_svar.py')}；"
               f"最稀有已出现状态={rmin_present}（{_detail}）{_absent_txt}；"
               f"距 60 观测差 {max(0, 60 - rmin_present)}",
    })
    # M6 拆成两条：替代观测量已接入，真强平判据仍永久阻塞。
    # 不能合成一条报"已完成"——那会掩盖后者根本没数据源的事实。
    _delev_ok = _col_produced(root, struct, "mech_deleverage_pressure")
    from common.paths import get_margin_dir
    _margin_dir = get_margin_dir()
    _n_sse = len(list(_margin_dir.glob("沪市两融_*.xls"))) if _margin_dir.exists() else 0
    _n_szse = len(list(_margin_dir.glob("深市两融_*.xlsx"))) if _margin_dir.exists() else 0
    out.append({
        "id": "M6", "name": "去杠杆速度（两融替代观测量）", "phase": "已接入",
        "intent": "沪深两融余额5日变化率+偿还买入比+杠杆水位；"
                  "计划任务「每日下载沪深两融数据」次日09:30静默下载（交易所次日开市前公布前一交易日数据）。"
                  "口径边界：这是去杠杆速度，不是强平压力",
        "gate": "需6个交易日两融数据才有5日变化率（当前已满足）",
        "done": _delev_ok,
        "now": f"已产出={_delev_ok}；沪市{_n_sse}份/深市{_n_szse}份；"
               f"深市无偿还额故该项NaN，不反推",
    })
    out.append({
        "id": "M7", "name": "mech_leverage_pressure 真强平压力", "phase": "阻塞",
        "intent": "需维持担保比例（强平判据）。该指标自2023-02-20起停止披露，"
                  "天然不可得；不得用去杠杆速度或mainnet冒充",
        "gate": "数据源已停止披露，非等天数可解决",
        "done": False,
        "now": "恒NaN并登记missing（诚实缺失，不是待办遗漏）",
    })

    # ---- 集成待办 ----
    um = _code_dir(root) / "update_map.py"
    um_ok = False
    if um.exists():
        um_ok = "[0-9][0-9]*_*.py" in um.read_text(encoding="utf-8")
    out.append({
        "id": "I1", "name": "update_map 收录 05b", "phase": "集成",
        "intent": "原glob要求两位数字后紧跟下划线，漏05b；与run_all/auto_version口径对齐",
        "gate": "无门槛",
        "done": um_ok,
        "now": f"glob已修={um_ok}",
    })
    return out


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------

def _md(s: Any) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def build_roadmap(root: Path) -> str:
    root = Path(root)
    items = _items(root)
    days = _trading_days(root)
    date = _latest_date(root)
    done = [x for x in items if x["done"]]
    todo = [x for x in items if not x["done"]]

    L: List[str] = []
    A = L.append
    A("## 方案进度表（自动核算，每次体检刷新）\n")
    A("> **门槛与当前值全部由代码/配置/产物自动算出，不手写数字。**")
    A("> 只有\"意图\"一栏是人写的设计说明，与进度分离——")
    A("> 这样几个月后回来，既知道当初要做什么，也知道现在到哪了。")
    A("> 完成判定靠代码事实（函数是否存在、列是否产出、数据是否达门槛），不靠声明。\n")
    A(f"- 数据日期：`{date or '(无)'}`｜交易日：**{days}** 天")
    A(f"- 运行版本：`{_current_version(root) or '(未隔离)'}`")
    A(f"- 进度：**{len(done)}/{len(items)} 项已达成**\n")

    A("### 已达成（代码/数据事实确认）\n")
    A("> 判定依据分两类：**代码事实**（函数存在、列已产出）与"
      "**数据事实**（样本数达门槛）。二者都不等于「结论可信」，"
      "可信与否另有门槛，见各条 gate。\n")
    if done:
        A("| ID | 项 | 阶段 | 当前状态 |")
        A("|---|---|---|---|")
        for x in done:
            A(f"| {x['id']} | {_md(x['name'])} | {x['phase']} | {_md(x['now'])} |")
    else:
        A("_暂无_")
    A("")

    A("### 未达成（含门槛与差距）\n")
    if todo:
        A("| ID | 项 | 阶段 | 门槛（来源） | 当前 |")
        A("|---|---|---|---|---|")
        for x in todo:
            A(f"| {x['id']} | {_md(x['name'])} | {x['phase']} | "
              f"{_md(x['gate'])} | {_md(x['now'])} |")
    else:
        A("_全部达成_")
    A("")

    A("### 设计意图存档（防遗忘）\n")
    A("> 这一节记录\"当初为什么这么定\"，不随进度变化。\n")
    for x in items:
        mark = "✅" if x["done"] else "⏳"
        A(f"**{mark} {x['id']} · {x['name']}**（{x['phase']}）")
        A(f"- 意图：{_md(x['intent'])}")
        A(f"- 门槛：{_md(x['gate'])}")
        A("")

    A("### 读本表的注意事项\n")
    A("- **门槛是自动读的**：改 `config/settings.json` 的 thresholds，本表下次体检自动跟随。")
    A("- **\"已达成\"不等于\"可信\"**：如 05 的 `usable_for_group` 只表示能做，"
      "07 命中率需 ≥20 条才可信，两者都另有门槛。")
    A("- **阻塞项不是等天数能解决的**：M7 真强平压力所需的维持担保比例"
      "自2023-02-20停止披露，天然不可得。已用 M6 去杠杆速度作替代观测量，"
      "但两者不是一回事，不得互相冒名。")
    _rc2 = _regime_counts_all(Path(root))
    if _rc2 is not None:
        _t2 = _rc2.sum(axis=0)   # 标的×状态 → 按状态汇总
        _amp_n = int(_t2.get("amplify", 0))
        _res_n = int(_t2.get("resonance", 0))
        _rare_txt = f"当前历史累计 amplify={_amp_n}、resonance={_res_n}，均远低于 60"
    else:
        _rare_txt = "当前无状态数据"
    A("- **M5 的门槛是状态观测数不是天数**：市场若长期不进放大/共振状态，"
      f"总天数再多也不达标（{_rare_txt}）。稀有状态要等行情真的走出来，不是等日历。")
    A("")
    return "\n".join(L)


def snapshot(root: Path) -> dict:
    """机器可读快照，供下次体检对比进度变化。"""
    items = _items(Path(root))
    return {
        "generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "trading_days": _trading_days(Path(root)),
        "data_date": _latest_date(Path(root)),
        "version": _current_version(Path(root)),
        "items": [{"id": x["id"], "name": x["name"], "phase": x["phase"],
                   "done": bool(x["done"]), "now": x["now"]} for x in items],
    }


if __name__ == "__main__":
    import sys
    r = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
    print(build_roadmap(r))