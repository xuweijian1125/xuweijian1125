"""run_all.py - 一键启动器

项目结构：
  scripts/                    ← PROJECT_ROOT
    一键运行.bat / 查看数据.bat / SYSTEM_MAP.md / CHANGELOG.md
    code/                     ← SCRIPT_DIR（本文件所在）
      *.py
    data/
    logs/
    backups/

v1.1 变更（2026-11-09）：
- extract_date 从"取第一个匹配日期"改为"取最大日期"，避免固定跑 raw 里最早那天；
- 启动时打印 raw 中检测到的所有日期，明确"将跑哪一天"；
- 新增 --all-pending：扫 features_history 已处理日期，自动补齐 raw 中未处理的天（可选，不传则只跑最新一天）。
"""

import argparse
import importlib.util
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent          # scripts/code/ 或 releases/vX.Y.Z/code/
_PROJECT_ROOT_ENV = os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_PROJECT_ROOT_ENV) if _PROJECT_ROOT_ENV else SCRIPT_DIR.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
VALIDATED_DIR = PROJECT_ROOT / "data" / "validated"
INDICATORS_DIR = PROJECT_ROOT / "data" / "indicators"
FEATURES_HISTORY = PROJECT_ROOT / "data" / "features" / "features_history.parquet"
LOG_DIR = PROJECT_ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)

REQUIRED_PACKAGES = ["pandas", "numpy", "scipy", "pyarrow", "openpyxl"]


def check_dependencies():
    missing = []
    for pkg in REQUIRED_PACKAGES:
        if importlib.util.find_spec(pkg) is None:
            missing.append(pkg)
    return missing


def find_raw_files():
    if not RAW_DIR.exists():
        return []
    return sorted(
        p for p in RAW_DIR.iterdir()
        if p.suffix.lower() in (".xls", ".xlsx", ".csv")
    )


def extract_all_dates(files):
    """返回 raw 中出现的所有 20YYYYMMDD，升序去重。"""
    dates = set()
    for f in files:
        for m in re.finditer(r'(20\d{6})', f.stem):
            dates.add(m.group(1))
    return sorted(dates)


def extract_date(files, user_date=None):
    """v1.1：取最大日期（最新交易日），而不是第一个。"""
    if user_date:
        return user_date
    dates = extract_all_dates(files)
    return dates[-1] if dates else None


def load_history_dates():
    """读 features_history.parquet 里已有的 date 集合（字符串 YYYYMMDD）。"""
    if not FEATURES_HISTORY.exists():
        return set()
    try:
        import pandas as pd
        df = pd.read_parquet(FEATURES_HISTORY, columns=["date"])
        return set(df["date"].astype(str).unique())
    except Exception as e:
        print(f"[提示] 读取 features_history 失败（忽略）: {e}")
        return set()


# 2026-12-24: 因果检验层已整体移除，系统以解读市场情绪为方向，
# 不再有需要提前于消费方执行的证据脚本。常量保留为空集供既有引用兼容；
# 执行序恢复为纯字典序。
EVIDENCE_SCRIPTS = set()


def discover_scripts(skip_prefixes):
    scripts = []
    for p in sorted(SCRIPT_DIR.glob("[0-9][0-9]*_*.py")):
        prefix = p.name[:2]
        if prefix in skip_prefixes:
            continue
        scripts.append(p)
    return scripts


