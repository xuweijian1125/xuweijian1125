"""verify_option_direction.py — 期权方向链路可运行性检查（体检项）

为什么需要这一项（用户 2026-11-29 确认）：
    期权方向层是本轮新增的核心功能（方向判断从现货主导改为期权主导），
    但先前只有合成数据的单元测试覆盖。

    真实数据上的故障会被两处**静默掩盖**：
      1. `06r._option_direction_row` 用 try/except 包住导入，
         模块损坏时整段期权方向消失，报告不报错
      2. 分位全 NaN 时报告显示"样本不足"，
         看起来像正常状态，实际可能是计算失败

    这与当初 B 区 pairs 列名 bug 同类：单元测试全绿、体检全绿，
    而链路其实已断。故单列此项。

检查内容（用当天真实数据）：
    1. option_direction 模块可导入
    2. 分位计算能在真实历史数据上跑（区分"样本不足"与"算不出来"）
    3. 分位有值时方向判定逻辑正确（低分位→看涨）
    4. 分级函数 A/B/C/D/X 五档均可触发
    5. 波动确认不得含 direction 字段（它只描述环境，不产方向）

判定原则（关键）：
    - 历史 <20 天且分位全 NaN → **通过**（如实反映样本不足）
    - 历史 ≥20 天但分位全 NaN → **失败**（计算有问题）
    - 有任何异常 → 失败

输出格式与其它 verify_*.py 一致：末行 `总体: ...`，退出码 0=通过。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT_VERSION = "0.1.0"

SCRIPT_DIR = Path(__file__).resolve().parent
CODE_DIR = SCRIPT_DIR.parent / "code"
import os as _os
_ROOT_ENV = _os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_ROOT_ENV) if _ROOT_ENV else SCRIPT_DIR.parent
FEATURES = PROJECT_ROOT / "data" / "features"


def _load_od():
    p = CODE_DIR / "common" / "option_direction.py"
    if str(CODE_DIR) not in sys.path:
        sys.path.insert(0, str(CODE_DIR))
    spec = importlib.util.spec_from_file_location("_v_od", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_v_od"] = mod
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    fails = []

    # ---- 1. 模块可导入 ----
    print("[1/5] 模块导入 ...")
    try:
        m = _load_od()
        print(f"      OK，版本 {m.SCRIPT_VERSION}")
    except Exception as e:
        print(f"[失败] option_direction 无法导入: {type(e).__name__}: {e}")
        print("总体: 失败")
        return 1

    # ---- 2. 真实数据上的分位计算 ----
    print("[2/5] 真实数据分位计算 ...")
    hist = None
    n_days = 0
    try:
        import pandas as pd
        pcts = sorted(FEATURES.glob("features_pct_*.parquet"))
        if not pcts:
            print("      [提示] 无 features_pct_*，跳过数据相关检查")
        else:
            frames = []
            for f in pcts:
                d = pd.read_parquet(f)
                d["date"] = d["date"].astype(str)
                frames.append(d)
            hist = pd.concat(frames, ignore_index=True)
            hist = hist.drop_duplicates(subset=["date", "code"], keep="last")
            hist = hist.sort_values(["code", "date"]).reset_index(drop=True)
            n_days = int(hist["date"].nunique())
            print(f"      历史 {n_days} 天 × {hist['code'].nunique()} 标的")
    except Exception as e:
        fails.append(f"历史数据读取失败: {type(e).__name__}: {e}")

    pct_ok = False
    if hist is not None and not hist.empty:
        try:
            for src, dst in (("near_skew", "skew_pct"), ("near_pcr", "pcr_pct"),
                             ("proxy_skew", "proxy_skew_pct"),
                             ("proxy_pcr", "proxy_pcr_pct")):
                if src in hist.columns:
                    hist[dst] = m.compute_percentile_by_code(hist, src)
            n_pct = int(hist[[c for c in hist.columns if c.endswith("_pct")
                              and c.replace("_pct", "") in
                              ("skew", "pcr", "proxy_skew", "proxy_pcr")]
                             ].notna().sum().sum())
            print(f"      分位非空计数 {n_pct}")

            # 关键判定：区分"样本不足"与"算不出来"
            min_hist = getattr(m, "PCT_MIN_HISTORY", 20)
            if n_pct > 0:
                pct_ok = True
                print(f"      分位可正常计算（门槛 {min_hist} 天）")
            elif n_days >= min_hist:
                # 历史够长却没分位 → 计算有问题
                fails.append(
                    f"历史 {n_days} 天 ≥ 门槛 {min_hist}，但分位全部为空，"
                    f"说明计算有缺陷（不是样本不足）")
            else:
                # 历史确实不足 → 如实通过
                print(f"      [提示] 历史 {n_days} 天 < 门槛 {min_hist}，"
                      f"分位为空属正常（样本不足，非故障）")
                pct_ok = True
        except Exception as e:
            fails.append(f"分位计算抛异常: {type(e).__name__}: {e}")

    # ---- 3. 方向判定逻辑（低分位→看涨）----
    print("[3/5] 方向判定语义 ...")
    try:
        r = m.option_direction_score({"skew_pct": 5.0, "pcr_pct": 5.0}, is_a=True)
        if r["direction"] != "bull":
            fails.append(f"低分位应判看涨，实得 {r['direction']}")
        elif r["consistency"] != "一致":
            fails.append(f"两票同向应判一致，实得 {r['consistency']}")
        else:
            print("      低分位→看涨 ✓")

        r2 = m.option_direction_score({"skew_pct": 95.0, "pcr_pct": 95.0}, is_a=True)
        if r2["direction"] != "bear":
            fails.append(f"高分位应判看跌，实得 {r2['direction']}")

        r3 = m.option_direction_score({"skew_pct": 5.0, "pcr_pct": 95.0}, is_a=True)
        if r3["consistency"] != "背离":
            fails.append(f"背离应识别为背离，实得 {r3['consistency']}")
        elif r3["direction"] != "flat":
            fails.append(f"背离时必须不出信号，实得 {r3['direction']}")
        else:
            print("      背离不出信号 ✓")
    except Exception as e:
        fails.append(f"方向判定抛异常: {type(e).__name__}: {e}")

    # ---- 4. 分级五档均可触发 ----
    print("[4/5] 分级五档 ...")
    try:
        bull = m.option_direction_score({"skew_pct": 5.0, "pcr_pct": 5.0}, is_a=True)
        div = m.option_direction_score({"skew_pct": 5.0, "pcr_pct": 95.0}, is_a=True)
        partial = m.option_direction_score({"skew_pct": 5.0, "pcr_pct": 50.0}, is_a=True)

        cases = [
            ("A", m.grade_signal(bull, spot_tag="偏强")["grade"]),
            ("B", m.grade_signal(bull, spot_tag="偏弱")["grade"]),
            ("C", m.grade_signal(partial, spot_tag="偏强")["grade"]),
            ("D", m.grade_signal(div, spot_tag="偏强")["grade"]),
            ("X", m.grade_signal(bull, spot_tag="偏强", min_days_ok=False)["grade"]),
        ]
        for expect, got in cases:
            if expect != got:
                fails.append(f"分级 {expect} 未触发，实得 {got}")
        if all(e == g for e, g in cases):
            print("      A/B/C/D/X 五档均可触发 ✓")
    except Exception as e:
        fails.append(f"分级抛异常: {type(e).__name__}: {e}")

    # ---- 5. 波动确认不得产出方向 ----
    print("[5/5] 波动确认边界 ...")
    try:
        reg = m.confirm_regime(1e10)
        if "direction" in reg:
            fails.append("波动确认不应含 direction 字段（它只描述环境）")
        elif reg.get("regime") != "range":
            fails.append(f"正GEX应判箱体，实得 {reg.get('regime')}")
        else:
            reg2 = m.confirm_regime(-1e10)
            if reg2.get("regime") != "trend":
                fails.append(f"负GEX应判突破，实得 {reg2.get('regime')}")
            else:
                print("      正GEX=箱体、负GEX=突破、无direction字段 ✓")
    except Exception as e:
        fails.append(f"波动确认抛异常: {type(e).__name__}: {e}")

    # ---- 结论 ----
    print()
    if fails:
        for f in fails:
            print(f"[失败] {f}")
        print(f"总体: 失败（{len(fails)} 项问题）")
        return 1
    print("总体: 通过（期权方向链路可运行：分位/方向/分级/波动确认均正常）")
    return 0


if __name__ == "__main__":
    sys.exit(main())