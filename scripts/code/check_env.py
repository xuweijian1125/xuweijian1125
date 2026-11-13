"""check_env.py - 环境自检"""

import sys
import platform

print("=" * 60)
print("Python 环境自检")
print("=" * 60)

print(f"\nPython 版本: {sys.version}")
print(f"解释器路径: {sys.executable}")
print(f"操作系统: {platform.system()} {platform.release()}")
print(f"架构: {platform.machine()}")

print("\n" + "=" * 60)
print("依赖包检查")
print("=" * 60)

packages = {
    "pandas": "pandas",
    "numpy": "numpy",
    "scipy": "scipy",
    "pyarrow": "pyarrow",
    "openpyxl": "openpyxl",
    "xlrd": "xlrd",
}

all_ok = True
for name, mod_name in packages.items():
    try:
        mod = __import__(mod_name)
        version = getattr(mod, "__version__", "unknown")
        print(f"  [OK]   {name:12s} {version}")
    except ImportError as e:
        print(f"  [缺失] {name:12s} {e}")
        all_ok = False

print("\n" + "=" * 60)
print("关键功能测试")
print("=" * 60)

# 测 parquet 读写
try:
    import pandas as pd
    import numpy as np
    from pathlib import Path
    tmp = Path("_env_test.parquet")
    df = pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})
    df.to_parquet(tmp, index=False)
    df2 = pd.read_parquet(tmp)
    tmp.unlink()
    assert len(df2) == 3
    print("  [OK]   parquet 读写正常")
except Exception as e:
    print(f"  [失败] parquet 读写: {e}")
    all_ok = False

# 测 scipy.stats（02 用到）
try:
    from scipy.stats import norm
    v = norm.pdf(0)
    assert abs(v - 0.3989) < 0.001
    print("  [OK]   scipy.stats 正常")
except Exception as e:
    print(f"  [失败] scipy.stats: {e}")
    all_ok = False

# 测 pandas groupby + mean（02 surface 用到）
try:
    import pandas as pd
    df = pd.DataFrame({"g": ["a", "a", "b"], "v": [1.0, 2.0, 3.0]})
    r = df.groupby("g")["v"].mean()
    assert abs(r["a"] - 1.5) < 0.001
    print("  [OK]   pandas groupby+mean 正常")
except Exception as e:
    print(f"  [失败] pandas groupby: {e}")
    all_ok = False

# 测 str 转数值（02 surface 修复用到）
try:
    import pandas as pd
    s = pd.Series(["1.5", "2.5", "3.5"])
    v = pd.to_numeric(s, errors="coerce")
    assert v.iloc[0] == 1.5
    print("  [OK]   to_numeric 正常")
except Exception as e:
    print(f"  [失败] to_numeric: {e}")
    all_ok = False

print("\n" + "=" * 60)
if all_ok:
    print("全部通过，环境可用")
else:
    print("有缺失或失败，看上面输出")
    print(f"\n如果缺包，运行：")
    print(f'  "{sys.executable}" -m pip install <包名>')
print("=" * 60)