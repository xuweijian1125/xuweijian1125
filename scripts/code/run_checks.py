"""run_checks.py — 一键体检（给不懂代码的人用）

把 pytest 与 3 个数值验证脚本包起来，输出中文结论。
不需要记任何命令，双击 8_一键体检.bat 即可。

v1.1 新增：体检完成后在 工作区/10_体检报告.md 生成 MD 报告。
- 固定文件名，每次体检**覆盖刷新**（不堆积历史文件）；
- 报告时间 = **本次体检的实际运行时间**；
- 环境缺依赖（退出码2）时也会写报告，说明为何没跑成。

退出码：0 全部通过，1 有失败，2 环境缺依赖
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent

# 项目根不再用 SCRIPT_DIR.parent（2026-12-25 批次3）。
# 体检产出的是**证据**（工作区/10_体检报告.md）：从 releases/<版本>/code/
# 运行时报告落进版本副本，真实项目根的体检报告永不刷新，而副本那份永远不会
# 被任何检查发现 —— 等于「体检通过」这句话有两个互不相通的版本。
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from common.paths import get_project_root  # noqa: E402

PROJECT_ROOT = get_project_root()
TESTS_DIR = PROJECT_ROOT / "tests"
WORKSPACE_DIR = PROJECT_ROOT / "工作区"
REPORT_FILE = WORKSPACE_DIR / "10_体检报告.md"

VERIFY_SCRIPTS = [
    ("评分口径一致性", "verify_gex_scale_fix.py"),
    ("期权定价公式", "verify_bs_fix.py"),
    ("配置生效与保护", "verify_config_fix.py"),
    # v0.2.78：用户要求单列此项。05 的 B区代理假设（H1-H4）与提前量扫描
    # 原先只有合成数据的单测覆盖，若在真实数据上崩溃，单测仍全绿、
    # 体检也只显示「测试通过」——而这条验证链路其实已断却无人知晓。
    ("B区验证链路可运行", "verify_b_proxy_pipeline.py"),
    # v0.2.79（用户指出的第3条）：02 的模块常量 RISK_FREE_RATE=0.0 只是兜底，
    # 运行时被真实利率覆盖并写入 rf_used 列。但此前无任何检查验证
    # 「实际入模值 == 该日真实披露值」。功能测试通过 ≠ 这个口径通过。
    ("利率入模一致性", "verify_rate_consistency.py"),
    # v0.2.79（用户指出的第5条）：双目录机制下，改了 code/ 没发布时，
    # 体检测的是工作目录、线上跑的是 releases/ 副本，结论会错配。
    ("双目录一致性", "verify_dual_dir_consistency.py"),
    # v0.3.1（用户确认）：期权方向层是核心功能（方向判断从现货主导改为期权主导），
    # 但只有合成数据单测覆盖。真实数据故障会被两处静默掩盖：
    #   ① 06r 用 try/except 包住导入，模块坏时整段消失不报错
    #   ② 分位全 NaN 时报告显示"样本不足"，看似正常实则计算失败
    # 本项能区分「样本不足」与「算不出来」这两种情况。
    ("期权方向链路可运行", "verify_option_direction.py"),
    # v0.3.47（批8-C 前置）：06c 的 run() 必须 return 0（否则 run_one_date
    # 见非零即 break，主日报都出不来），所以失败无法靠退出码传递。此前失败
    # 只 print [跳过] 就蒸发——整张卡静默不生成而日链照常绿、体检 8/8 全过。
    # 本项读 data/card_status.json 把「设计内跳过」与「代码异常失败」分开，
    # 并实核产物存在且非空（账本说好不算，盘上真有才算）。
    ("解读卡生成状态", "verify_card_status.py"),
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


def _current_version() -> str:
    """读运行版本，与一键运行/一键补跑同源。"""
    f = PROJECT_ROOT / "releases" / "current.txt"
    if f.exists():
        try:
            # BOM 防护：同 tech_profile/run_backfill，避免版本号带 \ufeff
            return f.read_text(encoding="utf-8-sig").strip()
        except Exception:
            return "（读取失败）"
    return "（未启用版本隔离）"


def _build_tech_profile() -> str:
    """生成技术档案章节。失败时降级为提示，不影响体检结论。

    档案独立成模块（tech_profile.py），便于单独调用与测试。
    """
    try:
        sys.path.insert(0, str(SCRIPT_DIR))
        from tech_profile import build_profile
        return build_profile(PROJECT_ROOT)
    except Exception as e:
        return (
            "## 系统技术档案\n\n"
            f"⚠ 本次未能生成技术档案：{type(e).__name__}: {e}\n\n"
            "体检结论不受影响。档案缺失时可单独运行：\n"
            "```\npython code/tech_profile.py\n```\n"
        )


def _build_roadmap() -> str:
    """生成方案进度表章节。失败时降级为提示，不影响体检结论。

    进度表独立成模块（roadmap.py），门槛与当前值全自动核算，
    避免方案与门槛随时间被遗忘或写错。
    """
    try:
        sys.path.insert(0, str(SCRIPT_DIR))
        from roadmap import build_roadmap
        return build_roadmap(PROJECT_ROOT)
    except Exception as e:
        return (
            "## 方案进度表\n\n"
            f"⚠ 本次未能生成进度表：{type(e).__name__}: {e}\n\n"
            "体检结论不受影响。可单独运行：\n"
            "```\npython code/roadmap.py\n```\n"
        )


def _write_roadmap_files() -> tuple[Path | None, Path | None]:
    """独立写 工作区/11_方案进度表.md 与机器可读快照。

    独立成文件的理由：体检报告含技术档案已上千行，
    进度表单独一份便于日常只看进度；同时体检报告内也附一份，
    保证"一次体检看全"。快照供下次对比进度变化。
    """
    md_p = snap_p = None
    try:
        sys.path.insert(0, str(SCRIPT_DIR))
        from roadmap import build_roadmap, snapshot
        WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
        md_p = WORKSPACE_DIR / "11_方案进度表.md"
        header = (
            "# 方案进度表\n\n"
            f"> 生成：{datetime.now():%Y-%m-%d %H:%M:%S}\n"
            "> 每次一键体检自动覆盖刷新；门槛与进度由代码自动核算。\n\n"
        )
        md_p.write_text(header + build_roadmap(PROJECT_ROOT), encoding="utf-8")
        d = PROJECT_ROOT / "data"
        d.mkdir(parents=True, exist_ok=True)
        snap_p = d / "roadmap_snapshot.json"
        snap_p.write_text(json.dumps(snapshot(PROJECT_ROOT),
                                     ensure_ascii=False, indent=2),
                          encoding="utf-8")
    except Exception as e:
        print(f"[警告] 进度表文件写入失败（不影响体检结论）: {e}")
    return md_p, snap_p


def write_report(results: list[tuple[str, bool, str]],
                 details: dict[str, str],
                 started: datetime,
                 exit_code: int,
                 env_error: str = "") -> Path | None:
    """把工作区/10_体检报告.md 刷新为本次体检结果。

    固定文件名、每次覆盖：用户要求"每次体检自动刷新"，
    故不按时间戳建新文件，避免工作区堆积。
    报告时间取 started（本次体检开始时刻），不是文件修改时间。
    """
    finished = datetime.now()
    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)

    if exit_code == 0:
        verdict = f"✅ 全部通过（{passed}/{total}）"
        # v0.2.79（用户指出的第4条）：原advice写「可以放心出日报」过强。
        # 体检只覆盖代码逻辑与数值口径，不覆盖行情数据正确性、
        # 日报文本口径、数据新鲜度。说「放心」会让人误以为
        # 前几轮发现的那类文本口径问题也被覆盖了。
        advice = ("**代码逻辑与数值口径通过。** 但本体检不覆盖："
                  "① 行情数据本身是否正确（通达信导出可能有缺漏/重复）；"
                  "② 日报文本口径（一句话与信号清单是否同源、安全垫/崩溃价表述）；"
                  "③ 数据新鲜度与完整性；"
                  "④ 07 命中率等统计结论的可信度（需样本达门槛）。"
                  "出日报前仍建议抽查当日一句话与信号清单是否一致。")
    elif exit_code == 2:
        verdict = "⚠️ 未能执行（环境缺依赖）"
        advice = "先按下方提示装好依赖，再重新体检。"
    else:
        verdict = f"❌ 有 {total - passed} 项未通过（{passed}/{total} 通过）"
        advice = ("建议先不要改动代码，把本报告的失败详情发给 AI 排查。"
                  "体检未通过不代表日报一定错，但说明某处逻辑与预期不符。")

    lines = [
        "# 体检报告\n",
        f"> 体检时间：{started:%Y-%m-%d %H:%M:%S}",
        f"> 完成时间：{finished:%Y-%m-%d %H:%M:%S}",
        f"> 耗时：{(finished - started).total_seconds():.1f} 秒",
        f"> 运行版本：{_current_version()}",
        f"> 项目根目录：{PROJECT_ROOT}",
        "",
        "> 本报告每次一键体检自动覆盖刷新，只保留最近一次结果。",
        "",
        "## 结论\n",
        f"**{verdict}**\n",
        advice,
        "",
    ]

    if env_error:
        lines += ["## 环境问题\n", "```", env_error.strip(), "```", ""]

    if results:
        lines += ["## 各项结果\n", "| 检查项 | 结果 | 说明 |", "|---|---|---|"]
        for label, ok, detail in results:
            mark = "✅ 通过" if ok else "❌ 未通过"
            safe = str(detail).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {label} | {mark} | {safe} |")
        lines.append("")

    failed = [(label, details.get(label, "")) for label, ok, _ in results if not ok]
    if failed:
        lines += ["## 失败详情\n"]
        for label, detail in failed:
            lines += [f"### {label}\n", "```",
                      (detail or "（无输出）").strip(), "```", ""]

    lines += [
        "## 说明\n",
        "- 功能测试项数由 pytest 实际统计，不写死；新增测试会自动计入。",
        f"- 数值/链路验证脚本位于 tests/（当前 {len(VERIFY_SCRIPTS)} 个），"
        "缺失会记为未通过（属文件缺失，非逻辑错误）。",
        "- 「B区验证链路可运行」用当天真实数据跑一次 05 的 H1-H4 与提前量扫描，"
        "只验证链路能跑通，不判断假设是否成立（那由样本量达标后自动决定）。",
        "- 本报告只反映代码逻辑与数值口径，不代表行情数据本身正确。",
        "",
        "---\n",
    ]

    # v1.3: 方案进度表放在技术档案之前——它是"接下来做什么"，
    # 比"现在有什么"更常被查阅，故置前。
    lines.append(_build_roadmap())
    lines.append("\n---\n")

    # v1.2: 附全量技术档案，供 AI 设计新功能前查阅，避免冲突与重复。
    # 档案由 AST 静态提取，不引用人工文档，避免"文档说有代码没有"。
    lines.append(_build_tech_profile())

    # 进度表另存独立文件 + 机器可读快照，便于日常只看进度、下次对比变化
    _write_roadmap_files()

    try:
        WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
        REPORT_FILE.write_text("\n".join(lines), encoding="utf-8")
        return REPORT_FILE
    except Exception as e:
        print(f"[警告] 体检报告写入失败（不影响体检结论）: {e}")
        return None


def _announce_report(p: Path | None) -> None:
    if p is not None:
        print(f"  体检报告已刷新：{p}")
        print()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    started = datetime.now()

    _hr()
    print("  期权观测系统 — 一键体检")
    _hr()
    print()

    if not check_pytest_available():
        msg = ("没有安装 pytest，无法跑测试。\n"
               "请复制下面这行到命令行执行一次（只需一次）：\n"
               "    python -m pip install pytest\n"
               "装好后再双击本体检即可。")
        print("[环境缺依赖] 没有安装 pytest，无法跑测试。")
        print()
        print("请复制下面这行到命令行执行一次（只需一次）：")
        print("    python -m pip install pytest")
        print()
        print("装好后再双击本体检即可。")
        print()
        _announce_report(write_report([], {}, started, 2, env_error=msg))
        return 2

    results: list[tuple[str, bool, str]] = []
    details: dict[str, str] = {}
    n_steps = 1 + len(VERIFY_SCRIPTS)

    # ---- 1. pytest ----
    # v1.1: 项数不再写死（原硬编码"22 项"与实际不符），由 pytest 实际统计。
    print(f"[1/{n_steps}] 正在跑功能测试 ...")
    # 注意：pytest.ini 的 addopts 已含 -q，命令行不能再加 -q，
    # 否则叠加成 -qq 会抑制 "N passed" 汇总行，导致项数取不到。
    code, out = _run([sys.executable, "-m", "pytest", "--no-header"])
    ok = code == 0
    tail = [ln for ln in out.strip().splitlines() if ln.strip()]
    import re
    m = re.search(r"(\d+)\s+passed", out)
    n_passed = m.group(1) if m else ""
    m_all = re.findall(r"(\d+)\s+(passed|failed|error|skipped)", out)
    n_total = str(sum(int(v) for v, _ in m_all)) if m_all else ""
    label = f"功能测试（{n_total} 项）" if n_total else "功能测试"
    if ok:
        summary = f"{n_passed} 项全部通过" if n_passed else "全部通过"
    else:
        summary = tail[-1] if tail else "(无输出)"
        details[label] = "\n".join(tail[-40:])
    results.append((label, ok, summary))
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
        print(f"[{i}/{n_steps}] 正在验证：{label} ...")
        if not path.exists():
            results.append((label, False, f"找不到 {fname}"))
            details[label] = f"文件缺失: {path}"
            print(f"      未通过 — 找不到 {fname}")
            print()
            continue
        code, out = _run([sys.executable, str(path)])
        ok = code == 0
        lines = [ln for ln in out.splitlines() if ln.strip()]
        overall = next((ln for ln in lines if ln.startswith("总体:")), "")
        results.append((label, ok, overall or ("通过" if ok else "未通过")))
        if not ok:
            details[label] = "\n".join(lines[-30:])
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
        print("  代码逻辑与数值口径通过。")
        print("  未覆盖：行情数据正确性 / 日报文本口径 / 数据新鲜度 / 统计结论可信度。")
        _hr("-")
        print()
        _announce_report(write_report(results, details, started, 0))
        return 0

    _hr("-")
    print(f"  有 {total - passed} 项未通过（{passed}/{total} 通过）")
    print("  建议：先不要改动代码，把体检报告发给 AI 排查。")
    print("  注意：体检未通过不代表日报一定错，但说明某处逻辑与预期不符。")
    _hr("-")
    print()
    _announce_report(write_report(results, details, started, 1))
    return 1


if __name__ == "__main__":
    sys.exit(main())