def run_script(script, extra_args, log_file):
    cmd = [sys.executable, str(script)] + extra_args
    start = time.time()
    with open(log_file, "a", encoding="utf-8") as lf:
        lf.write("\n" + "=" * 60 + "\n")
        lf.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] 运行: {' '.join(cmd)}\n")
        lf.write("=" * 60 + "\n")
        lf.flush()
        proc = subprocess.run(
            cmd,
            cwd=str(PROJECT_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        lf.write(proc.stdout or "")
        lf.flush()
    duration = time.time() - start
    return proc.returncode == 0, duration, proc.stdout or ""


def pause_if_interactive():
    try:
        input("\n按回车退出...")
    except EOFError:
        pass


def _warn_margin(data_date):
    """两融数据缺失提醒（只提醒，不阻断）。

    两融由 fetch_margin.py 下载（双击「下载两融.bat」手动跑，或计划任务
    「每日下载沪深两融数据」于次日 09:30 静默跑），可能因断网、关机、
    交易所改版等失败。用户明确要求一键启动时被告知，故在此检查。

    任何异常都吞掉：提醒功能本身绝不能把主流程搞崩。
    """
    try:
        sys.path.insert(0, str(SCRIPT_DIR))
        from common.margin_check import check_margin_data, format_margin_warning
        res = check_margin_data(data_date)
        for line in format_margin_warning(res):
            print(line)
        if res.get("status") == "ok":
            print(f"[OK] 两融数据齐全（沪深 {data_date}）")
    except Exception as e:
        print(f"[提示] 两融数据检查未能执行（不影响主流程）: {type(e).__name__}: {e}")


def _warn_rate(data_date):
    """利率状态提醒（v1.3，只提醒不阻断，只读缓存不重新抓取）。

    与两融提醒对称：启动时告知当日利率取没取到、验没验证、入模用真实还是估算。
    抓取归「下载两融.bat / 09:30定时任务」管，这里只读 get_rate_state 缓存状态。
    任何异常都吞掉：提醒功能本身绝不能把主流程搞崩。
    """
    try:
        sys.path.insert(0, str(SCRIPT_DIR))
        from common.risk_free import get_rate_state, rate_label, LABEL_REAL
        s = get_rate_state(data_date, refresh=False)
        lab = rate_label(s)
        fc = s.get("fetch_class", "fail")
        vc = s.get("verify_class", "fail")
        _FC = {"ok": "成功", "not_published": "未披露(正常等待)", "fail": "真失败"}
        _VC = {"ok": "成功", "not_published": "未披露(正常等待)",
               "fail": "真失败", "mismatch": "校验未通过"}
        if lab == LABEL_REAL:
            print(f"[OK] 利率：真实验证利率 {s.get('rate_used_pct', 0.0):.4f}%（已入模）"
                  f"｜抓取{_FC.get(fc, fc)} 验证{_VC.get(vc, vc)}")
        else:
            print(f"[提示] 利率：系统估算利率 {s.get('rate_used_pct', 0.0):.4f}%（未采信真实利率）"
                  f"｜抓取{_FC.get(fc, fc)} 验证{_VC.get(vc, vc)}")
            note = s.get("note", "")
            if note:
                print(f"       原因：{note}")
            if fc == "not_published":
                print("       属正常等待（中债当日傍晚/货币网当日11:00发布），次日自动补；不阻断。")
            elif fc == "fail":
                print("       已过发布时间仍取不到，属异常；GEX 按估算利率计算，可信度降低。")
    except Exception as e:
        print(f"[提示] 利率状态检查未能执行（不影响主流程）: {type(e).__name__}: {e}")


def _rate_gate(data_date):
    """利率门禁（v1.4）：计算前的**致命**校验，返回 True=放行 / False=阻断。

    与 _warn_rate 职责分离：_warn_rate 是「启动提醒」(非致命，吞异常)，
    本函数是「计算前门禁」(致命，与原始数据完整性门禁同一句『宁停勿算错』)。
    两者各自独立取值，互不影响。

    设计依据：利率是所有 IV/Greeks 的定价输入，rf=0 会把 GEX 算成误导性数值，
    故已过发布时间仍取不到真实利率必须停（而非像两融那样降级 NaN）。
    但 not_published（未到发布时间）是设计内正常态，阻断会让每天早晨的日链
    永久卡死，故只提示放行；risk_free v0.2.0 起缓存会在傍晚自动失效重取自愈。

    判据全部复用规则层（get_rate_state / rate_label / fetch_class），不写死时间。
    门禁自身取值异常 → 阻断（不能静默放行；下游 02 本就会调 get_rate_state，
    提前在门禁暴露更清晰，与原始数据门禁『自身异常也 return 1』一致）。
    """
    try:
        sys.path.insert(0, str(SCRIPT_DIR))
        from common.risk_free import get_rate_state, rate_label, LABEL_REAL
        # refresh=False：F1 自愈后，缓存若是窗口期内抓的 estimated 且已过发布时点，
        # get_rate_state 内部会自动重取，这里无需强制刷新。
        s = get_rate_state(data_date, refresh=False)
        lab = rate_label(s)
        fc = s.get("fetch_class", "fail")
        if lab == LABEL_REAL:
            print(f"[OK] 利率门禁通过：真实验证利率 {s.get('rate_used_pct', 0.0):.4f}% 可入模")
            return True
        if fc == "fail":
            print(f"[停止] 利率门禁未通过：已过中债发布时间仍取不到真实利率"
                  f"（status={s.get('status', '?')} fetch_class=fail）。")
            print("       利率是所有 IV/Greeks 的定价输入，rf=0 会算出误导性 GEX，故本次不启动。")
            print("       请重跑「下载两融.bat」或 python code/fetch_rates.py 补取后再运行；"
                  "未执行任何计算。")
            return False
        # not_published 或无法判定：窗口期正常态，放行（_warn_rate 已给出详情提示）。
        print(f"[提示] 利率门禁放行：当日利率尚未到发布时间"
              f"（status={s.get('status', '?')} fetch_class={fc}），属窗口期正常等待；不阻断。")
        return True
    except Exception as e:
        print(f"[停止] 利率门禁自身取值失败（{type(e).__name__}: {e}），"
              f"无法确认利率是否可采信，本次不启动。")
        return False


def run_one_date(data_date, scripts, log_file):
    """跑一天：00→07，返回 (ok, results)。"""
    results = []
    overall_ok = True
    for i, script in enumerate(scripts, 1):
        print(f"\n[{i}/{len(scripts)}] 运行 {script.name} (date={data_date}) ...")
        extra = ["--date", data_date] if data_date else []
        ok, dur, output = run_script(script, extra, log_file)
        results.append((script.name, ok, dur, output))
        if ok:
            print(f"  [OK] 完成，耗时 {dur:.1f}s")
        else:
            print(f"  [失败] 耗时 {dur:.1f}s，流程中断")
            print("\n最后 20 行输出:")
            print("-" * 60)
            tail = "\n".join((output or "").splitlines()[-20:])
            print(tail)
            print("-" * 60)
            overall_ok = False
            break
    return overall_ok, results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=None)
    parser.add_argument("--skip", default="")
    parser.add_argument("--open-dir", action="store_true")
    parser.add_argument(
        "--all-pending",
        action="store_true",
        help="补齐 raw 中所有未进 features_history 的日期（默认只跑最新一天）",
    )
    args = parser.parse_args()

    log_file = LOG_DIR / f"run_{datetime.now():%Y%m%d_%H%M%S}.log"

    print("=" * 60)
    print("  量化流程一键启动")
    print("=" * 60)
    print(f"项目根目录: {PROJECT_ROOT}")
    print(f"代码目录:   {SCRIPT_DIR}")
    print(f"日志: {log_file}")

    missing = check_dependencies()
    if missing:
        print(f"\n[错误] 缺少依赖: {', '.join(missing)}")
        print(f"请运行: {sys.executable} -m pip install " + " ".join(missing))
        pause_if_interactive()
        return 1
    print("[OK] 依赖检查通过")

    files = find_raw_files()
    if not files:
        print(f"\n[错误] {RAW_DIR} 下没有 xls/xlsx/csv")
        print(f"请把通达信导出的文件放到: {RAW_DIR}")
        pause_if_interactive()
        return 1
    print(f"[OK] 找到 {len(files)} 个原始文件:")
    for f in files:
        print(f"     - {f.name}")

    raw_dates = extract_all_dates(files)
    if raw_dates:
        print(f"[OK] raw 中检测到的日期: {raw_dates}")

    data_date = extract_date(files, args.date)

    now = datetime.now()
    auto_date = now.strftime("%Y%m%d")
    is_early = now.hour < 12
    if data_date and data_date == auto_date and is_early:
        print(f"\n[提示] 文件名日期 {data_date} = 今天，但现在是凌晨/上午。")
        print(f"       通达信文件名是下载时间，不是交易时间。")
        try:
            d = input("请输入真实交易日（YYYYMMDD，回车沿用文件名日期）: ").strip()
        except EOFError:
            d = ""
        if d:
            data_date = d

    if not data_date:
        print("\n[警告] 无法从文件名提取日期")
        try:
            d = input("请输入数据日期（YYYYMMDD，回车用今天）: ").strip()
        except EOFError:
            d = ""
        data_date = d or auto_date
    print(f"[OK] 数据日期: {data_date}")

    # 两融数据兜底提醒：自动下载可能因断网/关机/交易所改版失败，
    # 用户要求一键启动时必须被告知，不能悄悄跑过去。
    # 只提醒不阻断——两融是增量信息，缺了机制层自动 NaN。
    _warn_margin(data_date)
    _warn_rate(data_date)

    skip = {s.strip() for s in args.skip.split(",") if s.strip()}
    scripts = discover_scripts(skip)
    if not scripts:
        print("\n[错误] 没找到任何 [0-9][0-9]_*.py 脚本")
        pause_if_interactive()
        return 1
    print(f"[OK] 将执行 {len(scripts)} 个脚本:")
    for s in scripts:
        print(f"     - {s.name}")

    # 构造待跑日期列表
    date_queue = []
    if args.all_pending:
        done = load_history_dates()
        pending = [d for d in raw_dates if d not in done]
        if pending:
            print(f"\n[OK] --all-pending：history 已有 {sorted(done)}，待补 {pending}")
            date_queue = pending
        else:
            print(f"\n[OK] --all-pending：没有未处理日期，重跑最新一天 {data_date}")
            date_queue = [data_date]
    else:
        date_queue = [data_date]

    print("\n" + "=" * 60)
    print(f"  将按顺序跑 {len(date_queue)} 个日期: {date_queue}")
    print("=" * 60)

    # 原始数据完整性门禁（v1.3）：文件齐全性 + 通达信是否算完，任一不满足直接停止。
    # 宁停勿算错：缺一个交易所的文件会算成"单边市场"，未算完则把缺失当0/空值
    # 产出误导性指标（如 GEX 伪零）。
    try:
        sys.path.insert(0, str(SCRIPT_DIR))
        from common.raw_integrity import (
            check_raw_date, format_block_message, missing_optional,
        )
        blocked = False
        for d in date_queue:
            ok, problems = check_raw_date(RAW_DIR, d)
            if not ok:
                for line in format_block_message(d, problems):
                    print(line)
                blocked = True
            else:
                for line in missing_optional(RAW_DIR, d):
                    print(f"[提示] {d}: {line}")
        if blocked:
            print("[停止] 等数据补齐/重新导出后再启动。未执行任何计算。")
            pause_if_interactive()
            return 1
        print("[OK] 原始数据完整性检查通过（上海+深圳文件齐全，IV/Greeks 已算完）")
    except Exception as e:
        # 门禁自身异常不能静默放行，但也不把主流程搞崩：如实报告并停止。
        print(f"[停止] 原始数据完整性检查未能执行（{type(e).__name__}: {e}），"
              f"无法确认数据是否算完，本次不启动。")
        pause_if_interactive()
        return 1

    # 利率门禁（v1.4）：原始数据齐全后、计算前的最后一道致命闸。
    # fail（已过发布时点仍取不到真实利率）→ 停止；not_published（窗口期）→ 放行。
    if not _rate_gate(data_date):
        pause_if_interactive()
        return 1

    all_results = []
    overall_ok = True
    for idx, d in enumerate(date_queue, 1):
        if len(date_queue) > 1:
            print(f"\n{'#' * 60}")
            print(f"# 日期 {idx}/{len(date_queue)}: {d}")
            print(f"{'#' * 60}")
        ok, results = run_one_date(d, scripts, log_file)
        all_results.append((d, ok, results))
        if not ok:
            overall_ok = False
            break

    print("\n" + "=" * 60)
    print("  全部完成" if overall_ok else "  流程中断")
    print("=" * 60)
    for d, ok, results in all_results:
        print(f"\n  日期 {d}: {'[OK]' if ok else '[失败]'}")
        for name, s_ok, dur, _ in results:
            print(f"    {'[OK]' if s_ok else '[失败]'} {name}  ({dur:.1f}s)")

    if overall_ok:
        print(f"\n指标输出: {INDICATORS_DIR}")
        print(f"校验输出: {VALIDATED_DIR}")
    print(f"日志: {log_file}")

    if overall_ok and args.open_dir and INDICATORS_DIR.exists():
        try:
            os.startfile(str(INDICATORS_DIR))
        except Exception:
            pass

    if overall_ok:
        try:
            sys.path.insert(0, str(SCRIPT_DIR))
            import update_map
            print("\n[同步] 更新 SYSTEM_MAP.md 自动区 ...")
            update_map.sync()
        except Exception as e:
            print(f"[提示] SYSTEM_MAP 更新失败（不影响主流程）: {e}")

        # 开关自动治理：达到客观开启条件的开关自动开启，并出告知通报。
        # 纯偏好与需人决策的数值不动；任何异常只提示不阻断。
        try:
            sys.path.insert(0, str(SCRIPT_DIR))
            from common.switch_autopilot import run_autopilot
            run_autopilot(date_queue[-1] if date_queue else None)
        except Exception as e:
            print(f"[提示] 开关自动治理未能执行（不影响日报）: {type(e).__name__}: {e}")

    if not overall_ok:
        pause_if_interactive()
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())