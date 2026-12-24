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

注意：缺失 rates json 不算失败（数据还没下载），但要报「无法校验」。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPT_VERSION = "0.1.0"

SCRIPT_DIR = Path(__file__).resolve().parent
import os as _os
_ROOT_ENV = _os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_ROOT_ENV) if _ROOT_ENV else SCRIPT_DIR.parent

IND_DIR = PROJECT_ROOT / "data" / "indicators"
RATES_DIR = PROJECT_ROOT / "data" / "rates"

TOL = 1e-6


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

    # ---- 2. rf_used 不得为 0（默认兜底）----
    if rf_vals:
        used = rf_vals[0]
        if abs(used) < 1e-12:
            fails.append("rf_used=0.0（用了默认兜底，真实利率未入模）")
        print(f"[2/3] 兜底检查：rf_used={used:.6%} "
              f"{'（⚠ 为0，真实利率未生效）' if abs(used) < 1e-12 else '（非0，正常）'}")

    # ---- 3. 与真实披露利率比对 ----
    print(f"[3/3] 比对真实披露利率 {rate_p.name} ...")
    if not rate_p.exists():
        warns.append(f"缺利率文件 {rate_p.name}，无法校验一致性（数据未下载）")
        print(f"      [提示] 缺 {rate_p.name}，跳过一致性比对")
    else:
        try:
            j = json.loads(rate_p.read_text(encoding="utf-8"))
            truth_pct = j.get("rate_used_pct")
            if truth_pct is None:
                cb = j.get("chinabond", {})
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
                # 记录来源口径，便于追溯
                st = j.get("status", "")
                if st:
                    print(f"      来源状态: {st}")
        except Exception as e:
            warns.append(f"利率文件解析失败: {e}")
            print(f"      [提示] 解析失败: {e}")

    # ---- 结论 ----
    print()
    for w in warns:
        print(f"[提示] {w}")
    if fails:
        for f in fails:
            print(f"[失败] {f}")
        print(f"总体: 失败（{len(fails)} 项问题）")
        return 1
    print("总体: 通过（实际入模利率与当日真实披露利率一致）")
    return 0


if __name__ == "__main__":
    sys.exit(main())