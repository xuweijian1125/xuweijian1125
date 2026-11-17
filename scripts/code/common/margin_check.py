"""margin_check.py — 两融数据完整性检查（给一键启动当兜底提醒用）

背景：两融数据由 fetch_margin.py 下载（可双击「下载两融.bat」手动跑，
或由计划任务「每日下载沪深两融数据」于次日 09:30 静默跑）。自动任务可能因
断网、交易所改版、电脑关机等不可抗因素失败。用户明确要求：
**一键启动时必须被告知缺这部分数据**，不能悄悄跑过去。

披露时间（据交易所规则与实测，2026-11-16 核实）：
  上交所细则第51条规定「本所在每个交易日开市前，根据会员报送数据，
  向市场公布前一交易日融资融券交易信息」。券商在前一交易日 22:00 前报送，
  交易所次日开市前公布：上交所/北交所约 08:00，深交所约 09:00。
  → 因此当日傍晚抓不到当日数据（实测 11-16 傍晚沪市返回 HTTP 404、
     深市返回 3638B 空表），必须次日早上抓，故计划任务设在 09:30。

设计要点：
1. **只读不写**：不下载、不补数、不改任何业务数据，纯检查+报告。
2. **区分真缺失与正常延迟**：深市比沪市晚一天披露（实测），
   若把"深市当日缺"一律报成故障，用户每天看到告警就会麻木，
   真故障那天反而被忽略。故分三档：
     - ok        两市当日齐全
     - lag       沪市有、深市当日无（正常延迟，仅提示）
     - missing   沪市当日也无（真异常，需人工介入）
3. **不阻断主流程**：两融是增量信息，缺了机制层自动 NaN。
   检查只负责"让你知道"，是否继续由你决定。
4. 空文件识别：交易所未披露时返回约3.6KB空表，
   文件存在但过小同样算缺失，不能只看文件在不在。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

MODULE_INFO = {
    "name": "common/margin_check.py",
    "version": "0.1.0",
    "purpose": "一键启动时检查两融数据是否齐全，缺失时明确告知用户",
    "inputs": ["<两融数据目录>/ 下的沪深两融文件"],
    "outputs": ["检查结论字典（供 run_all 打印），不写任何文件"],
    "key_functions": ["check_margin_data", "format_margin_warning"],
    "preserved_features": [
        "只读检查，不下载不补数不改业务数据",
        "不阻断主流程，两融缺失时机制层自动NaN",
    ],
    "known_pitfalls": [
        "深市比沪市晚一天披露属正常，不得一律报故障，否则告警疲劳掩盖真问题",
        "交易所未披露时返回约3.6KB空表，文件存在但过小仍算缺失",
        "检查按数据日期而非今天：补跑历史日期时不应要求当日两融",
        "周末与节假日无数据属正常，需回看最近交易日而非只看指定日",
    ],
}

from common.paths import get_margin_dir

# 两融数据目录：由 paths.get_margin_dir() 统一定位，不再硬编码盘符
MARGIN_DIR = get_margin_dir()

# 正常文件体积下限（实测沪市约483KB、深市约145KB；空表约3.6KB）
MIN_BYTES_SSE = 50_000
MIN_BYTES_SZSE = 20_000


def _file_state(p: Path, min_bytes: int) -> str:
    """返回 ok / empty / absent。"""
    if not p.exists():
        return "absent"
    try:
        if p.stat().st_size < min_bytes:
            return "empty"
    except Exception:
        return "absent"
    return "ok"


def _recent_weekdays(date: str, n: int) -> List[str]:
    """从指定日往前取 n 个工作日（含当日），用于判断是否连续缺失。"""
    try:
        d = datetime.strptime(str(date), "%Y%m%d")
    except Exception:
        return [str(date)]
    out = []
    cur = d
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur.strftime("%Y%m%d"))
        cur -= timedelta(days=1)
    return out


def check_margin_data(date: str,
                      margin_dir: Path = MARGIN_DIR) -> Dict[str, Any]:
    """检查指定数据日的两融文件是否齐全。

    返回 status: ok / lag / missing / no_dir
      ok      两市齐全
      lag     沪市有、深市缺（正常延迟）
      missing 沪市也缺（真异常）
      no_dir  目录都不存在（从未下载过）
    """
    date = str(date)
    res: Dict[str, Any] = {
        "date": date,
        "dir": str(margin_dir),
        "sse": "absent",
        "szse": "absent",
        "status": "missing",
        "sse_recent_gap": [],
        "szse_recent_gap": [],
        "is_weekend": False,
    }
    # 周末不存在两融数据，不能报成故障。
    # 实测：周六启动时若按"当日缺失"告警，每个周末都会误报。
    try:
        res["is_weekend"] = datetime.strptime(date, "%Y%m%d").weekday() >= 5
    except Exception:
        pass
    if res["is_weekend"]:
        res["status"] = "weekend"
        return res
    if not margin_dir.exists():
        res["status"] = "no_dir"
        return res

    sse_p = margin_dir / f"沪市两融_{date}.xls"
    szse_p = margin_dir / f"深市两融_{date}.xlsx"
    res["sse"] = _file_state(sse_p, MIN_BYTES_SSE)
    res["szse"] = _file_state(szse_p, MIN_BYTES_SZSE)

    # 回看最近5个工作日，找出连续缺口（判断是偶发还是持续失败）
    recent = _recent_weekdays(date, 5)
    for d in recent:
        if _file_state(margin_dir / f"沪市两融_{d}.xls", MIN_BYTES_SSE) != "ok":
            res["sse_recent_gap"].append(d)
        if _file_state(margin_dir / f"深市两融_{d}.xlsx", MIN_BYTES_SZSE) != "ok":
            res["szse_recent_gap"].append(d)

    if res["sse"] == "ok" and res["szse"] == "ok":
        res["status"] = "ok"
    elif res["sse"] == "ok":
        res["status"] = "lag"
    else:
        res["status"] = "missing"
    return res


def format_margin_warning(res: Dict[str, Any]) -> List[str]:
    """把检查结论转成给用户看的话。齐全时返回空列表（不打扰）。"""
    st = res.get("status")
    date = res.get("date", "")
    if st == "ok":
        return []

    L: List[str] = []
    if st == "weekend":
        L.append(f"[提示] {date} 是周末，两融无数据属正常（交易所不披露）。")
        return L
    if st == "lag":
        L.append(f"[提示] 两融数据：沪市 {date} 已就位，深市当日尚未披露。")
        L.append("       深交所通常比上交所晚一天，属正常现象，次日会自动补上。")
        L.append("       影响：深市标的（如159915）当日去杠杆指标为空，其余照常。")
        return L

    # missing / no_dir —— 真异常，要说清后果与怎么办
    L.append("")
    L.append("!" * 60)
    if st == "no_dir":
        L.append(f"[警告] 两融数据目录不存在：{res.get('dir')}")
        L.append("       自动下载可能从未成功执行过。")
    else:
        L.append(f"[警告] 缺少 {date} 的沪市两融数据（自动下载可能失败）")
        sse_state = res.get("sse")
        if sse_state == "empty":
            L.append("       文件存在但内容过小，疑似交易所未披露或下载中断。")
        gap = res.get("sse_recent_gap") or []
        if len(gap) >= 2:
            L.append(f"       最近5个工作日已缺 {len(gap)} 天：{gap}")
            L.append("       连续缺失说明自动任务可能持续失败，不是偶发。")

    L.append("")
    L.append("  影响：本次日报的「两融」信息与去杠杆判断会缺失，")
    L.append("        机制层会自动跳过该项（不影响期权与现货部分）。")
    L.append("")
    L.append("  怎么办（任选其一）：")
    L.append("    1) 手动补下载：运行 code\\fetch_margin.py --backfill 4")
    L.append("    2) 检查定时任务「每日下载沪深两融数据」是否正常执行")
    L.append("    3) 先继续跑：期权/现货不受影响，两融项留空")
    L.append("!" * 60)
    return L