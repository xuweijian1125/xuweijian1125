"""fetch_margin.py — 每日下载沪深两融明细到 D:\\办公文件\\融资融券数据

设计要点（都是实测得出的约束）：
1. **沪市**：静态 xls，URL 带日期，列名带"本日"前缀，数值为纯数字，**有融资偿还额**。
2. **深市**：api/report/ShowReport 接口，返回 xlsx，列名无"本日"，
   数值**带千分位逗号**（字符串），**没有融资偿还额**列。
3. **深市比沪市晚一天披露**：实测 11-13 沪市有数据、深市返回空表（3.6KB）。
   故本脚本对深市额外回补前一天，避免最新日永远缺。
4. 空表不覆盖已有文件：交易所未披露时返回只有表头的 3.6KB 文件，
   若直接落盘会把之前的好数据挤掉（按日期命名不会，但会留下误导性空文件）。
5. 只写下载目录，**不碰期权系统 data/raw**，接入由 03/05b 侧另行读取。

用法：
    python fetch_margin.py                 # 下载今天（深市另回补前一天）
    python fetch_margin.py --date 20261113 # 指定日期
    python fetch_margin.py --backfill 6    # 回补最近6个交易日
"""

from __future__ import annotations

import argparse
import random
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

# 显式把本脚本所在目录加入搜索路径：common 包与脚本同级，不应依赖调用方 cwd
_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common.paths import get_margin_dir

# 下载落盘目录：由 paths.get_margin_dir() 统一定位，不再硬编码盘符
OUT_DIR = get_margin_dir()

SSE_URL = ("https://www.sse.com.cn/market/dealingdata/overview/margin/a/"
           "rzrqjygk{date}.xls")
SSE_REFERER = "https://www.sse.com.cn/market/othersdata/margin/detail/"

SZSE_URL = ("http://www.szse.cn/api/report/ShowReport?SHOWTYPE=xlsx"
            "&CATALOGID=1837_xxpl&txtDate={date}&tab2PAGENO=1"
            "&random={rnd}&TABKEY=tab2")
SZSE_REFERER = "http://www.szse.cn/disclosure/margin/margin/index.html"

UA = {"User-Agent": "Mozilla/5.0"}

# 小于此字节数视为空表/错误页（实测深市空表约 3.6KB，正常约 145KB；
# 沪市正常约 483KB）
MIN_BYTES_SSE = 50_000
MIN_BYTES_SZSE = 20_000


def _is_trading_day(d: datetime) -> bool:
    """仅按周末粗判；法定节假日由交易所返回空表兜底。"""
    return d.weekday() < 5


def _recent_trading_days(end: datetime, n: int) -> list[datetime]:
    out = []
    cur = end
    while len(out) < n:
        if _is_trading_day(cur):
            out.append(cur)
        cur -= timedelta(days=1)
    return sorted(out)


def _download(url: str, referer: str, dst: Path, min_bytes: int) -> tuple[str, str]:
    """返回 (状态, 说明)。状态: ok / empty / skip / fail"""
    if dst.exists() and dst.stat().st_size >= min_bytes:
        return "skip", f"已存在 {dst.stat().st_size}B"
    try:
        req = urllib.request.Request(url, headers={**UA, "Referer": referer})
        with urllib.request.urlopen(req, timeout=90) as r:
            data = r.read()
    except Exception as e:
        return "fail", f"{type(e).__name__}: {e}"

    head = data[:4]
    if head not in (b"\xd0\xcf\x11\xe0", b"PK\x03\x04"):
        return "empty", f"非表格响应 {len(data)}B（可能非交易日/未披露）"
    if len(data) < min_bytes:
        return "empty", f"空表 {len(data)}B（交易所尚未披露）"

    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(dst)
    return "ok", f"{len(data)}B"


def fetch_one(d: datetime) -> dict:
    ds8 = d.strftime("%Y%m%d")
    ds_iso = d.strftime("%Y-%m-%d")
    res = {"date": ds8}

    sse_dst = OUT_DIR / f"沪市两融_{ds8}.xls"
    st, msg = _download(SSE_URL.format(date=ds8), SSE_REFERER, sse_dst, MIN_BYTES_SSE)
    res["sse"] = f"{st}: {msg}"

    time.sleep(0.5)

    szse_dst = OUT_DIR / f"深市两融_{ds8}.xlsx"
    st2, msg2 = _download(SZSE_URL.format(date=ds_iso, rnd=random.random()),
                          SZSE_REFERER, szse_dst, MIN_BYTES_SZSE)
    res["szse"] = f"{st2}: {msg2}"
    return res


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description="下载沪深两融明细")
    ap.add_argument("--date", help="指定日期 YYYYMMDD")
    ap.add_argument("--backfill", type=int, default=0,
                    help="回补最近N个交易日（含指定日或今天）")
    args = ap.parse_args()

    end = (datetime.strptime(args.date, "%Y%m%d") if args.date
           else datetime.now())

    if args.backfill > 0:
        days = _recent_trading_days(end, args.backfill)
    else:
        # 周末/节假日没有两融数据：把目标回退到最近交易日，
        # 避免对非交易日发请求、把必然的 404 记成"下载失败"（实测周六踩过）。
        # 法定节假日仍由交易所空表兜底（_is_trading_day 只粗判周末）。
        anchor = end
        while not _is_trading_day(anchor):
            anchor -= timedelta(days=1)
        # 深市晚一天披露：额外回补前一个交易日，避免最新日永远缺
        prev = anchor - timedelta(days=1)
        while not _is_trading_day(prev):
            prev -= timedelta(days=1)
        days = sorted({prev, anchor})

    print("=" * 60)
    print("  沪深两融明细下载")
    print("=" * 60)
    print(f"输出目录: {OUT_DIR}")
    print(f"目标日期: {[d.strftime('%Y%m%d') for d in days]}")
    print()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    n_ok = n_empty = n_fail = 0
    for d in days:
        r = fetch_one(d)
        print(f"[{r['date']}]")
        print(f"   沪市 {r['sse']}")
        print(f"   深市 {r['szse']}")
        for k in ("sse", "szse"):
            if r[k].startswith("ok") or r[k].startswith("skip"):
                n_ok += 1
            elif r[k].startswith("empty"):
                n_empty += 1
            else:
                n_fail += 1
        time.sleep(0.5)

    print()
    print(f"完成：成功/已存在 {n_ok}，空表未披露 {n_empty}，失败 {n_fail}")
    print("说明：深市通常比沪市晚一天披露，空表属正常，次日会自动补上。")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())