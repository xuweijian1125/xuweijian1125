"""postflight_check.py — 动态验证

用现有数据跑新版本的 06_report，对比日报锚点是否完整。
不写真实数据，只写 verify_tmp/。

产物：工作区/08_验证报告.md
返回码：0 通过，2 失败
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
RELEASES_DIR = PROJECT_ROOT / "releases"
CURRENT_FILE = RELEASES_DIR / "current.txt"
SNAPSHOTS_DIR = PROJECT_ROOT / "snapshots"
WORKSPACE_DIR = PROJECT_ROOT / "工作区"
VERIFY_TMP = PROJECT_ROOT / "verify_tmp"

# 版本选择规则统一取自 auto_version（单一真相源）。
# 此前本文件写 max(≠current)：current 已是最高版时会选中更旧的版本，
# 于是「验证通过」校验的其实是旧代码（实测 current=v0.3.47 时选中 v0.3.46）。
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from auto_version import find_pending_release  # noqa: E402


def _read_current() -> str:
    if not CURRENT_FILE.exists():
        return ""
    return CURRENT_FILE.read_text(encoding="utf-8").strip()


def _load_baseline() -> dict:
    p = SNAPSHOTS_DIR / "baseline_LATEST.json"
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def _find_target_version() -> str:
    """待验证的新版本：严格大于 current 的最小者。委托 auto_version。"""
    return find_pending_release(RELEASES_DIR, _read_current())


def _latest_data_date() -> str:
    p = PROJECT_ROOT / "data" / "features" / "features_history.parquet"
    if not p.exists():
        return ""
    try:
        import pandas as pd
        df = pd.read_parquet(p, columns=["date"])
        dates = sorted(df["date"].astype(str).unique())
        return dates[-1] if dates else ""
    except Exception:
        return ""


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    baseline = _load_baseline()
    if not baseline:
        print(f"[错误] 找不到基线快照")
        return 2

    target = _find_target_version()
    if not target:
        # 修复后这才是正确路径：releases/ 下没有比 current 更高的版本，
        # 说明当前在役版本已是最新、无需验证。此前本函数会退回去选 max(≠current)
        # 即更旧的版本，跑出「验证通过」的假绿灯。
        print(f"[跳过] 没有比 current（{_read_current() or '未设置'}）更高的版本，当前已是最新，无需验证")
        return 2

    report_06 = RELEASES_DIR / target / "code" / "06_report.py"
    if not report_06.exists():
        print(f"[错误] {report_06} 不存在")
        return 2

    data_date = _latest_data_date()
    if not data_date:
        print("[错误] features_history.parquet 里没有日期数据")
        return 2

    print(f"[验证] 目标版本: {target}")
    print(f"[验证] 数据日期: {data_date}")

    if VERIFY_TMP.exists():
        shutil.rmtree(VERIFY_TMP)
    VERIFY_TMP.mkdir(parents=True)

    env = os.environ.copy()
    env["OPTION_PROJECT_ROOT"] = str(PROJECT_ROOT)
    # 2026-12-24 报告迁移：验证会跑新版 06_report，其「最新日报.md」落盘改到「日报」文件夹。
    # 用 env 把验证期的 latest/归档报告隔离到 verify_tmp，避免验证失败（不切换版本）时
    # 坏报告已覆盖真实日报文件夹里的好报告。归档已由 --output-dir 隔离，这里再隔离 latest。
    env["OPTION_LATEST_REPORTS_DIR"] = str(VERIFY_TMP / "latest")
    env["OPTION_REPORTS_DIR"] = str(VERIFY_TMP)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    cmd = [
        sys.executable, str(report_06),
        "--date", data_date,
        "--output-dir", str(VERIFY_TMP),
    ]
    print(f"[验证] 跑 06: {' '.join(cmd)}")
    proc = subprocess.run(
        cmd, cwd=str(PROJECT_ROOT), env=env,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )

    lines = [
        f"# 动态验证报告\n",
        f"> 生成：{datetime.now():%Y-%m-%d %H:%M:%S}",
        f"> 目标版本：{target}",
        f"> 数据日期：{data_date}",
        "",
    ]

    if proc.returncode != 0:
        lines.append("## 运行 06 失败\n")
        lines.append(f"返回码：{proc.returncode}\n")
        lines.append("**stdout**：\n```")
        lines.append(proc.stdout[-3000:] if proc.stdout else "（空）")
        lines.append("```\n")
        lines.append("**stderr**：\n```")
        lines.append(proc.stderr[-3000:] if proc.stderr else "（空）")
        lines.append("```")
        WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
        (WORKSPACE_DIR / "08_验证报告.md").write_text("\n".join(lines), encoding="utf-8")
        print(f"[失败] 06 返回码 {proc.returncode}")
        print(f"  详见 工作区/08_验证报告.md")
        return 2

    new_report = VERIFY_TMP / f"daily_report_{data_date}.md"
    if not new_report.exists():
        print(f"[错误] 06 没有生成 {new_report}")
        return 2

    new_text = new_report.read_text(encoding="utf-8")
    base_anchors = set(baseline.get("report_anchors", []))
    new_anchors = {a for a in base_anchors if a in new_text}
    missing = base_anchors - new_anchors

    lines.append("## 锚点对比\n")
    lines.append(f"- 基线锚点：{len(base_anchors)} 个")
    lines.append(f"- 新日报包含：{len(new_anchors)} 个")
    lines.append(f"- 缺失：{len(missing)} 个\n")

    if missing:
        lines.append("**缺失锚点**：")
        for a in sorted(missing):
            lines.append(f"- ❌ `{a}`")
        lines.append("")
        lines.append("**结论**：❌ 失败，锚点丢失")
        result = 2
    else:
        lines.append("**结论**：✅ 通过，所有基线锚点都在新日报中")
        result = 0

    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    (WORKSPACE_DIR / "08_验证报告.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"[OK] 验证报告 -> {WORKSPACE_DIR / '08_验证报告.md'}")

    if missing:
        print(f"\n[失败] 缺失 {len(missing)} 个锚点")
        for a in sorted(missing):
            print(f"  - {a}")
        return 2
    print(f"\n[通过] 所有锚点都在")
    return 0


if __name__ == "__main__":
    sys.exit(main())