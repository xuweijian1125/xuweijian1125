"""verify_card_status.py — 解读卡生成状态检查（体检项 · 批8-C 前置）

为什么需要这一项（用户 2026-12-25「解决 06c 的 fail-soft 问题」）：
    06c 的 run() **必须** return 0 —— run_one_date 见非零退出即 break，
    后果是整条日链断、主日报都出不来。所以失败无法通过退出码传递。

    此前失败只 `print("[跳过] …")` 就蒸发：整张解读卡静默不生成，
    而日链照常绿、体检 8/8 全过 —— 静默失败被合法化。

    v0.1.2 起 06c 把运行结果落到 data/card_status.json，本项读它，
    把「设计内跳过」与「代码异常失败」彻底分开。

判定口径（★全部动态读取，绝不写死日期 —— 136 号两起体检失败均因断言
写死历史事实）：
    - 账本不存在        → 通过（降级）：从未运行，无法判定
    - status == failed  → **失败**（核心：真失败必须报警）
    - status == skipped → 通过 + 打印 reason（设计内跳过）
    - status == ok      → 通过，并实核产物：
        · 账本记录的 bytes < MIN_HTML_BYTES → 失败（空壳产物）
        · 盘上一个目标都不在：当天日 → 失败；历史日 → 通过 + 提示
          （一键整理可能清理旧产物，不该拿历史文件在场性判死）
    - 账本 data_date 落后 features 最新日 → 通过 + 提示
      （当天可能还没跑，**不得判失败**，否则盘前/周末跑体检必炸）

MIN_HTML_BYTES 与账本路径**从 06c 源码解析**，不在此处写死副本。

输出格式与其它 verify_*.py 一致：末行 `总体: ...`，退出码 0=通过。
"""
from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path

SCRIPT_VERSION = "0.1.0"

SCRIPT_DIR = Path(__file__).resolve().parent
# 项目根：env 优先（假树夹具铁律 —— exec_module 前必 setenv）
_ROOT_ENV = os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_ROOT_ENV) if _ROOT_ENV else SCRIPT_DIR.parent

CARD_SCRIPT = PROJECT_ROOT / "code" / "06c_betting_card.py"
FEATURES_PQ = PROJECT_ROOT / "data" / "features" / "features_history.parquet"
_DATE_COLS = ("data_date", "trade_date", "date")

# 兜底值：源码里读不到常量时使用（与 06c 保持一致）
_DEFAULT_MIN_BYTES = 1024
_DEFAULT_STATUS_REL = ("data", "card_status.json")


