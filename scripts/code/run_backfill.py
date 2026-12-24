"""run_backfill.py — 一键全量补跑（v1.1）

规则（写死，不提供跳过/部分补跑开关）：
0. **数据准备阶段**（v1.1 新增）：开跑前先把 raw 全部交易日的
   **两融**（fetch_margin.fetch_one 逐日）与**利率**（get_rate_state 逐日，
   中债取值/货币网交叉验证）抓齐落缓存；已存在自动跳过，未披露记正常等待，
   真失败只警告不阻断（诚实降级，计算层按缺失/估算处理）。
1. 日期范围 = raw 现货池里检测到的**全部**交易日，从最早到最新，逐日升序；
2. 每日按固定顺序跑**全部 11 个业务脚本**：00→02→03→04→05→05b→06v→06→06b→06r→07
   （v1.1 加入 06b；v0.2.76 补 06r/06v；E10 把 06v 提到消费方之前，
   解读报告 06r 读当日因果结果，不再错读上一日）；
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
# v1.1: 加入 06b（B2B日报+PDF+微信长图+盘友圈文章稿），与新增产出模块对齐。
SCRIPT_ORDER = [
    "00_validate.py",
    "02_compute_indicators.py",
    "03_spot_features.py",
    "04_percentile.py",
    "05_validate_leadlag.py",
    "05b_structure_validation.py",
    # E10(2026-12-01)：06v 必须先于 06r——解读报告读当日 causal_check json，
    # 旧序 06r 在 06v 前会读到上一日结论（静默错日）。与 run_all 同序。
    "06v_causal_check.py",
    "06_report.py",
    "06b_b2b_report.py",
    # v0.2.76：原清单漏了 06r/06v，导致「一键补跑」只出日报，
    # 不出解读报告与因果检验，两份产物在补跑日期上缺席。
    "06r_interpret_report.py",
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
        # BOM 防护：带 BOM 时 utf-8 会留下 \ufeff，拼成 releases/\ufeffvX/code
        # → 目录不存在 → 静默回落到工作区 code/，跑的不是当前发布版。
        ver = cur_file.read_text(encoding="utf-8-sig").strip()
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


def prepare_data(code_dir: Path, dates: list[str], dry_run: bool) -> None:
    """数据准备阶段（v1.1）：补跑前把 raw 全部交易日的两融+利率抓齐落缓存。

    - 两融：fetch_margin.fetch_one 逐日；已存在自动 skip，未披露=正常等待，
      真失败只警告不阻断（计算层按缺失处理，诚实降级）。
    - 利率：get_rate_state(refresh=True) 逐日（中债取值/货币网交叉验证），
      仅 verified 入模；未披露/真失败记状态，不阻断。
    与「下载两融.bat」同源同口径，保证补跑用的两融/利率缓存是最新真实数据。
    """
    print("\n[数据准备] 抓取两融 + 利率（raw 全部交易日，已存在自动跳过）")
    if dry_run:
        print(f"  [dry-run] 将逐日抓两融+利率，共 {len(dates)} 个交易日，不写数据")
        return
    sys.path.insert(0, str(code_dir))
    from datetime import datetime as _dt
    # 两融
    try:
        import fetch_margin as _fm
        n_ok = n_pending = n_fail = 0
        for d8 in dates:
            r = _fm.fetch_one(_dt.strptime(d8, "%Y%m%d"))
            for k in ("sse", "szse"):
                v = r[k]
                if v.startswith("ok") or v.startswith("skip"):
                    n_ok += 1
                elif v.startswith("not_published") or v.startswith("empty"):
                    n_pending += 1
                else:
                    n_fail += 1
            time.sleep(0.3)
        print(f"  两融：成功/已存在 {n_ok}，未披露(正常等待) {n_pending}，真失败 {n_fail}")
        if n_fail:
            print("  [警告] 部分两融真失败，对应日期两融项将缺失（诚实降级，不阻断补跑）")
    except Exception as e:
        print(f"  [警告] 两融抓取未能执行（不阻断）: {type(e).__name__}: {e}")
    # 利率
    try:
        from common.risk_free import get_rate_state, rate_label, LABEL_REAL
        n_real = n_pending = n_fail = 0
        for d8 in dates:
            s = get_rate_state(d8, refresh=True)
            if rate_label(s) == LABEL_REAL:
                n_real += 1
            elif s.get("fetch_class") == "not_published":
                n_pending += 1
            else:
                n_fail += 1
            time.sleep(0.3)
        print(f"  利率：真实验证 {n_real}，未披露(正常等待) {n_pending}，"
              f"估算/真失败 {n_fail}（仅 verified 入模）")
    except Exception as e:
        print(f"  [警告] 利率抓取未能执行（不阻断）: {type(e).__name__}: {e}")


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
            print(f"[提示] 以下交易日暂缺沪市两融数据：{_bad}")
            print("       下方[数据准备]阶段会自动逐日补抓；若仍未披露则次日自动补，")
            print("       真失败/超窗仍缺的日期两融项缺失，机制层自动跳过（诚实降级）。")
            print("!" * 60)
        if _lag:
            print(f"[提示] 以下日期深市两融尚未披露（晚一天属正常）：{_lag}")
        if not _bad and not _lag:
            print(f"[OK] 两融数据齐全（{len(dates)} 个交易日）")
    except Exception as e:
        print(f"[提示] 两融检查未能执行（不影响补跑）: {type(e).__name__}: {e}")

    # 原始数据完整性门禁（v1.3）：文件齐全性 + 通达信是否算完，任一不满足
    # 直接整体停止，不抓数据不清表不算指标；等补齐/重新导出后再补跑。
    try:
        sys.path.insert(0, str(code_dir))
        from common.raw_integrity import (
            check_raw_date, format_block_message, missing_optional,
        )
        blocked = False
        for d in dates:
            ok, problems = check_raw_date(RAW_DIR, d)
            if not ok:
                for line in format_block_message(d, problems):
                    print(line)
                blocked = True
            else:
                for line in missing_optional(RAW_DIR, d):
                    print(f"[提示] {d}: {line}")
        if blocked:
            print("[停止] 等数据补齐/重新导出后再补跑。未执行任何操作。")
            return 1
        print("[OK] 原始数据完整性检查通过（上海+深圳文件齐全，IV/Greeks 已算完）")
    except Exception as e:
        print(f"[停止] 原始数据完整性检查未能执行（{type(e).__name__}: {e}），"
              f"无法确认数据是否算完，本次不补跑。")
        return 1

    # 数据准备阶段（v1.1）：抓齐两融+利率，再进入逐日计算
    prepare_data(code_dir, dates, args.dry_run)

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
    from common.paths import get_latest_reports_dir
    print(f"最新日报: {get_latest_reports_dir(PROJECT_ROOT) / '最新日报.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())