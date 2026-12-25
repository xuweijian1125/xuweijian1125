"""postflight_check.py — 动态验证（批8-C：扩围到全部报告脚本）

用现有数据跑新版本的**每一个报告脚本**，逐个校验四件事：
    ① 能跑通（返回码 0）
    ② 产物真的落盘（不是只 print 了 [OK]）
    ③ 产物非空（字节数达标 —— 写盘成功不等于有内容）
    ④ 06 主日报再做基线锚点对比（骨架不得缩水）

不写真实数据，只写 verify_tmp/。

为什么扩围（用户 2026-12-25「解决 06c 的 fail-soft 问题」→ 批8-C 主体）：
    此前只跑 06_report.py。06b/06c/06r 改坏了，验证照样报「通过」——
    实测 06c 静默不生成整张解读卡时，日链绿、体检绿、验证也绿。
    06c 的 run() 恒 return 0（其 docstring 明写：非零退出会让 run_one_date
    break 整条日链、主日报都出不来），所以它的失败**根本无法靠返回码传递**，
    只能从「产物在不在、够不够大、stdout 三态」看出来。

三条设计纪律（都是本项目踩过的坑）：
    ★覆盖清单**动态**从基线挑（名字以 06 开头且基线已收录），不写死四个
      文件名——「校验/测试写死链集合」在本项目已踩坑 5 次，新增 06d 必须
      自动纳入，否则又是假绿灯。
    ★产物名从各脚本 `MODULE_INFO.outputs` 抽取（单一真相源，业务脚本声明
      一次、校验器不复制）；**抽不到就报错**，绝不静默跳过——静默跳过等于
      把「产物为空也判通过」重新合法化，正是扩围前必须先解的 fail-soft。
    ★产物字节下限：06c 从自己源码的 `MIN_HTML_BYTES` 解析（不在此写死副本）；
      md 类产物源码无对应常量，由本校验器自定 `_MIN_MD_BYTES`。

隔离口径（2026-12-25 逐个脚本实测取证，不靠假设）：
    06b 与 06r 即使给了 --output-dir，**仍会往「最新XXX」文件写**
    （06b:530 `_write_latest_with_guard`、06r:1591 `LATEST_FILE.write_text`），
    只靠 env 兜住。故三个 env 缺一不可：
        OPTION_PROJECT_ROOT      项目根（同时是状态账本的锚）
        OPTION_LATEST_REPORTS_DIR  「最新」目录 → verify_tmp/latest
        OPTION_REPORTS_DIR          「归档」目录 → verify_tmp
    实测四脚本（06c 1s／06r 2s／06b 9s／06 1s）跑完，真实日报目录 md5
    零变化、生产 data/card_status.json 时间戳未变。
    ★06c 在隔离态**刻意不写账本**（run() 里 `if isolated: return`），所以
      验证期读不到它的三态账本，只能解析 stdout；两者的对应关系由
      tests/test_postflight_coverage.py 用 AST 锁死，防文案漂移导致误判。

产物：工作区/08_验证报告.md
返回码：0 通过，2 失败
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path, PurePosixPath

SCRIPT_DIR = Path(__file__).resolve().parent

# 版本选择规则、MODULE_INFO 解析、项目根判定统一取自共享层（单一真相源）。
# 此前本文件写 max(≠current)：current 已是最高版时会选中更旧的版本，
# 于是「验证通过」校验的其实是旧代码（实测 current=v0.3.47 时选中 v0.3.46）。
# 项目根此前写 SCRIPT_DIR.parent：从 releases/<版本>/code/ 运行会把验证报告
# 写进版本副本，而分叉那份永远不会被体检发现。
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from auto_version import find_pending_release, load_module_info_static  # noqa: E402
from common.paths import get_project_root  # noqa: E402

PROJECT_ROOT = get_project_root()
RELEASES_DIR = PROJECT_ROOT / "releases"
CURRENT_FILE = RELEASES_DIR / "current.txt"
SNAPSHOTS_DIR = PROJECT_ROOT / "snapshots"
WORKSPACE_DIR = PROJECT_ROOT / "工作区"
VERIFY_TMP = PROJECT_ROOT / "verify_tmp"
REPORT_FILE = WORKSPACE_DIR / "08_验证报告.md"

# 报告脚本判据：名字以 06 开头。基线里凡符合者一律验证（动态，不写死文件名）。
_REPORT_PREFIX = "06"

# md 类产物的非空下限。写盘成功不等于有内容，空壳 md 同样会骗过一切只看
# 退出码或文件存在性的检查。06c 的 HTML 下限不在此定义——从它源码解析。
_MIN_MD_BYTES = 1024

# 单个脚本试跑上限（秒）。06b 会调本机 Word 导 PDF、Pillow 渲长图，
# COM 卡死时必须能超时判失败，不能让验证挂住整条发布链。
_TIMEOUT_SEC = 600

# 06c 隔离态不写账本，三态只能从 stdout 认。★这两个标记与账本 status 的
# 对应关系由 tests/test_postflight_coverage.py 用 AST 锁（防文案漂移误判）。
_SKIP_MARK = "[跳过]"
_FAIL_MARK = "[失败]"

# 三态 → 报告用中文与是否放行
_TRI_CN = {
    "ok": "✅ 产物达标",
    "skipped": "⏭ 设计内跳过",
    "failed": "❌ 脚本报失败",
    "empty": "❌ 产物空壳",
    "missing": "❌ 产物缺失",
    "timeout": "❌ 试跑超时",
    "crash": "❌ 返回码非零",
}
_TRI_PASS = {"ok", "skipped"}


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


# ---------------------------------------------------------------------------
# 纯函数层（可单测，不必真跑脚本）
# ---------------------------------------------------------------------------

def _report_scripts(baseline: dict, code_dir: Path) -> list[str]:
    """待验证的报告脚本清单：基线收录 ∧ 名字以 06 开头 ∧ 副本里真在场。

    ★动态发现，不写死文件名。基线未收录（＝预检也看不见）或副本缺文件都
    属于发布链自身的破损，交给调用方判失败，这里只负责挑出该跑的。
    """
    out = []
    for name in sorted(baseline.get("scripts", {})):
        if not name.startswith(_REPORT_PREFIX):
            continue
        if (code_dir / name).exists():
            out.append(name)
    return out


def _strip_paren(text: str) -> str:
    """剥掉声明里的人类括号注释（全角/半角都要）。"""
    return re.split(r"[(（]", text, maxsplit=1)[0].strip()


def _artifact_template(outputs: list) -> str:
    """从 MODULE_INFO.outputs 抽归档产物名模板（含 `{date}` 的那条）。

    单一真相源：产物名只在业务脚本的 MODULE_INFO 声明一次，本校验器不复制。
    多个 output 指向同名归档（如 06c 的「最新」与「归档」两份同名 HTML）时
    去重后仍是 1 条。

    ★抽不到恰好一条就抛 ValueError——绝不静默跳过。返回空串会让下游
    「产物路径」退化成目录本身，exists() 恒真 ⇒ 又把 fail-soft 请回来了。
    """
    if not isinstance(outputs, list) or not outputs:
        raise ValueError("MODULE_INFO 未声明 outputs 列表，无法确定待校验产物")
    names = set()
    for item in outputs:
        if not isinstance(item, str):
            continue
        bare = _strip_paren(item)
        if "{date}" not in bare:
            continue
        names.add(PurePosixPath(bare.replace("\\", "/")).name)
    if len(names) != 1:
        raise ValueError(
            f"MODULE_INFO.outputs 里含 {{date}} 的归档产物应恰好 1 种，"
            f"实得 {len(names)} 种：{sorted(names)}"
        )
    return names.pop()


def _source_min_bytes(script_path: Path) -> int:
    """产物字节下限：脚本自己声明了 MIN_HTML_BYTES 就用它，否则用 md 下限。

    ★AST 静态读，绝不 exec（exec 会触发导入期副作用，如 06_report 顶层 mkdir）。
    读不到常量不是错误——多数报告脚本本来就没有这个常量。
    """
    try:
        tree = ast.parse(script_path.read_text(encoding="utf-8-sig"))
    except Exception:
        return _MIN_MD_BYTES
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for tgt in node.targets:
            if (isinstance(tgt, ast.Name) and tgt.id == "MIN_HTML_BYTES"
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, int)):
                return int(node.value.value)
    return _MIN_MD_BYTES


def _classify(rc: int, timed_out: bool, stdout: str,
              artifact: Path, min_bytes: int) -> tuple[str, int]:
    """把「跑完了」变成三态判定。★绝不把「产物不在」默认当通过。

    返回 (tri, nbytes)。判定顺序是有意的：
      1. 超时／返回码非零 ⇒ 直接失败（不必再看产物）
      2. 产物在场且字节达标 ⇒ ok（此时 stdout 里的个别提示不算失败）
      3. stdout 有 [失败] ⇒ failed（先于 [跳过]：见下）
      4. 产物缺失且 stdout 有 [跳过] ⇒ 设计内跳过
      5. 其余按产物在不在分成 empty／missing
    第 3 步为什么先于第 4 步：`skipped` 是**放行**态。若两个标记同时出现就判
    skipped，等于把「脚本报了失败」洗成通过——校验器的默认值不得偏向通过。
    实测 06c 单次运行只会走其中一个分支（跳过在写盘前、失败在写盘前后各一处），
    所以这条顺序对正常路径零影响，只堵住组合态的漏判。
    第 3 步对 size_check 也是必需的：06c 字节校验失败时产物**已写盘**但不达标，
    不看 [失败] 标记就会误判成「空壳」而丢掉真实原因。
    """
    if timed_out:
        return "timeout", 0
    if rc != 0:
        return "crash", 0
    nbytes = artifact.stat().st_size if artifact.exists() else 0
    if artifact.exists() and nbytes >= min_bytes:
        return "ok", nbytes
    if _FAIL_MARK in stdout:
        return "failed", nbytes
    if not artifact.exists() and _SKIP_MARK in stdout:
        return "skipped", nbytes
    return ("empty" if artifact.exists() else "missing"), nbytes


def _isolated_env(tmp_dir: Path) -> dict:
    """验证期环境变量。★三个隔离变量缺一不可（见模块 docstring 实测取证）。

    06b/06r 给了 --output-dir 仍会写「最新XXX」，只靠 OPTION_LATEST_REPORTS_DIR
    兜住；漏设任何一个都会写穿真实日报目录，而验证失败时坏报告已经覆盖了
    好报告——不可逆。
    """
    env = os.environ.copy()
    env["OPTION_PROJECT_ROOT"] = str(PROJECT_ROOT)
    env["OPTION_LATEST_REPORTS_DIR"] = str(tmp_dir / "latest")
    env["OPTION_REPORTS_DIR"] = str(tmp_dir)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def _run_one(name: str, code_dir: Path, data_date: str,
             tmp_dir: Path, env: dict) -> dict:
    """试跑一个报告脚本并判定。任何意外都收敛成 tri，不向上抛。"""
    script = code_dir / name
    rec: dict = {"name": name, "rc": None, "seconds": 0.0, "tri": "missing",
                 "nbytes": 0, "min_bytes": _MIN_MD_BYTES, "artifact": None,
                 "stdout": "", "stderr": "", "template": "", "error": ""}

    try:
        info, _keys = load_module_info_static(script)
        rec["template"] = _artifact_template(info.get("outputs"))
    except Exception as e:                       # noqa: BLE001
        # 声明缺失/歧义＝校验器无法确定该量什么，必须报失败而非跳过。
        rec["tri"] = "missing"
        rec["error"] = f"无法从 MODULE_INFO.outputs 确定产物名：{type(e).__name__}: {e}"
        return rec

    rec["min_bytes"] = _source_min_bytes(script)
    artifact = tmp_dir / rec["template"].format(date=data_date)
    rec["artifact"] = artifact

    cmd = [sys.executable, str(script), "--date", data_date,
           "--output-dir", str(tmp_dir)]
    started = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.run(
            cmd, cwd=str(PROJECT_ROOT), env=env, timeout=_TIMEOUT_SEC,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        rec["rc"] = proc.returncode
        rec["stdout"] = proc.stdout or ""
        rec["stderr"] = proc.stderr or ""
    except subprocess.TimeoutExpired as e:
        timed_out = True
        rec["stdout"] = (e.stdout or "") if isinstance(e.stdout, str) else ""
        rec["stderr"] = f"超过 {_TIMEOUT_SEC}s 未完成"
    except Exception as e:                       # noqa: BLE001
        rec["tri"] = "crash"
        rec["error"] = f"试跑未能启动：{type(e).__name__}: {e}"
        rec["seconds"] = round(time.monotonic() - started, 1)
        return rec

    rec["seconds"] = round(time.monotonic() - started, 1)
    rec["tri"], rec["nbytes"] = _classify(
        rec["rc"] if rec["rc"] is not None else -1, timed_out,
        rec["stdout"], artifact, rec["min_bytes"],
    )
    return rec


def _missing_anchors(report_text: str, baseline: dict) -> set:
    """06 主日报的基线锚点对比（原有核心能力，扩围后保留）。"""
    base = set(baseline.get("report_anchors", []))
    return {a for a in base if a not in report_text}


# ---------------------------------------------------------------------------
# 报告渲染
# ---------------------------------------------------------------------------

def _render(lines: list[str], recs: list[dict], data_date: str,
            anchors_missing: set, base_anchor_count: int) -> None:
    lines.append("## 逐脚本结果\n")
    lines.append("| 脚本 | 返回码 | 耗时 | 产物 | 字节 | 下限 | 判定 |")
    lines.append("|---|---|---|---|---|---|---|")
    for r in recs:
        rc = "—" if r["rc"] is None else str(r["rc"])
        art = r["artifact"].name if r["artifact"] else "（未确定）"
        lines.append(
            f"| `{r['name']}` | {rc} | {r['seconds']}s | `{art}` "
            f"| {r['nbytes']} | {r['min_bytes']} | {_TRI_CN.get(r['tri'], r['tri'])} |"
        )
    lines.append("")

    if anchors_missing is not None:
        lines.append("## 06 主日报锚点对比\n")
        lines.append(f"- 基线锚点：{base_anchor_count} 个")
        lines.append(f"- 新日报包含：{base_anchor_count - len(anchors_missing)} 个")
        lines.append(f"- 缺失：{len(anchors_missing)} 个\n")
        if anchors_missing:
            lines.append("**缺失锚点**：")
            for a in sorted(anchors_missing):
                lines.append(f"- ❌ `{a}`")
            lines.append("")

    bad = [r for r in recs if r["tri"] not in _TRI_PASS]
    if bad or anchors_missing:
        lines.append("## 失败明细\n")
        for r in bad:
            lines.append(f"### `{r['name']}` — {_TRI_CN.get(r['tri'], r['tri'])}\n")
            if r["error"]:
                lines.append(f"**校验器侧**：{r['error']}\n")
            if r["artifact"] is not None:
                mark = "在场" if r["artifact"].exists() else "不在场"
                lines.append(f"**产物**：{r['artifact']}（{mark}）\n")
            tail_out = (r["stdout"] or "").strip()[-2000:]
            tail_err = (r["stderr"] or "").strip()[-2000:]
            lines.append("**stdout（尾部）**：\n```")
            lines.append(tail_out or "（空）")
            lines.append("```\n")
            lines.append("**stderr（尾部）**：\n```")
            lines.append(tail_err or "（空）")
            lines.append("```\n")

    lines.append("## 结论\n")
    problems = []
    for r in recs:
        if r["tri"] not in _TRI_PASS:
            problems.append(f"`{r['name']}`：{_TRI_CN.get(r['tri'], r['tri'])}")
    if anchors_missing:
        problems.append(f"06 主日报缺 {len(anchors_missing)} 个基线锚点")
    if problems:
        lines.append(f"❌ **失败**（{len(problems)} 项）\n")
        for p in problems:
            lines.append(f"- {p}")
        lines.append("\n**不建议切换到该版本。**")
    else:
        skipped = [r["name"] for r in recs if r["tri"] == "skipped"]
        lines.append(
            f"✅ **通过** — {len(recs)} 个报告脚本产物齐备且非空"
            + (f"（其中设计内跳过：{'、'.join(skipped)}）" if skipped else "")
        )
        if anchors_missing is not None:
            lines.append(f"\n基线锚点 {base_anchor_count} 条全部在场。")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    baseline = _load_baseline()
    if not baseline:
        print("[错误] 找不到基线快照")
        return 2

    target = _find_target_version()
    if not target:
        # 修复后这才是正确路径：releases/ 下没有比 current 更高的版本，
        # 说明当前在役版本已是最新、无需验证。此前本函数会退回去选 max(≠current)
        # 即更旧的版本，跑出「验证通过」的假绿灯。
        print(f"[跳过] 没有比 current（{_read_current() or '未设置'}）更高的版本，"
              f"当前已是最新，无需验证")
        return 2

    code_dir = RELEASES_DIR / target / "code"
    if not code_dir.exists():
        print(f"[错误] {code_dir} 不存在")
        return 2

    data_date = _latest_data_date()
    if not data_date:
        print("[错误] features_history.parquet 里没有日期数据")
        return 2

    targets = _report_scripts(baseline, code_dir)
    if not targets:
        # 基线里一个 06 脚本都没有＝基线本身已坏，必须报失败而不是「无脚本可验，通过」。
        print(f"[错误] 基线（{baseline.get('version')}）里没有以 {_REPORT_PREFIX} "
              f"开头的报告脚本，无法验证")
        return 2

    print(f"[验证] 目标版本: {target}")
    print(f"[验证] 数据日期: {data_date}")
    print(f"[验证] 报告脚本: {len(targets)} 个（动态发现：基线收录 ∧ 名字以 "
          f"{_REPORT_PREFIX} 开头）")
    for n in targets:
        print(f"         - {n}")

    if VERIFY_TMP.exists():
        shutil.rmtree(VERIFY_TMP)
    VERIFY_TMP.mkdir(parents=True)
    (VERIFY_TMP / "latest").mkdir(parents=True, exist_ok=True)

    env = _isolated_env(VERIFY_TMP)

    recs = []
    for n in targets:
        print(f"[验证] 跑 {n} ...", end=" ", flush=True)
        r = _run_one(n, code_dir, data_date, VERIFY_TMP, env)
        recs.append(r)
        print(f"{_TRI_CN.get(r['tri'], r['tri'])}"
              f"（{r['seconds']}s、{r['nbytes']} 字节／下限 {r['min_bytes']}）")

    # 06 主日报额外做锚点对比；它不在覆盖清单里（例如被误删）时如实记为无法对比。
    anchors_missing = None
    base_anchor_count = len(baseline.get("report_anchors", []))
    main_rec = next((r for r in recs if r["name"] == "06_report.py"), None)
    if main_rec is not None and main_rec["artifact"] is not None \
            and main_rec["artifact"].exists():
        anchors_missing = _missing_anchors(
            main_rec["artifact"].read_text(encoding="utf-8"), baseline)
    elif main_rec is not None:
        # 主日报产物都没出来，锚点无从对比——这本身已判失败，不必伪造对比结果。
        anchors_missing = set(baseline.get("report_anchors", []))

    lines = [
        "# 动态验证报告\n",
        f"> 生成：{datetime.now():%Y-%m-%d %H:%M:%S}",
        f"> 目标版本：{target}",
        f"> 数据日期：{data_date}",
        f"> 覆盖脚本：{len(recs)} 个（动态发现，判据＝基线收录 ∧ 名字以 "
        f"{_REPORT_PREFIX} 开头）",
        f"> 隔离目录：{VERIFY_TMP}",
        "",
    ]
    _render(lines, recs, data_date, anchors_missing, base_anchor_count)

    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_FILE.write_text("\n".join(lines), encoding="utf-8")
    print(f"[OK] 验证报告 -> {REPORT_FILE}")

    failed = [r for r in recs if r["tri"] not in _TRI_PASS]
    if failed or anchors_missing:
        print(f"\n[失败] {len(failed)} 个脚本未通过"
              + (f"、锚点缺 {len(anchors_missing)} 个" if anchors_missing else ""))
        for r in failed:
            print(f"  - {r['name']}: {_TRI_CN.get(r['tri'], r['tri'])}")
            if r["error"]:
                print(f"    {r['error']}")
        return 2
    print(f"\n[通过] {len(recs)} 个报告脚本产物齐备且非空")
    return 0


if __name__ == "__main__":
    sys.exit(main())
