"""margin_data.py — 读取沪深两融明细，产出杠杆水位与去杠杆速度

数据由 fetch_margin.py 每日下载到 D:\\办公文件\\融资融券数据。
本模块**只读**该目录，不联网、不写任何文件。

实测约束（都踩过，务必保留）：
1. 沪市 xls：sheet「明细信息」，列名带"本日"前缀，数值纯数字，**有融资偿还额**。
2. 深市 xlsx：sheet 0，列名无"本日"，数值**带千分位逗号且为字符串**，
   直接 to_numeric 会全变 NaN；**没有融资偿还额列**。
3. 深市比沪市**晚一天披露**：最新交易日常只有沪市有数据。
4. **偿还额不可反推**：用「买入 − 余额差分」反推，实测在 11-09/11-10
   与沪市真实值差 ±0.53 亿（交易所余额有权益调整，恒等式不成立）。
   故深市偿还额一律 NaN，不猜、不反推。
5. 统一口径只用**余额5日变化率**（两市都可算、不受偿还额缺失影响）。
   偿还/买入比值仅沪市可得，深市留 NaN。

命名注意：字段叫 deleverage（去杠杆速度），**不叫"强平压力"**——
偿还额里混了主动还款，分不清被动强平，叫强平会名不符实。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

MODULE_INFO = {
    "name": "common/margin_data.py",
    "version": "0.1.0",
    "purpose": "读沪深两融明细，算杠杆水位与去杠杆速度，供机制层使用",
    "inputs": ["<两融数据目录>/沪市两融_{date}.xls",
               "<两融数据目录>/深市两融_{date}.xlsx"],
    "outputs": ["margin_* 列，并入 structure_{date}.parquet"],
    "key_functions": ["load_margin_panel", "margin_state_of", "MARGIN_COLUMNS"],
    "known_pitfalls": [
        "深市数值带千分位逗号且为字符串，必须先去逗号再 to_numeric，否则全 NaN",
        "深市无融资偿还额列，一律 NaN；不得用买入减余额差分反推（实测误差达0.53亿）",
        "深市比沪市晚一天披露，最新日深市缺失属正常，不得据此判异常",
        "沪市列名带本日前缀、深市不带，两市列名不同不能用同一套 key",
        "字段名义是去杠杆速度不是强平压力：偿还额含主动还款，无法分离被动强平",
        "余额5日变化率需同一标的至少6个交易日两融数据，不足则 NaN",
    ],
}

from common.paths import get_margin_dir

# 两融数据目录：由 paths.get_margin_dir() 统一定位
# （环境变量 OPTION_MARGIN_DIR > settings.json 的 mechanism.margin_dir > 默认相对位置）
MARGIN_DIR = get_margin_dir()

MARGIN_COLUMNS = [
    "margin_balance",          # 融资余额（元）
    "margin_buy",              # 融资买入额（元）
    "margin_repay",            # 融资偿还额（元，深市 NaN）
    "margin_deleverage_5d",    # 余额5日变化率（负=去杠杆）
    "margin_repay_buy_ratio",  # 偿还/买入（>1收缩，深市 NaN）
    "margin_source",           # sse / szse / missing
    "margin_data_status",      # ok / no_file / no_target / insufficient_history
]


def _num(v) -> float:
    """去千分位后转数值。深市是 '1,178,352,961' 这种字符串。"""
    if v is None:
        return np.nan
    s = str(v).replace(",", "").replace("，", "").strip()
    if s in ("", "-", "--", "nan", "None"):
        return np.nan
    try:
        f = float(s)
        return f if not np.isnan(f) else np.nan
    except Exception:
        return np.nan


def _read_sse(p: Path) -> Optional[pd.DataFrame]:
    """沪市：sheet 明细信息，列名带"本日"。"""
    try:
        sheets = pd.read_excel(p, sheet_name=None, header=0)
    except Exception:
        return None
    df = None
    for nm, d in sheets.items():
        if any("标的证券代码" in str(c) for c in d.columns):
            df = d
            break
    if df is None or df.empty:
        return None
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    cc = next(c for c in df.columns if "标的证券代码" in c)
    df["code"] = df[cc].astype(str).str.extract(r"(\d{6})")[0]
    out = pd.DataFrame({
        "code": df["code"],
        "margin_balance": df.get("本日融资余额(元)").map(_num),
        "margin_buy": df.get("本日融资买入额(元)").map(_num),
        "margin_repay": df.get("本日融资偿还额(元)").map(_num),
    })
    out["margin_source"] = "sse"
    return out.dropna(subset=["code"])


def _read_szse(p: Path) -> Optional[pd.DataFrame]:
    """深市：sheet 0，列名无"本日"，无偿还额，数值带逗号。"""
    try:
        df = pd.read_excel(p, sheet_name=0, header=0)
    except Exception:
        return None
    if df is None or df.empty:
        return None
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    cc = next((c for c in df.columns if "证券代码" in c), None)
    if cc is None:
        return None
    df["code"] = df[cc].astype(str).str.extract(r"(\d{6})")[0]
    out = pd.DataFrame({
        "code": df["code"],
        "margin_balance": df.get("融资余额(元)").map(_num),
        "margin_buy": df.get("融资买入额(元)").map(_num),
    })
    # 深市无偿还额列：一律 NaN，禁止反推（实测误差 0.53 亿）
    out["margin_repay"] = np.nan
    out["margin_source"] = "szse"
    return out.dropna(subset=["code"])


def load_margin_panel(margin_dir: Path = MARGIN_DIR,
                      dates: Optional[list[str]] = None) -> pd.DataFrame:
    """读多日两融明细，返回 date×code 面板。

    dates 为 None 时扫目录里全部日期。文件缺失/空表自动跳过，不报错。
    """
    margin_dir = Path(margin_dir)
    if not margin_dir.exists():
        return pd.DataFrame(columns=["date", "code"] + MARGIN_COLUMNS)

    found: Dict[str, Dict[str, Path]] = {}
    for p in margin_dir.iterdir():
        if not p.is_file():
            continue
        m = re.match(r"(沪市|深市)两融_(\d{8})\.(xls|xlsx)$", p.name)
        if not m:
            continue
        d = m.group(2)
        if dates and d not in dates:
            continue
        found.setdefault(d, {})["sse" if m.group(1) == "沪市" else "szse"] = p

    rows = []
    for d in sorted(found):
        for mk, reader in (("sse", _read_sse), ("szse", _read_szse)):
            p = found[d].get(mk)
            if p is None:
                continue
            df = reader(p)
            if df is None or df.empty:
                continue
            df = df.copy()
            df["date"] = d
            rows.append(df)
    if not rows:
        return pd.DataFrame(columns=["date", "code"] + MARGIN_COLUMNS)
    panel = pd.concat(rows, ignore_index=True)
    # 同日同标的若两市都有（不应发生），保留沪市（有偿还额）
    panel = (panel.sort_values(["date", "code", "margin_source"])
             .drop_duplicates(subset=["date", "code"], keep="first"))
    return panel.sort_values(["code", "date"]).reset_index(drop=True)


def compute_margin_metrics(panel: pd.DataFrame) -> pd.DataFrame:
    """按标的算5日变化率与偿还买入比。

    关键口径：**按全局交易日历对齐后再位移**，不能直接对该标的
    已有行 shift(5)。深市晚一天披露、个别日可能缺文件，直接行位移
    会让"5日"实际跨越 6 个甚至更多交易日，窗口静默错位。

    并要求窗口内 6 个观测全部存在，否则给 NaN——
    宁可标数据不足，也不给一个口径不明的变化率。
    """
    if panel.empty:
        return panel
    p = panel.sort_values(["code", "date"]).copy()
    cal = sorted(p["date"].unique())

    # 以全局交易日为索引建宽表：缺文件的日期留 NaN，位移不会错位
    wide = p.pivot_table(index="date", columns="code",
                         values="margin_balance", aggfunc="first")
    wide = wide.reindex(index=cal)
    chg = wide / wide.shift(5) - 1.0
    # 窗口完整性：近6个交易日（含当日）必须都有余额
    complete = wide.notna().rolling(6, min_periods=6).sum() == 6
    chg = chg.where(complete)

    long = chg.stack().rename("margin_deleverage_5d").reset_index()
    long.columns = ["date", "code", "margin_deleverage_5d"]
    p = p.merge(long, on=["date", "code"], how="left")

    buy = p["margin_buy"].replace(0, np.nan)
    p["margin_repay_buy_ratio"] = p["margin_repay"] / buy
    return p.sort_values(["code", "date"]).reset_index(drop=True)


def margin_state_of(code: str, date: str,
                    panel: Optional[pd.DataFrame] = None) -> Dict[str, Any]:
    """取单标的单日两融状态。缺数据时全 NaN 并标状态，不阻断。"""
    blank = {c: np.nan for c in MARGIN_COLUMNS}
    blank["margin_source"] = "missing"
    blank["margin_data_status"] = "no_file"
    if panel is None or panel.empty:
        return blank
    sub = panel[(panel["code"] == str(code)) & (panel["date"] == str(date))]
    if sub.empty:
        # 该日无该标的：可能深市未披露，或标的不在两融名单
        return blank
    r = sub.iloc[0]
    out = {c: r.get(c, np.nan) for c in MARGIN_COLUMNS
           if c not in ("margin_source", "margin_data_status")}
    out["margin_source"] = str(r.get("margin_source", "missing"))
    if pd.isna(out.get("margin_deleverage_5d")):
        out["margin_data_status"] = "insufficient_history"
    else:
        out["margin_data_status"] = "ok"
    return out