def _read_card_constants() -> tuple[int, Path]:
    """从 06c 源码解析 MIN_HTML_BYTES 与账本路径，避免在此写死副本。"""
    min_bytes = _DEFAULT_MIN_BYTES
    status_rel = _DEFAULT_STATUS_REL
    try:
        tree = ast.parse(CARD_SCRIPT.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if "MIN_HTML_BYTES" in names and isinstance(node.value, ast.Constant):
                min_bytes = int(node.value.value)
            elif "CARD_STATUS_REL" in names and isinstance(node.value, ast.Tuple):
                status_rel = tuple(
                    e.value for e in node.value.elts if isinstance(e, ast.Constant)
                )
    except Exception as e:                      # noqa: BLE001
        print(f"      [提示] 解析 06c 常量失败，用兜底值（{e}）")
    return min_bytes, PROJECT_ROOT.joinpath(*status_rel)


def _features_latest() -> str:
    """动态读 features 最新交易日（YYYYMMDD 字符串）；读不到返回空串。"""
    if not FEATURES_PQ.exists():
        return ""
    try:
        import pandas as pd

        df = pd.read_parquet(FEATURES_PQ)
        col = next((c for c in _DATE_COLS if c in df.columns), None)
        if col is None or df.empty:
            return ""
        s = df[col].dropna()
        if s.empty:
            return ""
        v = s.max()
        return str(v)[:10].replace("-", "").replace("/", "")
    except Exception as e:                      # noqa: BLE001
        print(f"      [提示] 读 features 最新日失败（{e}）")
        return ""


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if not CARD_SCRIPT.exists():
        print(f"[失败] 找不到解读卡脚本: {CARD_SCRIPT}")
        print("总体: 失败 — 解读卡脚本缺失")
        return 1

    min_bytes, status_path = _read_card_constants()
    print(f"[1/3] 读取状态账本 {status_path.relative_to(PROJECT_ROOT)} ...")
    print(f"      产物非空下限（取自 06c 源码）: {min_bytes} 字节")

    if not status_path.exists():
        print("      账本不存在 —— 从未运行或早于 v0.1.2")
        print("总体: 通过（降级）— 账本不存在，从未运行，无法判定")
        return 0

    try:
        rec = json.loads(status_path.read_text(encoding="utf-8"))
    except Exception as e:                      # noqa: BLE001
        print(f"[失败] 账本无法解析: {type(e).__name__}: {e}")
        print("总体: 失败 — 状态账本损坏，无法判定")
        return 1

    status = str(rec.get("status", ""))
    ddate = str(rec.get("data_date", "") or "")
    stage = str(rec.get("stage", "") or "")
    reason = str(rec.get("reason", "") or "")
    exc_type = str(rec.get("exception_type", "") or "")
    nbytes = int(rec.get("bytes", 0) or 0)
    targets = [Path(t) for t in rec.get("targets", []) or []]
    ver = str(rec.get("script_version", "") or "")
    gen_at = str(rec.get("generated_at", "") or "")

    print(f"      status={status} ｜ data_date={ddate or '—'} ｜ bytes={nbytes}")
    print(f"      记录时间={gen_at or '—'} ｜ 脚本版本={ver or '—'}")

    # ---- 2. 三态判定 ----
    print("[2/3] 状态判定 ...")

    if status == "failed":
        print(f"[失败] 解读卡运行失败（stage={stage or '—'}"
              f"{('，' + exc_type) if exc_type else ''}）")
        if reason:
            print(f"      原因: {reason}")
        print(f"总体: 失败 — 解读卡 {stage or ''} 阶段异常，卡未生成")
        return 1

    if status not in ("ok", "skipped"):
        print(f"[失败] 账本 status 取值非法: {status!r}（应为 ok/skipped/failed）")
        print(f"总体: 失败 — 账本 status 非法值 {status!r}")
        return 1

    if status == "skipped":
        print(f"      设计内跳过（CardSkip），不报警")
        if reason:
            print(f"      原因: {reason}")
        print(f"总体: 通过 — 设计内跳过：{reason[:60] or '缺依赖/对照日无数据'}")
        # ★必须在此返回。缺这一句会掉进下面的产物核验：skipped 的 bytes 恒为 0，
        # 被判成「空壳产物」返回 1 —— 每月到期日、历史不足 2 日等设计内跳过
        # 会让体检天天报红；且 run_checks 取首个「总体:」行会显示「通过」却 RC≠0。
        return 0

    # status == ok：实核产物
    print("      账本称成功 —— 实核产物（账本说好不算，盘上真有才算）")
    if nbytes < min_bytes:
        print(f"[失败] 账本记 status=ok 但 bytes={nbytes} < 下限 {min_bytes}：空壳产物")
        print(f"总体: 失败 — 解读卡产物空壳（{nbytes} 字节）")
        return 1

    present = [t for t in targets if t.exists() and t.stat().st_size >= min_bytes]
    for t in targets:
        mark = "在场" if t.exists() else "不在"
        size = t.stat().st_size if t.exists() else 0
        print(f"      [{mark}] {size} 字节 — {t.name}")

    if not present:
        latest = _features_latest()
        if latest and ddate == latest:
            print(f"[失败] 当天（{ddate}）产物一个都不在场，账本却称成功")
            print("总体: 失败 — 当天解读卡产物缺失")
            return 1
        print("      [提示] 产物均不在原位（可能被一键整理清理），账本日非最新日，不判失败")

    # ---- 3. 新鲜度（只提示，不判失败）----
    print("[3/3] 新鲜度核对 ...")
    latest = _features_latest()
    if not latest:
        print("      features 最新日读不到 —— 跳过新鲜度比较")
    elif ddate and ddate < latest:
        print(f"      [提示] 账本日 {ddate} 落后 features 最新日 {latest}"
              f"（当天可能尚未运行，不判失败）")
    elif ddate:
        print(f"      账本日 {ddate} == features 最新日 {latest}")
    else:
        print(f"      账本未记 data_date；features 最新日 {latest}")

    tail = f"data_date={ddate or '—'}、{nbytes} 字节、产物在场 {len(present)}/{len(targets)}"
    if status == "skipped":
        return 0
    print(f"总体: 通过 — 解读卡生成正常（{tail}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
