"""peek.py - 查看 parquet 内容

用法：
  python peek.py                           # 菜单选择
  python peek.py data/xxx.parquet          # 直接看
  python peek.py data/xxx.parquet --csv    # 转成 csv
"""

import argparse
import sys
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent.parent
DATA_DIR = BASE / "data"

def list_parquet():
    if not DATA_DIR.exists():
        return []
    return sorted(DATA_DIR.rglob("*.parquet"))


def show(df: pd.DataFrame, name, rows: int = 10):
    print("=" * 90)
    print(f"文件: {name}")
    print(f"形状: {df.shape[0]} 行 x {df.shape[1]} 列")
    print("=" * 90)

    print("\n列名:")
    for i, c in enumerate(df.columns):
        print(f"  [{i:2d}] {c}  ({df[c].dtype})")

    print(f"\n前 {rows} 行:")
    pd.set_option("display.max_columns", None)
    pd.set_option("display.width", 300)
    pd.set_option("display.max_colwidth", 40)
    print(df.head(rows).to_string())
    print()


def interactive():
    files = list_parquet()
    if not files:
        print(f"[错误] {DATA_DIR} 下没有 parquet 文件")
        print("先跑一键运行.bat，或检查目录")
        return

    print(f"找到 {len(files)} 个 parquet 文件:\n")
    for i, f in enumerate(files, 1):
        size_kb = f.stat().st_size / 1024
        print(f"  [{i:2d}] {f.relative_to(BASE)}  ({size_kb:.1f} KB)")
    print()

    try:
        choice = input("输入序号查看（直接回车退出）: ").strip()
    except EOFError:
        return
    if not choice:
        return
    try:
        idx = int(choice) - 1
        f = files[idx]
    except (ValueError, IndexError):
        print("[错误] 序号无效")
        return

    df = pd.read_parquet(f)
    show(df, f.relative_to(BASE))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file", nargs="?", help="parquet 路径")
    parser.add_argument("--csv", action="store_true", help="转成 csv")
    parser.add_argument("--rows", type=int, default=10)
    args = parser.parse_args()

    if args.file:
        f = Path(args.file)
        if not f.is_absolute():
            f = BASE / f
        if not f.exists():
            print(f"[错误] 文件不存在: {f}")
            return 1
        df = pd.read_parquet(f)
        if args.csv:
            out = f.with_suffix(".csv")
            df.to_csv(out, index=False, encoding="utf-8-sig")
            print(f"[OK] -> {out}")
            print("现在可以用 Excel 打开这个 csv")
        else:
            show(df, f, args.rows)
        return 0

    interactive()
    return 0


if __name__ == "__main__":
    sys.exit(main())