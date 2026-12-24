"""margin_readiness.py (v0.1.0) — 两融四模块积累状态看板（只读）。

用途：随时查「两融在各模块是否就位、已积累多少样本、离毕业门槛还差多少」，
避免管道建好后因时间久被遗忘。不改任何数据，纯读取 + 打印。

用法：
    python code/margin_readiness.py
    python code/margin_readiness.py --date 20261120

四步接入（2026-11-23 完成，发布 v0.2.33）：
  ① 03 v0.4.3  attach_margin_columns  → 两融进 features_history 长表
  ② 04 v0.2.6  PCT_FEATURES 加 margin_deleverage_5d → 历史分位
  ③ 05 v0.1.2  BASE_FEATURES 加 margin_deleverage_5d → 分组/回归/事件检验
  ④ 07 v0.1.5  score_margin 第六维 → 资金面否决本身受命中率考核
  附：mechanism_state v0.1.8 可选分位口径（默认关闭，开关
      mechanism.deleverage_use_percentile，需分位可用后再开）
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

SCRIPT_VERSION = "0.1.0"

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent

MODULE_INFO = {
    "name": "margin_readiness.py",
    "version": "0.1.0",
    "inputs": ["data/features/features_history.parquet",
               "data/features/features_pct_{date}.parquet",
               "config/settings.json"],
    "outputs": ["控制台看板（不写任何文件）"],
    "key_functions": ["main", "report"],
    "preserved_features": ["只读，不改数据不改配置", "缺文件友好提示不报错"],
    "known_pitfalls": ["门槛口径须与 05 的 MIN_DAYS_FOR_GROUP 一致（60天）"],
}

GATE_GROUP = 60      # 05 分组检验门槛
GATE_REG = 120       # 回归门槛
GATE_WF = 200        # walk-forward 门槛
PCT_MIN_VALID = 10   # 04 _pct_of 至少10个有效值才出分位


def report(data_date: str | None = None) -> int:
    feat = PROJECT_ROOT / "data" / "features"
    hist_f = feat / "features_history.parquet"
    print("=" * 62)
    print("  两融四模块积累状态看板（只读）")
    print("=" * 62)
    if not hist_f.exists():
        print("[提示] 还没有 features_history.parquet，先跑一键运行。")
        return 0
    h = pd.read_parquet(hist_f)
    n_days = h["date"].nunique()
    print(f"\n历史长表：{len(h)} 行 / {n_days} 个交易日")

    # ① 入库
    has_col = "margin_deleverage_5d" in h.columns
    print("\n① 03 入历史长表：" + ("✅ 已就位" if has_col else "❌ 缺列"))
    if has_col:
        sub = h[h["margin_deleverage_5d"].notna()]
        dts = sorted(sub["date"].unique())
        print(f"   两融5日变化：{len(sub)} 条 / 覆盖 {len(dts)} 个交易日")
        if dts:
            print(f"   日期：{dts[0]} → {dts[-1]}")
        print(f"   注：需连续6个交易日余额才能算5日变化，故前5天天然为空")

    # ② 分位
    if data_date is None:
        cands = sorted(feat.glob("features_pct_*.parquet"))
        pf = cands[-1] if cands else None
    else:
        pf = feat / f"features_pct_{data_date}.parquet"
    print("\n② 04 历史分位：", end="")
    if pf is None or not pf.exists():
        print("⚠️ 未找到分位文件")
    else:
        p = pd.read_parquet(pf)
        col = "margin_deleverage_5d_pct"
        if col not in p.columns:
            print("❌ 缺分位列")
        else:
            n_valid = int(p[col].notna().sum())
            print(f"✅ 列已生成（{pf.stem}）")
            print(f"   当前有效分位：{n_valid} 个标的"
                  + ("（样本<10，暂不出数，属正常）" if n_valid == 0 else ""))

    # ③ 检验 / ④ 评分：查代码是否就位
    code = SCRIPT_DIR
    t5 = (code / "05_validate_leadlag.py").read_text(encoding="utf-8")
    t7 = (code / "07_scorecard.py").read_text(encoding="utf-8")
    in5 = "margin_deleverage_5d" in t5.split("BASE_FEATURES")[1][:600]
    in7 = "def score_margin" in t7
    print("\n③ 05 统计检验：" + ("✅ 已纳入解释变量" if in5 else "❌ 未纳入"))
    print("④ 07 命中率第六维：" + ("✅ score_margin 已就位" if in7 else "❌ 缺失"))

    # 可选分位口径开关
    try:
        from common.config import load_settings
        mech = load_settings().get("mechanism", {}) or {}
        sw = bool(mech.get("deleverage_use_percentile", False))
    except Exception:
        sw = False
    print("\n" + "-" * 62)
    print("  全部开关现状（达条件自动开启，并出告知通报）")
    print("-" * 62)
    try:
        from common.switch_autopilot import inventory, LATEST_NOTICE
        from common.config import load_settings
        for it in inventory(load_settings()):
            print(f"  {it['key']:<42} = {it['value']}")
            print(f"      {it['kind']}｜{it['auto']}")
        if LATEST_NOTICE.exists():
            print(f"\n  最近一次自动变更通报：{LATEST_NOTICE}")
        else:
            print("\n  暂无自动变更记录（条件达到时会自动开启并生成通报）")
    except Exception as e:
        print(f"  [提示] 开关清单读取失败: {type(e).__name__}: {e}")
        print(f"  去杠杆分位口径开关 = {sw}")

    # 毕业进度
    print("\n" + "-" * 62)
    print("  毕业门槛进度（按历史交易日数）")
    print("-" * 62)
    for name, gate in (("分组检验/事件研究", GATE_GROUP),
                       ("回归分析", GATE_REG),
                       ("walk-forward 前瞻", GATE_WF)):
        left = max(0, gate - n_days)
        bar = "█" * int(20 * min(1.0, n_days / gate)) + "░" * (20 - int(20 * min(1.0, n_days / gate)))
        print(f"  {name:<18} {bar} {n_days}/{gate}"
              + ("  ✅ 达标" if left == 0 else f"  还差 {left} 天"))
    print("\n说明：管道已建好并每日自动积累，样本够后各模块自动出结论，")
    print("      无需再改代码。每天照常双击「一键运行.bat」即可。")
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="两融四模块积累状态看板（只读）")
    ap.add_argument("--date", default=None)
    args = ap.parse_args()
    sys.path.insert(0, str(SCRIPT_DIR))
    return report(args.date)


if __name__ == "__main__":
    sys.exit(main())