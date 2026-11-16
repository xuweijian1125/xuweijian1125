"""update_map.py - 读取各脚本 MODULE_INFO，刷新 SYSTEM_MAP.md 自动区

用法：
  python update_map.py           # 更新
  python update_map.py --check   # 只检查不写
"""

from __future__ import annotations

import argparse
import re
import sys
import types
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
MAP_FILE = PROJECT_ROOT / "SYSTEM_MAP.md"
AUTO_START = "<!-- AUTO_START：以下由 update_map.py 自动生成，勿手动修改 -->"
AUTO_END = "<!-- AUTO_END -->"
MANUAL_START = "<!-- MANUAL_START：以下由人工维护，update_map.py 不覆盖 -->"
MANUAL_END = "<!-- MANUAL_END -->"


def load_module_info(script_path: Path) -> Optional[Dict]:
    """执行脚本但只取 MODULE_INFO。

    关键：必须用 types.ModuleType + 临时注册 sys.modules。
    否则带 @dataclass + from __future__ import annotations 的脚本
    （00_validate.py / 02_compute_indicators.py）会因 dataclass
    内部访问 sys.modules[cls.__module__].__dict__ 拿到 None 而崩溃。
    """
    mod_name = f"_update_map_probe_{script_path.stem}"
    try:
        source = script_path.read_text(encoding="utf-8")
        mod = types.ModuleType(mod_name)
        mod.__file__ = str(script_path)
        sys.modules[mod_name] = mod
        try:
            code = compile(source, str(script_path), "exec")
            exec(code, mod.__dict__)
            return mod.__dict__.get("MODULE_INFO")
        finally:
            sys.modules.pop(mod_name, None)
    except Exception as e:
        sys.modules.pop(mod_name, None)
        print(f"[警告] 读 {script_path.name} 的 MODULE_INFO 失败: {e}")
        return None


def load_all_module_info() -> List[Dict]:
    """扫业务脚本的 MODULE_INFO。

    v1.1 修复：原 glob "[0-9][0-9]_*.py" 要求两位数字后紧跟下划线，
    漏掉 05b_structure_validation.py 这类带字母后缀的脚本
    （run_all 用的是 "[0-9][0-9]*_*.py"，能匹配；两处 pattern 不一致）。
    现与 run_all / auto_version 的口径对齐：^\\d\\d[a-z]?_
    """
    results = []
    for p in sorted(SCRIPT_DIR.glob("[0-9][0-9]*_*.py")):
        if not re.match(r"^\d\d[a-z]?_", p.name):
            continue
        info = load_module_info(p)
        if info:
            info["_file"] = p.name
            results.append(info)
    return results


def collect_env_info() -> Dict:
    import platform
    info = {
        "python": sys.version.split()[0],
        "os": platform.system() + " " + platform.release(),
        "machine": platform.machine(),
    }
    try:
        import psutil
        mem = psutil.virtual_memory()
        info["mem_total_gb"] = round(mem.total / (1024 ** 3), 1)
        info["mem_available_gb"] = round(mem.available / (1024 ** 3), 1)
        info["cpu_cores"] = psutil.cpu_count(logical=False)
        info["cpu_threads"] = psutil.cpu_count(logical=True)
    except ImportError:
        info["mem_total_gb"] = "需 pip install psutil"
    return info


def render_auto_section(modules: List[Dict]) -> str:
    lines = []
    lines.append(f"\n_自动生成时间：{datetime.now():%Y-%m-%d %H:%M:%S}_\n")

    lines.append("### 模块清单\n")
    lines.append("| 脚本 | 版本 | 输入 | 输出 |")
    lines.append("|---|---|---|---|")
    for m in modules:
        name = m.get("name", m["_file"])
        ver = m.get("version", "—")
        inputs = ", ".join(m.get("inputs", [])) or "—"
        outputs = ", ".join(m.get("outputs", [])) or "—"
        lines.append(f"| {name} | {ver} | {inputs} | {outputs} |")
    lines.append("")

    lines.append("### 锚点清单（替换时逐条对照）\n")
    for m in modules:
        aa = m.get("anchors_a", [])
        ab = m.get("anchors_b", [])
        ag = m.get("anchors_global", [])
        if not (aa or ab or ag):
            continue
        name = m.get("name", m["_file"])
        lines.append(f"**{name}**")
        if aa:
            lines.append(f"- A区：{', '.join(aa)}")
        if ab:
            lines.append(f"- B区：{', '.join(ab)}")
        if ag:
            lines.append(f"- 全局：{', '.join(ag)}")
        lines.append("")

    lines.append("### 保留功能清单\n")
    for m in modules:
        preserved = m.get("preserved_features", [])
        if not preserved:
            continue
        name = m.get("name", m["_file"])
        lines.append(f"**{name}**")
        for p in preserved:
            lines.append(f"- [ ] {p}")
        lines.append("")

    lines.append("### 关键函数清单\n")
    for m in modules:
        funcs = m.get("key_functions", [])
        if not funcs:
            continue
        name = m.get("name", m["_file"])
        lines.append(f"- **{name}**：{', '.join(funcs)}")
    lines.append("")

    lines.append("### 坑清单（镜像，真坑在人工区）\n")
    has_any = False
    for m in modules:
        pitfalls = m.get("known_pitfalls", [])
        if not pitfalls:
            continue
        has_any = True
        name = m.get("name", m["_file"])
        lines.append(f"**{name}**")
        for p in pitfalls:
            lines.append(f"- {p}")
        lines.append("")
    if not has_any:
        lines.append("_暂无_\n")

    env = collect_env_info()
    lines.append("### 运行环境（自动采集）\n")
    for k, v in env.items():
        lines.append(f"- {k}: {v}")
    lines.append("")

    return "\n".join(lines)


def extract_manual(content: str) -> str:
    """只取【第一对】MANUAL_START..MANUAL_END。

    防御：结果内不允许再出现 MANUAL_START，剥掉历史嵌套残留。
    """
    if MANUAL_START not in content or MANUAL_END not in content:
        return ""
    s = content.index(MANUAL_START) + len(MANUAL_START)
    e = content.index(MANUAL_END)
    raw = content[s:e].strip()
    while MANUAL_START in raw:
        raw = raw[raw.index(MANUAL_START) + len(MANUAL_START):].strip()
    return raw


def build_map(manual: str, auto: str) -> str:
    return f"""# 系统功能目录

> 人工区：硬件、坑、设计说明（AI 写，你确认）
> 自动区：模块清单、锚点、关键函数（update_map.py 自动生成）

{MANUAL_START}

{manual}

{MANUAL_END}

---

{AUTO_START}

{auto}

{AUTO_END}
"""


def sync(check_only: bool = False) -> int:
    modules = load_all_module_info()
    if not modules:
        print("[错误] 没找到任何 MODULE_INFO")
        return 1

    print(f"[扫描] {len(modules)} 个模块")

    if MAP_FILE.exists():
        manual = extract_manual(MAP_FILE.read_text(encoding="utf-8"))
    else:
        manual = "### 硬件配置与设计约束\n\n_待填_\n\n### 已知坑\n\n_待填_\n\n### 设计说明\n\n_待填_"

    auto = render_auto_section(modules)
    new = build_map(manual, auto)

    if check_only:
        if MAP_FILE.exists() and MAP_FILE.read_text(encoding="utf-8") == new:
            print("[OK] 无变化")
        else:
            print("[变化] 需更新")
        return 0

    MAP_FILE.write_text(new, encoding="utf-8")
    print(f"[OK] SYSTEM_MAP.md 已更新")
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    sys.exit(sync(args.check))


if __name__ == "__main__":
    main()