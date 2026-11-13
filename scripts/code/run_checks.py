"""run_checks.py — 一键体检（给不懂代码的人用）

把 pytest 与 3 个数值验证脚本包起来，输出中文结论。
不需要记任何命令，双击 8_一键体检.bat 即可。

退出码：0 全部通过，1 有失败，2 环境缺依赖
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
TESTS_DIR = PROJECT_ROOT / "tests"

VERIFY_SCRIPTS = [
    ("评分口径一致性", "verify_gex_scale_fix.py"),
    ("期权定价公式", "verify_bs_fix.py"),
    ("配置生效与保护", "verify_config_fix.py"),
]


def _hr(char: str = "=") -> None:
    print(char * 62)


def _run(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(
        cmd, cwd=str(PROJECT_ROOT),
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def check_pytest_available() -> bool:
    code, _ = _run([sys.executable, "-m", "pytest", "--version"])
    return code == 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    _hr()
    print("  期权观测系统 — 一键体检")
    _hr()
    print()

    if not check_pytest_available():
        print("[环境缺依赖] 没有安装 pytest，无法跑测试。")
        print()
        print("请复制下面这行到命令行执行一次（只需一次）：")
        print("    python -m pip install pytest")
        print()
        print("装好后再双击本体检即可。")
        return 2

    results: list[tuple[str, bool, str]] = []

    # ---- 1. pytest ----
    print("[1/4] 正在跑功能测试（22 项）...")
    code, out = _run([sys.executable, "-m", "pytest", "-q", "--no-header"])
    ok = code == 0
    tail = [ln for ln in out.strip().splitlines() if ln.strip()]
    # pytest -q 成功时输出形如 "......  [100%]"，对不懂代码的人没意义，
    # 这里换成中文计数；失败时保留原始尾部便于排查。
    if ok:
        import re
        m = re.search(r"(\d+)\s+passed", out)
        summary = f"{m.group(1)} 项全部通过" if m else "全部通过"
    else:
        summary = tail[-1] if tail else "(无输出)"
    results.append(("功能测试（22 项）", ok, summary))
    print(f"      {'通过' if ok else '未通过'} — {summary}")
    if not ok:
        print()
        print("      失败详情：")
        for ln in tail[-25:]:
            print(f"        {ln}")
    print()

    # ---- 2~4. 数值验证 ----
    for i, (label, fname) in enumerate(VERIFY_SCRIPTS, start=2):
        path = TESTS_DIR / fname
        print(f"[{i}/4] 正在验证：{label} ...")
        if not path.exists():
            results.append((label, False, f"找不到 {fname}"))
            print(f"      未通过 — 找不到 {fname}")
            print()
            continue
        code, out = _run([sys.executable, str(path)])
        ok = code == 0
        lines = [ln for ln in out.splitlines() if ln.strip()]
        overall = next((ln for ln in lines if ln.startswith("总体:")), "")
        results.append((label, ok, overall or ("通过" if ok else "未通过")))
        print(f"      {'通过' if ok else '未通过'}")
        if not ok:
            print()
            print("      失败详情：")
            for ln in lines[-20:]:
                print(f"        {ln}")
        print()

    # ---- 汇总 ----
    _hr()
    print("  体检结果")
    _hr()
    for label, ok, detail in results:
        mark = "[通过]" if ok else "[未通过]"
        print(f"  {mark} {label}")
    print()

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    if passed == total:
        _hr("-")
        print(f"  全部通过（{passed}/{total}）")
        print("  系统计算逻辑正常，可以放心出日报。")
        _hr("-")
        return 0

    _hr("-")
    print(f"  有 {total - passed} 项未通过（{passed}/{total} 通过）")
    print("  建议：先不要改动代码，把上面的失败详情发给 AI 排查。")
    print("  注意：体检未通过不代表日报一定错，但说明某处逻辑与预期不符。")
    _hr("-")
    return 1


if __name__ == "__main__":
    sys.exit(main())
