"""common/data_note.py (v0.1.0) — 日报「数据说明」统一生成器。

用途：给甲方/对外日报时，把"哪些数据是估算、哪些缺失、为什么缺、何时补"
讲清楚，避免读者把估算值/缺失误读为真实测量。所有产出（完整版MD、
B2B MD/PDF/PNG、文章稿）统一引用本模块，保证口径一致。

只读汇总，不修改任何数据。来源：
  利率  common.risk_free.get_rate_state / authenticity_summary
  两融  common.margin_check.check_margin_data + features_history 的 margin 列
  样本  features_history 的 cold_start / sample_days
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

SCRIPT_VERSION = "0.1.0"
SCRIPT_DIR = Path(__file__).resolve().parent
# v0.1.1: 与 risk_free 同口径——快照运行优先 OPTION_PROJECT_ROOT，避免读错数据根。
import os as _os
_ROOT_ENV = _os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_ROOT_ENV) if _ROOT_ENV else SCRIPT_DIR.parent.parent

MODULE_INFO = {
    "name": "common/data_note.py",
    "version": "0.1.0",
    "inputs": ["data/rates 缓存", "data/features/features_history.parquet",
               "两融目录(经margin_check)"],
    "outputs": ["数据说明 markdown 行列表"],
    "key_functions": ["build_data_note"],
    "preserved_features": [
        "统一口径：利率/两融/样本 的估算与缺失说明",
        "区分 未披露(正常等待) 与 真失败",
        "只读汇总，不改数据",
    ],
    "known_pitfalls": ["缺失/估算必须显式标注，不得静默"],
}


def _hist() -> Optional[pd.DataFrame]:
    p = PROJECT_ROOT / "data" / "features" / "features_history.parquet"
    try:
        return pd.read_parquet(p)
    except Exception:
        return None


def build_data_note(data_date: str) -> List[str]:
    d8 = str(data_date).replace("-", "")
    L = ["## 数据说明（估算与缺失披露）\n"]
    L.append("> 本段说明本期报告中哪些数据为真实测量、哪些为估算、哪些缺失及原因，"
             "供阅读方正确理解结论边界。")

    # ---- 利率 ----
    try:
        from common.risk_free import (get_rate_state, rate_label, LABEL_REAL,
                                      authenticity_summary, format_authenticity_line)
        s = get_rate_state(d8)
        lab = rate_label(s)
        fc = s.get("fetch_class", "fail")
        if lab == LABEL_REAL:
            L.append(f"- **利率**：真实验证利率 {s.get('rate_used_pct', 0):.4f}%（已入模）。")
        else:
            reason = ("尚未到披露时间（中债当日傍晚/货币网当日11:00），正常等待"
                      if fc == "not_published" else "已过披露时间仍缺或接口异常")
            L.append(f"- **利率**：本期为**系统估算值**（{reason}），"
                     f"未采信真实利率；GEX 按估算利率计算，结论可信度相应降低。")
        L.append(f"- {format_authenticity_line(authenticity_summary())}。")
    except Exception as e:
        L.append(f"- **利率**：状态未能获取（{type(e).__name__}），沿用配置定价参数。")

    # ---- 两融 ----
    try:
        from common.margin_check import check_margin_data
        r = check_margin_data(d8)
        st = r.get("status")
        if st == "ok":
            L.append(f"- **两融**：沪深 {d8} 均已披露，为真实数据。")
        elif st == "lag":
            L.append(f"- **两融**：沪市已披露；**深市 {d8} 尚未披露**（深市晚一天，正常等待），"
                     f"深市标的两融项缺失，次日自动补。")
        elif st == "weekend":
            L.append(f"- **两融**：{d8} 为非交易日，不披露，属正常。")
        else:
            # 复用披露窗口分类：当天未披露=正常等待，超窗仍缺=真异常
            try:
                from datetime import datetime as _dt
                import fetch_margin as _fm
                _now = _dt.now()
                _sse_exp = _fm._published_expected(_dt.strptime(d8, "%Y%m%d"), _now, 1)
                _szse_exp = _fm._published_expected(_dt.strptime(d8, "%Y%m%d"), _now, 2)
            except Exception:
                _sse_exp = _szse_exp = True
            if not _sse_exp:
                L.append(f"- **两融**：{d8} 尚未到披露时间（沪T+1早间/深更晚），**正常等待**，"
                         f"本期两融项缺失，次日自动补；不填充、不反推。")
            elif not _szse_exp:
                L.append(f"- **两融**：沪市已披露；深市 {d8} 尚未到披露时间，正常等待，次日补。")
            else:
                L.append(f"- **两融**：{d8} 已过披露窗口仍缺（{st}），属异常需核查；"
                         f"缺失项不填充、不反推。")
    except Exception as e:
        L.append(f"- **两融**：状态未能获取（{type(e).__name__}）。")

    # ---- 样本/冷启动 ----
    h = _hist()
    if h is not None and not h.empty:
        n_days = h["date"].nunique()
        if "cold_start" in h.columns:
            n_cold = int(h[h["date"] == d8]["cold_start"].sum()) if (h["date"] == d8).any() else 0
            n_tot = int((h["date"] == d8).sum())
            L.append(f"- **样本**：历史 {n_days} 个交易日；本期 {n_cold}/{n_tot} 标的冷启动"
                     f"（<60天），分位类指标不具统计意义，不作均值回归推断。")
        # 两融5日变化覆盖
        if "margin_deleverage_5d" in h.columns:
            m = h[h["margin_deleverage_5d"].notna()]
            L.append(f"- **两融5日变化**：需连续6个交易日余额，现覆盖 {m['date'].nunique()} 天；"
                     f"不足窗口的标的该指标为空，不填充。")
    L.append("- **缺失处理总原则**：缺失以「—」/空标注，不填充、不反推、不静默；"
             "估算值均显式标明。未披露数据次日披露后自动补齐。")
    L.append("")
    return L