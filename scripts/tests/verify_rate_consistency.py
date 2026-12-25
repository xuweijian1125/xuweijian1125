"""verify_rate_consistency.py — 利率入模一致性检查（体检项）

为什么需要这一项（用户 2026-11-29 指出）：
    日报利率模块说「02 计算层已按当日真实验证利率 1.1838% 入模」，
    但 02_compute_indicators.py 的模块常量仍是 RISK_FREE_RATE = 0.0。
    代码里确实在运行时被 `_st["chinabond"]["yield_pct"]` 覆盖，
    但**没有任何检查验证「实际入模值」是否等于「该日真实披露值」**。
    功能测试全绿不代表这个口径通过 —— 两者是不同的东西。

本检查做的事：
    读 02 产出的 indicators_{date}.parquet 里的 `rf_used` 列（实际入模值），
    与 data/rates/risk_free_{date}.json 的真实披露利率比对，容差 1e-6。

校验三条：
    1. rf_used 列存在且唯一（同一交易日内所有合约用同一利率）
    2. rf_used != 0（0 说明用了默认兜底，真实利率没进去）
    3. rf_used 与 rates json 的 rate_used_pct 一致

不通过时的含义：
    - rf_used=0  → 真实利率没进模型，所有 IV/Greeks 都要打折看
    - 数值不一致 → 用了过期或别日的利率
    两种都应阻断日报，而不是只提示。

★v0.2.0（2026-12-25）窗口期三态判定：
    原实现「rf_used=0 一律失败」会把**设计内正常中间态**判成故障——中债曲线当日
    傍晚（约17:00）才发布，早晨跑日链必然拿到估算利率 0.0，白天体检必红、
    傍晚重跑才变绿（实证：risk_free_20261225.json 的 fetched_at=09:30、
    indicators 产物 mtime=18:09，rf_used=[0.0]）。
    现按**是否已过发布时间**分流，判据复用 risk_free.rate_publish_expected
    （单一真相源，不在本脚本写死 17:00/11:00）：
      · 已过发布时间仍 rf_used=0 / 非 verified → **失败**（原始数据须100%完整，缺损即补）
      · 未到发布时间 + rf_used=0              → **提示不失败**（窗口期正常等待）
      · json 说 not_published 但现已过点       → **提示重跑日链可自愈**（不失败：
        这是「用户没重跑」而非「系统故障」，判失败就重蹈误报覆辙）
    另修一处**假通过**：estimated 日 json 的 rate_used_pct 也是 0.0，
    与 rf_used=0.0 数值比对必然「一致」＝用兜底值自证一致；现 status != verified
    时不做数值比对，直接走上面的分流。

注意：缺失 rates json 不算失败（数据还没下载），但要报「无法校验」。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPT_VERSION = "0.2.0"

SCRIPT_DIR = Path(__file__).resolve().parent
import os as _os
_ROOT_ENV = _os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_ROOT_ENV) if _ROOT_ENV else SCRIPT_DIR.parent

IND_DIR = PROJECT_ROOT / "data" / "indicators"
RATES_DIR = PROJECT_ROOT / "data" / "rates"
CODE_DIR = PROJECT_ROOT / "code"

TOL = 1e-6


def _load_rate_json(d_compact: str):
    """读该数据日的利率状态 json；读不到返回 (None, 原因文本)。"""
    p = RATES_DIR / f"risk_free_{d_compact}.json"
    if not p.exists():
        return None, f"缺利率文件 {p.name}"
    try:
        return json.loads(p.read_text(encoding="utf-8")), p.name
    except Exception as e:
        return None, f"利率文件解析失败: {e}"


def _publish_expected(d_compact: str) -> bool:
    """该数据日中债是否已过发布时间。判据复用规则层，失败时保守判「已过」。

    保守方向说明：判「已过」会把窗口期当成真缺失 → 偏向报失败（宁可让用户复核，
    不可静默放过 rf=0）。导入失败属环境异常，此时如实降级并说明。
    """
    try:
        if str(CODE_DIR) not in sys.path:
            sys.path.insert(0, str(CODE_DIR))
        from common.risk_free import rate_publish_expected
        return bool(rate_publish_expected(d_compact, "chinabond"))
    except Exception:
        return True


def _latest_date() -> str:
    """取最新交易日（从 indicators 文件名推断，格式 YYYY-MM-DD）。"""
    files = sorted(IND_DIR.glob("indicators_*.parquet"))
    if not files:
        return ""
    return files[-1].stem.replace("indicators_", "")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    fails = []
    warns = []

    d = _latest_date()
    if not d:
        print("[失败] 找不到任何 indicators_*.parquet")
        print("总体: 失败（无指标产物，无法校验利率入模）")
        return 1

    d_compact = d.replace("-", "")
    ind_p = IND_DIR / f"indicators_{d}.parquet"
    rate_p = RATES_DIR / f"risk_free_{d_compact}.json"

    print(f"[1/3] 读取指标产物 {ind_p.name} ...")
    try:
        import pandas as pd
        df = pd.read_parquet(ind_p)
    except Exception as e:
        print(f"[失败] 读取指标产物出错: {e}")
        print("总体: 失败")
        return 1

    # ---- 1. rf_used 列存在且唯一 ----
    if "rf_used" not in df.columns:
        fails.append("指标产物缺 rf_used 列，无法证明实际入模利率")
        rf_vals = []
    else:
        rf_vals = [float(x) for x in pd.to_numeric(df["rf_used"], errors="coerce").dropna().unique()]
        if not rf_vals:
            fails.append("rf_used 全为空")
        elif len(rf_vals) > 1:
            fails.append(f"同一交易日内 rf_used 不唯一: {rf_vals[:5]}")
        print(f"      rf_used = {rf_vals}")

    # ---- 2. rf_used 兜底检查：按「是否已过发布时间」三态分流 ----
    st_json, why = _load_rate_json(d_compact)
    status = (st_json or {}).get("status", "")
    expected = _publish_expected(d_compact)
    print(f"[2/3] 兜底与窗口期检查（中债发布时点已过={expected}"
          f"｜利率状态={status or '无文件'}）...")
    if rf_vals:
        used = rf_vals[0]
        if abs(used) < 1e-12:
            if expected:
                fails.append(
                    "rf_used=0.0：已过中债发布时间仍未入模真实利率（用了默认兜底）。"
                    "原始数据须100%完整，请重跑日链或 python code/fetch_rates.py 补取")
                print("      rf_used=0.0 → 失败（已过发布时点，属真缺失）")
            else:
                warns.append(
                    "rf_used=0.0 但当日中债曲线尚未到发布时间（傍晚约17:00后发布），"
                    "属窗口期正常等待；傍晚重跑日链即自愈，非故障")
                print("      rf_used=0.0 → 提示（窗口期正常等待，不判失败）")
        else:
            print(f"      rf_used={used:.6%}（非0，正常）")

    # ---- 3. 与真实披露利率比对 ----
    print(f"[3/3] 比对真实披露利率 risk_free_{d_compact}.json ...")
    if st_json is None:
        warns.append(f"{why}，无法校验一致性（数据未下载）")
        print(f"      [提示] {why}，跳过一致性比对")
    elif status != "verified":
        # ★未采信态**不做数值比对**：estimated 日 json 的 rate_used_pct 同样是 0.0，
        # 与 rf_used=0.0 比对必然「一致」＝拿兜底值自证一致（假通过）。
        fc = st_json.get("fetch_class", "") or ""
        note = st_json.get("note", "") or ""
        if fc == "not_published" and expected:
            warns.append(
                f"利率文件仍是未披露态（{note or fc}），但中债发布时点已过："
                f"说明该文件是窗口期内抓的且未重跑日链，重跑日链即可补取真实利率"
                f"（risk_free v0.2.0 起缓存会自动失效重取）")
        else:
            warns.append(
                f"利率状态 {status or '未知'} 未通过采信（{note or fc or '无说明'}），"
                f"跳过一致性比对")
        print(f"      来源状态: {status or '未知'}｜fetch_class={fc or '—'}")
    else:
        truth_pct = st_json.get("rate_used_pct")
        if truth_pct is None:
            cb = st_json.get("chinabond") or {}
            truth_pct = cb.get("yield_pct")
        if truth_pct is None:
            warns.append("利率 json 里没有 rate_used_pct / chinabond.yield_pct")
            print("      [提示] 利率文件无可用字段，跳过比对")
        else:
            truth = float(truth_pct) / 100.0
            print(f"      真实披露={truth:.6%}（文件 {truth_pct}%）")
            if rf_vals:
                used = rf_vals[0]
                diff = abs(used - truth)
                if diff > TOL:
                    fails.append(
                        f"入模利率 {used:.6%} 与真实披露 {truth:.6%} 不一致"
                        f"（差 {diff:.2e}，容差 {TOL:g}）")
                else:
                    print(f"      [OK] 一致（差 {diff:.2e} ≤ {TOL:g}）")
            print("      来源状态: verified（可采信）")

    # ---- 结论 ----
    print()
    for w in warns:
        print(f"[提示] {w}")
    if fails:
        for f in fails:
            print(f"[失败] {f}")
        print(f"总体: 失败（{len(fails)} 项问题）")
        return 1
    if warns:
        print(f"总体: 通过（{len(warns)} 项提示，无阻断问题）")
        return 0
    print("总体: 通过（实际入模利率与当日真实披露利率一致）")
    return 0


if __name__ == "__main__":
    sys.exit(main())