"""backfill_rates.py (v0.1.0) — 利率历史补抓（只读抓取 + 落缓存）。

用途：把系统已有交易日的真实利率逐日补回 data/rates/，并探测接口可回溯范围。
**不修改 pricing.risk_free_rate，不改任何业务数据**，只写利率缓存。

用法：
    python code/backfill_rates.py              # 补 features_history 里全部交易日
    python code/backfill_rates.py --probe      # 额外探测接口能回溯多久
    python code/backfill_rates.py --start 20260101 --end 20261120
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

SCRIPT_VERSION = "0.1.0"

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from common.risk_free import (  # noqa: E402
    get_rate_state, RATE_DIR, CHINAMONEY_URL, CHINAMONEY_PAGE,
    fetch_chinabond, fetch_shibor,
)

MODULE_INFO = {
    "name": "backfill_rates.py",
    "version": "0.1.0",
    "inputs": ["data/features/features_history.parquet", "中债/货币网公开接口"],
    "outputs": ["data/rates/risk_free_{date}.json（逐日缓存）", "控制台补抓报告"],
    "key_functions": ["main", "probe_range", "backfill"],
    "preserved_features": [
        "只读抓取，不改 pricing 配置与业务数据",
        "逐日落缓存，已存在可跳过",
        "探测接口回溯范围，如实报告取不到的日期",
    ],
    "known_pitfalls": [
        "货币网 ShiborHis 默认只返回近约21个交易日，更早日期需日期参数",
        "非交易日接口可能返回空曲线，须记为取不到而非报错",
    ],
}


def _iso(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:]}"


def history_dates() -> list[str]:
    p = PROJECT_ROOT / "data" / "features" / "features_history.parquet"
    if not p.exists():
        return []
    h = pd.read_parquet(p, columns=["date"])
    return sorted(h["date"].astype(str).unique().tolist())


def probe_shibor_params(date_iso: str) -> None:
    """探测货币网接口是否支持按日期取更早数据。"""
    print("\n[探测] 货币网 Shibor 日期参数支持情况")
    cands = [
        f"{CHINAMONEY_URL}&startDate={date_iso}&endDate={date_iso}",
        f"{CHINAMONEY_URL}&startDate={date_iso}&endDate={date_iso}&pageSize=30",
        f"{CHINAMONEY_URL}&date={date_iso}",
    ]
    for url in cands:
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0", "Referer": CHINAMONEY_PAGE})
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read().decode("utf-8", errors="replace"))
            recs = d.get("records") or []
            dates = [str(x.get("showDateCN", "")) for x in recs]
            hit = date_iso in dates
            print(f"  {'✅命中' if hit else '✗未命中'} {url.split('ShiborHis')[-1][:60]}"
                  f" → 返回{len(recs)}条, 范围 {min(dates) if dates else '-'}~{max(dates) if dates else '-'}")
            if hit:
                return
        except Exception as e:
            print(f"  ✗失败 {type(e).__name__}: {str(e)[:60]}")
        time.sleep(0.3)


def probe_range() -> None:
    """探测中债曲线能回溯多久（抽样若干历史日）。"""
    print("\n[探测] 中债国债收益率曲线可回溯范围（抽样）")
    today = datetime.now()
    for days_ago in (30, 90, 180, 365, 730):
        d = today - timedelta(days=days_ago)
        while d.weekday() >= 5:
            d -= timedelta(days=1)
        iso = d.strftime("%Y-%m-%d")
        cb = fetch_chinabond(iso)
        if cb:
            print(f"  ✅ {iso}（{days_ago}天前）1年期 {cb['yield_pct']:.4f}%")
        else:
            print(f"  ✗ {iso}（{days_ago}天前）取不到")
        time.sleep(0.4)


def backfill(dates: list[str], refresh: bool = False) -> dict:
    print(f"\n[补抓] 共 {len(dates)} 个交易日")
    stat = {"verified": 0, "unverified": 0, "estimated": 0}
    rows = []
    for i, d8 in enumerate(dates, 1):
        cache = RATE_DIR / f"risk_free_{d8}.json"
        if cache.exists() and not refresh:
            try:
                s = json.loads(cache.read_text(encoding="utf-8"))
            except Exception:
                s = get_rate_state(d8, refresh=True)
        else:
            s = get_rate_state(d8, refresh=True)
            time.sleep(0.4)
        st = s.get("status", "estimated")
        stat[st] = stat.get(st, 0) + 1
        cb = s.get("chinabond") or {}
        sh = s.get("shibor") or {}
        rows.append((d8, st, cb.get("yield_pct"), sh.get("yield_pct")))
        print(f"  [{i}/{len(dates)}] {d8} {st:<10} "
              f"中债={cb.get('yield_pct') if cb else '—'} "
              f"Shibor={sh.get('yield_pct') if sh else '—'}")
    print("\n" + "=" * 62)
    print("  补抓结果汇总")
    print("=" * 62)
    n = len(dates)
    for k, label in (("verified", "真实利率·已验证"),
                     ("unverified", "真实利率·未验证"),
                     ("estimated", "仅系统估算")):
        v = stat.get(k, 0)
        print(f"  {label:<18} {v}/{n}" + (f"  ({v / n:.0%})" if n else ""))
    got = stat.get("verified", 0) + stat.get("unverified", 0)
    print(f"\n  取到真实利率合计：{got}/{n}" + (f"（{got / n:.0%}）" if n else ""))
    print(f"  缓存目录：{RATE_DIR}")
    return stat


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="利率历史补抓（只读，不改定价配置）")
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--probe", action="store_true", help="额外探测接口回溯范围")
    ap.add_argument("--refresh", action="store_true", help="已有缓存也重抓")
    args = ap.parse_args()

    print("=" * 62)
    print("  利率历史补抓（只读抓取，不改 pricing 配置）")
    print("=" * 62)

    if args.start and args.end:
        d0 = datetime.strptime(args.start, "%Y%m%d")
        d1 = datetime.strptime(args.end, "%Y%m%d")
        dates = []
        cur = d0
        while cur <= d1:
            if cur.weekday() < 5:
                dates.append(cur.strftime("%Y%m%d"))
            cur += timedelta(days=1)
    else:
        dates = history_dates()
    if not dates:
        print("[提示] 没有可补的交易日（features_history 为空）")
        return 0

    if args.probe:
        probe_shibor_params(_iso(dates[0]))
        probe_range()

    backfill(dates, args.refresh)
    return 0


if __name__ == "__main__":
    sys.exit(main())