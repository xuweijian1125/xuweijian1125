"""run_backfill.py — 一键全量补跑（v1.0）

规则（写死，不提供跳过/部分补跑开关）：
1. 日期范围 = raw 现货池里检测到的**全部**交易日，从最早到最新，逐日升序；
2. 每日按固定顺序跑**全部 8 个业务脚本**：00→02→03→04→05→05b→06→07；
3. 不管产物是否已存在、是否跑过，一律重算并覆盖；
4. 任一脚本任一天失败 → **立即停止并报错**，不继续往后传错数据；
5. 累积表（features_history / structure_events_history）在开跑前**归档并清空**，
   由本次全量重跑重建 —— 否则 upsert 只覆盖同键，
   "本次已不再产生"的陈旧事件会残留，做不到"产物一律刷新到本次结果"。

为什么清空累积表是安全的：
本工具强制全量、不允许跳跃式补跑，故本次会重算 raw 里的每一个交易日，
清空后重建的内容与"完整历史"等价，不会丢数据。
清空前一律先复制到 backups/backfill_<时间戳>/，可回滚。

用法：
    python code/run_backfill.py            # 全量补跑
    python code/run_backfill.py --dry-run  # 只打印计划，不写任何数据
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT_ENV = os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_PROJECT_ROOT_ENV) if _PROJECT_ROOT_ENV else SCRIPT_DIR.parent

RAW_DIR = PROJECT_ROOT / "data" / "raw"
LOG_DIR = PROJECT_ROOT / "logs"
BACKUP_ROOT = PROJECT_ROOT / "backups"

# 固定执行顺序，写死不可配置
SCRIPT_ORDER = [
    "00_validate.py",
    "02_compute_indicators.py",
    "03_spot_features.py",
    "04_percentile.py",
    "05_validate_leadlag.py",
    "05b_structure_validation.py",
    "06_report.py",
    "07_scorecard.py",
]

# 需要清空重建的累积表（相对 PROJECT_ROOT）
CUMULATIVE_TABLES = [
    Path("data") / "features" / "features_history.parquet",
    Path("data") / "validation" / "structure_events_history.parquet",
]


def _resolve_code_dir() -> Path:
    """优先用 releases/current.txt 指向的版本，与一键运行同源。"""
    cur_file = PROJECT_ROOT / "releases" / "current.txt"
    if cur_file.exists():
        ver = cur_file.read_text(encoding="utf-8").strip()
        d = PROJECT_ROOT / "releases" / ver / "code"
        if d.is_dir():
            return d
    return SCRIPT_DIR


def detect_dates() -> list[str]:
    """从 raw 现货池文件名提取全部交易日，升序去重。

    只认现货池（含"现货"或"观察"），避免把期权文件名的日期混进来。
    """
    if not RAW_DIR.exists():
        return []
    dates = set()
    for f in RAW_DIR.iterdir():
        if f.suffix.lower() not in (".xls", ".xlsx", ".csv"):
            continue
        if not ("现货" in f.name or "观察" in f.name):
            continue
        for m in re.finditer(r"(20\d{6})", f.stem):
            dates.add(m.group(1))
    return sorted(dates)


def backup_and_clear_cumulative(stamp: str, dry_run: bool) -> Path:
    """归档并清空累积表，返回备份目录。"""
    bk = BACKUP_ROOT / f"backfill_{stamp}"
    if dry_run:
        print(f"  [dry-run] 将备份并清空 {len(CUMULATIVE_TABLES)} 张累积表 -> {bk}")
        return bk
    bk.mkdir(parents=True, exist_ok=True)
    for rel in CUMULATIVE_TABLES:
        src = PROJECT_ROOT / rel
        if not src.exists():
            print(f"  [跳过] 累积表不存在: {rel}")
            continue
        dst = bk / rel.name
        shutil.copy2(src, dst)
        # 同时归档 .bak（若有），便于完整回滚
        bak = src.with_suffix(src.suffix + ".bak")
        if bak.exists():
            shutil.copy2(bak, bk / (rel.name + ".bak"))
        src.unlink()
        if bak.exists():
            bak.unlink()
        print(f"  [归档+清空] {rel} -> {dst}")
    return bk


def run_one(code_dir: Path, script: str, date: str, log_file: Path) -> tuple[bool, float, str]:
    cmd = [sys.executable, str(code_dir / script), "--date", date]
    env = os.environ.copy()
    env["OPTION_PROJECT_ROOT"] = str(PROJECT_ROOT)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    start = time.time()
    proc = subprocess.run(
        cmd, cwd=str(PROJECT_ROOT), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    dur = time.time() - start
    out = proc.stdout or ""
    with open(log_file, "a", encoding="utf-8") as lf:
        lf.write("\n" + "=" * 60 + "\n")
        lf.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {' '.join(cmd)}\n")
        lf.write("=" * 60 + "\n")
        lf.write(out)
        lf.flush()
    return proc.returncode == 0, dur, out


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description="一键全量补跑（规则写死，不支持部分补跑）")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划，不写任何数据")
    args = ap.parse_args()

    code_dir = _resolve_code_dir()
    dates = detect_dates()

    print("=" * 64)
    print("  一键全量补跑")
    print("=" * 64)
    print(f"项目根目录: {PROJECT_ROOT}")
    print(f"代码目录:   {code_dir}")
    print(f"模式:       {'dry-run（不写数据）' if args.dry_run else '实际执行'}")

    if not dates:
        print(f"\n[错误] {RAW_DIR} 下未检测到现货池日期，无法补跑")
        return 1

    missing = [s for s in SCRIPT_ORDER if not (code_dir / s).exists()]
    if missing:
        print(f"\n[错误] 代码目录缺少脚本: {missing}")
        return 1

    print(f"\n[计划] 交易日 {len(dates)} 个（升序）: {dates}")
    print(f"[计划] 每日按序跑 {len(SCRIPT_ORDER)} 个脚本:")
    for s in SCRIPT_ORDER:
        print(f"         {s}")
    print(f"[计划] 总调用次数 = {len(dates)} × {len(SCRIPT_ORDER)} = {len(dates) * len(SCRIPT_ORDER)}")
    print("[规则] 不管是否跑过，一律重算覆盖；任一步失败立即停止")
    print("[规则] 累积表先归档再清空，由本次全量重建（消除陈旧残留）")

    # 两融兜底提醒：批量补跑按整批汇总一次，不逐日刷屏。
    # 只提醒不阻断，检查本身出错也不能搞崩补跑。
    try:
        sys.path.insert(0, str(code_dir))
        from common.margin_check import check_margin_data
        _bad, _lag = [], []
        for d in dates:
            _r = check_margin_data(d)
            if _r["status"] in ("missing", "no_dir"):
                _bad.append(d)
            elif _r["status"] == "lag":
                _lag.append(d)
        if _bad:
            print("")
            print("!" * 60)
            print(f"[警告] 以下交易日缺沪市两融数据（自动下载可能失败）：{_bad}")
            print("       影响：这些日期的两融信息与去杠杆判断会缺失，")
            print("             机制层自动跳过该项，期权与现货部分不受影响。")
            print("       补救：运行 code\\fetch_margin.py --backfill 6 后重跑补跑。")
            print("!" * 60)
        if _lag:
            print(f"[提示] 以下日期深市两融尚未披露（晚一天属正常）：{_lag}")
        if not _bad and not _lag:
            print(f"[OK] 两融数据齐全（{len(dates)} 个交易日）")
    except Exception as e:
        print(f"[提示] 两融检查未能执行（不影响补跑）: {type(e).__name__}: {e}")

    if args.dry_run:
        backup_and_clear_cumulative("dryrun", dry_run=True)
        print("\n[dry-run] 未写入任何数据，结束。")
        return 0

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    LOG_DIR.mkdir(exist_ok=True)
    log_file = LOG_DIR / f"backfill_{stamp}.log"

    print("\n[准备] 归档并清空累积表")
    bk = backup_and_clear_cumulative(stamp, dry_run=False)
    print(f"  备份目录: {bk}")
    print(f"  日志: {log_file}")

    total_ok = 0
    t0 = time.time()
    for i, d in enumerate(dates, 1):
        print(f"\n{'#' * 64}")
        print(f"# 日期 {i}/{len(dates)}: {d}")
        print(f"{'#' * 64}")
        for j, s in enumerate(SCRIPT_ORDER, 1):
            print(f"  [{j}/{len(SCRIPT_ORDER)}] {s} ...", end="", flush=True)
            ok, dur, out = run_one(code_dir, s, d, log_file)
            if ok:
                total_ok += 1
                print(f" OK ({dur:.1f}s)")
            else:
                print(f" 失败 ({dur:.1f}s)")
                print("\n" + "!" * 64)
                print(f"[中断] {d} 的 {s} 返回非零，立即停止。")
                print("       后续日期依赖前面结果，继续跑会把错数据往后传。")
                print("!" * 64)
                print("\n最后 25 行输出:")
                print("-" * 64)
                print("\n".join(out.splitlines()[-25:]))
                print("-" * 64)
                print(f"\n已完成 {total_ok} 次调用；日志: {log_file}")
                print(f"回滚累积表: 从 {bk} 复制回原路径")
                return 2

    elapsed = time.time() - t0
    print("\n" + "=" * 64)
    print(f"  全部完成：{len(dates)} 天 × {len(SCRIPT_ORDER)} 脚本 = {total_ok} 次，全部成功")
    print(f"  耗时 {elapsed:.1f}s")
    print("=" * 64)
    print(f"日志: {log_file}")
    print(f"累积表改前备份: {bk}")
    print(f"最新日报: {PROJECT_ROOT / '最新日报.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())