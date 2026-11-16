r"""make_copyright_doc.py — 生成软著登记用的文档脱敏副本

用途：软件著作权登记需提交文档鉴别材料。原操作教程含本机绝对路径，
直接提交会暴露目录结构。本脚本生成一份脱敏副本用于登记，
**原教程保持不变**，日常仍照用原件。

替换规则：
  项目 scripts 绝对路径 → <项目目录>\scripts
  两融数据绝对路径     → <两融数据目录>
  用户目录绝对路径     → <用户目录>

用法：
  python code\make_copyright_doc.py
  python code\make_copyright_doc.py --src <源文档> --out <输出路径>
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent          # scripts


def sanitize(text: str, scripts_dir: Path) -> str:
    """把本机绝对路径替换为占位符。

    不依赖固定层级推算（项目可能被放在任意深度），而是用正则匹配
    「盘符 + 任意中间目录 + 已知目标目录名」的形式，整段替换。
    同时处理反斜杠与正斜杠两种写法。
    """
    import re

    # 1. 项目 scripts 目录：匹配到 ...\scripts 结尾（含其后的分隔符）
    #    先处理最长的项目路径，避免被后面的通用规则截断
    proj_pat = re.compile(
        r"[A-Za-z]:[\\/][^\s\"'`|]*?[\\/]scripts(?=[\\/\s\"'`|]|$)"
    )
    text = proj_pat.sub("<项目目录>\\\\scripts", text)

    # 2. 两融数据目录：任意层级下的「融资融券数据」
    margin_pat = re.compile(
        r"[A-Za-z]:[\\/][^\s\"'`|]*?[\\/]融资融券数据"
    )
    text = margin_pat.sub("<两融数据目录>", text)
    # 裸目录名形式（无前缀盘符时不动，避免误伤相对路径说明）

    # 3. 其它盘符绝对路径（临时目录、用户目录等）
    text = re.sub(r"[A-Za-z]:\\Users\\[^\\\s\"'`|]+", "<用户目录>", text)
    text = re.sub(r"[A-Za-z]:[\\/]temp[^\s\"'`|]*", "<临时目录>", text)

    return text


HEADER = """> ⚠️ **本文件为软件著作权登记用的脱敏副本**
>
> 为保护本机目录结构，文中绝对路径已替换为占位符：
> - `<项目目录>\\scripts` —— 软件安装目录下的 scripts 子目录
> - `<两融数据目录>` —— 外部数据存放目录，可由配置文件或环境变量指定
> - `<用户目录>` —— 当前操作系统用户目录
>
> 实际使用时请替换为本机真实路径。**功能描述与操作步骤与原件完全一致。**
>
> 原件：完整操作教程.md（日常使用请看原件）

---

"""


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description="生成软著登记用文档脱敏副本")
    ap.add_argument("--src", default=None, help="源文档路径")
    ap.add_argument("--out", default=None, help="输出路径")
    args = ap.parse_args()

    # 默认源：项目根上三级的工作区里的操作教程
    if args.src:
        src = Path(args.src)
    else:
        candidates = [
            PROJECT_ROOT.parent.parent.parent / "完整操作教程.md",
            PROJECT_ROOT.parent.parent / "完整操作教程.md",
            PROJECT_ROOT.parent / "完整操作教程.md",
        ]
        src = next((c for c in candidates if c.exists()), candidates[0])

    if not src.exists():
        print(f"[错误] 找不到源文档: {src}")
        print("  请用 --src 指定路径")
        return 1

    out = Path(args.out) if args.out else (
        PROJECT_ROOT / "docs" / "软著登记_操作手册_脱敏版.md"
    )
    out.parent.mkdir(parents=True, exist_ok=True)

    text = src.read_text(encoding="utf-8")
    before_hits = text.count(str(PROJECT_ROOT)) + text.count(
        str(PROJECT_ROOT.parent.parent / "融资融券数据"))
    cleaned = sanitize(text, PROJECT_ROOT)
    out.write_text(HEADER + cleaned, encoding="utf-8")

    # 校验：不应再有盘符绝对路径（排除 http:// https:// 等网址）
    import re
    pat = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s\"'`|]{3,}")
    leftover = [x for x in pat.findall(cleaned)
                if not x.lower().startswith(("p://", "s://"))]

    print(f"[源文档] {src}")
    print(f"[输出]   {out}")
    print(f"[行数]   {len(cleaned.splitlines())} 行（原件 {len(text.splitlines())} 行）")
    print(f"[替换]   原有本机路径命中 {before_hits} 处")
    if leftover:
        print(f"[警告] 仍检出 {len(leftover)} 处疑似绝对路径，请人工复核：")
        for x in leftover[:10]:
            print(f"         {x}")
        return 2
    print("[OK] 已无本机绝对路径残留")
    return 0


if __name__ == "__main__":
    sys.exit(main())
