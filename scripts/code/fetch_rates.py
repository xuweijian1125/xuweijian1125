"""fetch_rates.py (v0.1.0) — 利率抓取+交叉验证任务（下载两融任务的一部分）。

用户要求（2026-11-23）：把利率抓取入口从一键启动转移到「下载两融」任务，
每次激活下载两融 bat 时一同抓取并验证利率，并给出
「抓取是否成功 / 验证是否成功」的状态说明。

只读抓取 + 落缓存 data/rates/，**不修改 pricing 配置**。
02 计算层在 run 时按 verified 读取缓存入模（见 02 v0.3.5）。

用法：
    python code/fetch_rates.py             # 抓最近5个交易日（与两融同窗口）
    python code/fetch_rates.py --date 20261120
    python code/fetch_rates.py --backfill 11
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

SCRIPT_VERSION = "0.1.0"
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

from common.risk_free import get_rate_state, rate_label, LABEL_REAL  # noqa: E402

MODULE_INFO = {
    "name": "fetch_rates.py",
    "version": "0.1.0",
    "inputs": ["中债国债收益率曲线接口", "中国货币网Shibor接口"],
    "outputs": ["data/rates/risk_free_{date}.json", "控制台抓取/验证状态说明"],
    "key_functions": ["main", "_recent_weekdays"],
    "preserved_features": [
        "只读抓取落缓存，不改 pricing 配置",
        "逐日给出 抓取成功?/验证成功? 状态",
        "与两融同窗口（最近5个交易日），失败不阻断",
    ],
    "known_pitfalls": ["非交易日/未发布返回空，记为抓取失败而非报错"],
}


def _recent_weekdays(end: datetime, n: int) -> list[str]:
    out, cur = [], end
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur.strftime("%Y%m%d"))
        cur -= timedelta(days=1)
    return sorted(out)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="利率抓取+交叉验证（下载两融任务一部分）")
    ap.add_argument("--date", default=None)
    ap.add_argument("--backfill", type=int, default=0)
    args = ap.parse_args()

    end = datetime.strptime(args.date, "%Y%m%d") if args.date else datetime.now()
    dates = _recent_weekdays(end, args.backfill) if args.backfill > 0 else _recent_weekdays(end, 5)

    print("=" * 62)
    print("  利率抓取 + 交叉验证（中债取值 / 货币网验证）")
    print("=" * 62)
    _FC = {"ok": "成功", "not_published": "未披露(正常等待)", "fail": "真失败"}
    _VC = {"ok": "成功", "not_published": "未披露(正常等待)",
           "fail": "真失败", "mismatch": "校验未通过"}
    n_fetch = n_verify = n_pending = n_fail = 0
    for d8 in dates:
        s = get_rate_state(d8, refresh=True)
        fc = s.get("fetch_class", "fail")
        vc = s.get("verify_class", "fail")
        verified = rate_label(s) == LABEL_REAL
        n_fetch += (fc == "ok")
        n_verify += verified
        n_pending += (fc == "not_published")
        n_fail += (fc == "fail")
        cb = s.get("chinabond") or {}
        sh = s.get("shibor") or {}
        print(f"[{d8}] 抓取:{_FC.get(fc, fc)} 验证:{_VC.get(vc, vc)} "
              f"标签:{'真实验证利率' if verified else '系统估算利率'}")
        if fc == "ok":
            print(f"    中债1年 {cb.get('yield_pct')}%  货币网1Y {sh.get('yield_pct') if sh else '—'}%")
        if not verified:
            print(f"    原因: {s.get('note', '')}")
    print("-" * 62)
    print(f"完成：抓取成功 {n_fetch}，未披露(正常等待) {n_pending}，真失败 {n_fail}；"
          f"验证成功 {n_verify}/{len(dates)}")
    print("说明：未披露=尚未到发布时间（中债当日傍晚/货币网当日11:00），次日自动补；")
    print("      真失败=已过发布时间仍缺或接口异常，才需人工介入。仅 verified 入模。")
    return 0


if __name__ == "__main__":
    sys.exit(main())