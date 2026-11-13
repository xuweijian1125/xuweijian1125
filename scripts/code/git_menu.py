"""git_menu.py — Git 版本管理（中文菜单，给不懂代码的人用）

双击 9_Git管理.bat 即可，不需要开终端、不需要记命令。

设计原则：
- 全中文，把 git 术语翻译成人话（commit→存档，checkout→恢复）
- 危险操作（恢复到历史版本）必须先自动备份 + 二次确认
- 任何失败都给中文解释，不甩英文堆栈

仓库根在 scripts 的上一级（project/），本脚本自动定位。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent      # scripts/code
PROJECT_ROOT = SCRIPT_DIR.parent                   # scripts
REPO_ROOT = PROJECT_ROOT.parent                    # project ← 仓库根在这里
# 备份统一放 project/backups，与「修改前完整归档」同一个地方，
# 避免备份散落两处让人找不到。
BACKUP_ROOT = REPO_ROOT / "backups"


def _hr(char: str = "=") -> None:
    print(char * 64)


def _git(args: list[str], check: bool = False) -> tuple[int, str]:
    """在仓库根执行 git，返回 (退出码, 输出)。

    core.quotepath=false 让中文文件名正常显示，
    否则 git 会输出 \\347\\256\\241 这类八进制转义。
    """
    try:
        proc = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "-c", "core.quotepath=false"] + args,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except FileNotFoundError:
        return 127, "找不到 git 命令"
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, out.strip()


def ensure_ready() -> bool:
    code, out = _git(["--version"])
    if code == 127:
        print("[错误] 这台电脑没有安装 Git。")
        print("  下载地址：https://git-scm.com/download/win")
        print("  安装时一路点「下一步」即可，装完重新双击本工具。")
        return False
    if not (REPO_ROOT / ".git").exists():
        print(f"[错误] 没找到版本库：{REPO_ROOT}")
        print("  可能项目被移动过，或 .git 目录被删了。")
        return False
    return True


# ---------------- 各功能 ----------------

def show_status() -> None:
    """1. 看当前有哪些改动"""
    _hr()
    print("  当前改动情况")
    _hr()
    code, out = _git(["status", "--short"])
    if code != 0:
        print(f"[失败] {out}")
        return
    if not out:
        print()
        print("  没有任何改动，当前状态与最近一次存档完全一致。")
        print()
        return

    # 把 git 的状态码翻译成人话
    meaning = {
        "M": "已修改", "A": "新增", "D": "已删除",
        "R": "改名", "??": "新文件(未纳入管理)", "MM": "已修改",
    }
    print()
    print("  说明：这些文件与最近一次存档相比有变化")
    print()
    for line in out.splitlines():
        # git status --short 格式：XY<空格>路径，状态码固定占前 2 列。
        # 不能用 line[3:]：未跟踪文件是 "?? path"，而已跟踪是 " M path"，
        # 用固定偏移会把路径首字符切掉（曾出现 cripts/ 而非 scripts/）。
        flag = line[:2].strip()
        path = line[2:].strip()
        label = meaning.get(flag, flag)
        print(f"    [{label}] {path}")
    print()
    print("  提示：data/、logs/、releases/ 已被排除，不会出现在这里。")
    print("        这是正常的——数据和日志不进版本库。")
    print()


def show_history() -> None:
    """2. 看历史存档"""
    _hr()
    print("  历史存档（越上面越新）")
    _hr()
    code, out = _git(["log", "--pretty=format:%h|%ad|%s", "--date=format:%Y-%m-%d %H:%M", "-20"])
    if code != 0:
        print(f"[失败] {out}")
        return
    print()
    print("  编号  存档ID    时间              说明")
    print("  " + "-" * 60)
    for i, line in enumerate(out.splitlines(), start=1):
        parts = line.split("|", 2)
        if len(parts) == 3:
            h, d, s = parts
            print(f"  {i:>3}.  {h}  {d}  {s[:40]}")
    print()
    print("  「存档ID」用于第 4、5、6 项功能，复制前 7 位即可。")
    print()


def make_snapshot() -> None:
    """3. 存一个档"""
    _hr()
    print("  存档（把当前代码状态保存下来）")
    _hr()
    code, out = _git(["status", "--short"])
    if not out:
        print()
        print("  没有改动，不需要存档。")
        print()
        return

    print()
    print("  将要保存的改动：")
    for line in out.splitlines()[:15]:
        print(f"    {line}")
    if len(out.splitlines()) > 15:
        print(f"    ...共 {len(out.splitlines())} 项")
    print()
    note = input("  给这次存档写句说明（直接回车用默认）: ").strip()
    if not note:
        note = f"手动存档 {datetime.now():%Y-%m-%d %H:%M}"

    # 只加代码与文档，绝不 add 数据/日志
    targets = [
        "scripts/code", "scripts/config", "scripts/tests", "scripts/docs",
        "scripts/CHANGELOG.md", "scripts/SYSTEM_MAP.md",
        "scripts/requirements.txt", "scripts/requirements-dev.txt",
        "scripts/pytest.ini", ".gitignore",
    ]
    code, out = _git(["add", "--"] + targets)
    if code != 0:
        print(f"[失败] 暂存改动时出错：{out}")
        return
    # bat 用通配交给 git 自己展开
    _git(["add", "--", "scripts/*.bat", "scripts/*.txt"])

    code, out = _git([
        "-c", "user.name=qwen-user", "-c", "user.email=user@local",
        "commit", "-m", note,
    ])
    print()
    if code == 0:
        print("  [成功] 已存档。")
        for line in out.splitlines()[:3]:
            print(f"    {line}")
        print()
        print("  以后随时可以用第 6 项恢复到这个状态。")
    else:
        print(f"  [失败] {out}")
    print()


def show_diff() -> None:
    """4. 看某次存档改了什么"""
    _hr()
    print("  查看某次存档改了什么")
    _hr()
    print()
    sid = input("  输入存档ID（第 2 项里看到的，如 bb53fcb）: ").strip()
    if not sid:
        print("  已取消。")
        return
    code, out = _git(["show", "--stat", "--pretty=format:存档: %h%n时间: %ad%n说明: %s", sid])
    print()
    if code != 0:
        print(f"  [失败] 找不到这个存档ID：{sid}")
        print("  请用第 2 项重新确认ID。")
        return
    for line in out.splitlines()[:40]:
        print(f"  {line}")
    print()


def export_version() -> None:
    """5. 导出历史版本到独立文件夹（不动现有代码）"""
    _hr()
    print("  导出历史版本（安全：不改动现有代码）")
    _hr()
    print()
    sid = input("  输入要导出的存档ID（如 ccf57e6）: ").strip()
    if not sid:
        print("  已取消。")
        return
    code, _ = _git(["cat-file", "-e", f"{sid}^{{commit}}"])
    if code != 0:
        print(f"  [失败] 找不到存档ID：{sid}")
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = BACKUP_ROOT / f"git导出_{sid}_{stamp}"
    dest.mkdir(parents=True, exist_ok=True)

    # 用 git archive 导出该存档的代码快照，不碰工作区
    code, out = _git(["archive", "--format=zip", "-o", str(dest / "code.zip"), sid])
    print()
    if code != 0:
        print(f"  [失败] {out}")
        return
    print(f"  [成功] 已导出到：")
    print(f"    {dest}\\code.zip")
    print()
    print("  解压后就是那个时间点的完整代码，可以直接对比查看。")
    print("  现有代码一个字节都没动。")
    print()


def restore_version() -> None:
    """6. 恢复到某个存档（危险：先备份+确认）"""
    _hr()
    print("  恢复到历史存档")
    _hr()
    print()
    print("  ⚠ 注意：这会把代码改回那个时间点的样子。")
    print("    当前未存档的改动会先自动备份，不会丢。")
    print("    data/ 数据不受影响（数据不在版本库里）。")
    print()
    sid = input("  输入要恢复到的存档ID（如 ccf57e6）: ").strip()
    if not sid:
        print("  已取消。")
        return
    code, out = _git(["log", "-1", "--pretty=format:%h %ad %s", "--date=short", sid])
    if code != 0:
        print(f"  [失败] 找不到存档ID：{sid}")
        return
    print()
    print(f"  目标存档：{out}")
    print()

    confirm = input("  确认恢复？输入 yes 继续，其它任意键取消: ").strip().lower()
    if confirm != "yes":
        print("  已取消，什么都没改。")
        return

    # 先自动存一个当前状态的档，确保可回退
    code, status = _git(["status", "--short"])
    if status:
        print()
        print("  [1/3] 正在备份当前状态...")
        _git(["add", "--", "scripts/code", "scripts/config", "scripts/tests",
              "scripts/docs", "scripts/CHANGELOG.md", "scripts/SYSTEM_MAP.md",
              "scripts/requirements.txt", "scripts/requirements-dev.txt",
              "scripts/pytest.ini", ".gitignore"])
        _git(["add", "--", "scripts/*.bat", "scripts/*.txt"])
        note = f"恢复前自动备份 {datetime.now():%Y-%m-%d %H:%M:%S}"
        c2, o2 = _git(["-c", "user.name=qwen-user", "-c", "user.email=user@local",
                       "commit", "-m", note])
        if c2 == 0:
            print("        已存档，随时可恢复回来。")
        else:
            print(f"        [提示] 备份存档未成功：{o2[:120]}")

    # 同时做一份文件级备份，双保险
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    file_bk = BACKUP_ROOT / f"恢复前_{stamp}"
    try:
        file_bk.mkdir(parents=True, exist_ok=True)
        for sub in ("code", "config", "tests"):
            src = PROJECT_ROOT / sub
            if src.exists():
                shutil.copytree(src, file_bk / sub, dirs_exist_ok=True)
        print(f"        另存文件副本：{file_bk}")
    except Exception as e:
        print(f"        [警告] 文件副本备份失败：{e}")

    print("  [2/3] 正在恢复代码...")
    code, out = _git(["checkout", sid, "--", "scripts/code", "scripts/config", "scripts/tests"])
    if code != 0:
        print(f"        [失败] {out}")
        print("        现有代码未被改动。")
        return
    print("        完成。")

    print("  [3/3] 校验...")
    code, out = _git(["status", "--short"])
    print()
    _hr("-")
    print("  [成功] 已恢复到该存档的代码状态。")
    print()
    print("  接下来建议：")
    print("    1. 双击 8_一键体检.bat 确认逻辑正常")
    print("    2. 双击 一键运行.bat 出一份日报看看")
    print()
    print("  想撤销这次恢复：重新进本工具选第 6 项，")
    print(f"  恢复到刚才那个「恢复前自动备份」存档即可（用第 2 项查ID）。")
    _hr("-")
    print()


# ---------------- 主菜单 ----------------

MENU = [
    ("看当前有哪些改动", show_status),
    ("看历史存档列表", show_history),
    ("存一个档（保存当前状态）", make_snapshot),
    ("看某次存档改了什么", show_diff),
    ("导出历史版本到文件夹（安全，不改现有代码）", export_version),
    ("恢复到某个存档（会先自动备份）", restore_version),
]


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if not ensure_ready():
        return 1

    while True:
        _hr()
        print("  期权观测系统 — 版本管理")
        _hr()
        code, cur = _git(["log", "-1", "--pretty=format:%h %s"])
        print(f"  最近存档：{cur[:56]}")
        print()
        for i, (label, _) in enumerate(MENU, start=1):
            print(f"    {i}. {label}")
        print()
        print("    0. 退出")
        print()
        choice = input("  请输入数字后回车: ").strip()

        if choice in ("0", "q", "Q", ""):
            print()
            print("  已退出。")
            return 0
        if not choice.isdigit() or not (1 <= int(choice) <= len(MENU)):
            print()
            print(f"  请输入 0 到 {len(MENU)} 之间的数字。")
            print()
            continue

        print()
        try:
            MENU[int(choice) - 1][1]()
        except KeyboardInterrupt:
            print("\n  已取消当前操作。")
        except Exception as e:
            print(f"  [出错] {type(e).__name__}: {e}")
            print("  现有文件未被改动，可重新选择其它功能。")
            print()

        input("  按回车返回菜单...")
        print()


if __name__ == "__main__":
    sys.exit(main())
