"""update_map.py - 读取各脚本 MODULE_INFO，刷新 SYSTEM_MAP.md 自动区

用法：
  python update_map.py           # 更新
  python update_map.py --check   # 只检查不写
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

SCRIPT_DIR = Path(__file__).resolve().parent

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
from auto_version import load_module_info_static  # noqa: E402
from common.paths import get_project_root  # noqa: E402

# ★项目根不再用 SCRIPT_DIR.parent（2026-12-25 批次2-2）：
# 从 releases/<版本>/code/ 副本运行时会算出 releases/<版本>/，于是在版本副本里
# 新建第二份 SYSTEM_MAP.md，与真实根那份分叉；而分叉那份永远不会被体检发现
# （双目录一致性检查只比 .py，不比 md）。
# 委托 common.paths.get_project_root()：env OPTION_PROJECT_ROOT 优先＋向上探测
# （判据 code/ + releases/current.txt 双条件），「从 code/ 运行」「从副本运行」
# 「env 被误设成副本根」三种场景都回到真实根。
PROJECT_ROOT = get_project_root()
MAP_FILE = PROJECT_ROOT / "SYSTEM_MAP.md"
AUTO_START = "<!-- AUTO_START：以下由 update_map.py 自动生成，勿手动修改 -->"
AUTO_END = "<!-- AUTO_END -->"
MANUAL_START = "<!-- MANUAL_START：以下由人工维护，update_map.py 不覆盖 -->"
MANUAL_END = "<!-- MANUAL_END -->"


def load_module_info(script_path: Path) -> Optional[Dict]:
    """读目标脚本的 MODULE_INFO。

    ★不再用 exec（2026-12-25 批次2-2）。这是全仓第 4 处「exec 只为取一个字典」
    的副本，前三处在 preflight / postflight / export_structure，已由批次1-P0
    与本批委托掉。原实现用 types.ModuleType + 临时注册 sys.modules 执行整个脚本，
    会触发被探测脚本的导入期副作用（实测 06_report.py 顶层
    get_latest_reports_dir() → paths._ensure_dir → mkdir 真实日报目录），
    且 except 分支把任何异常吞成 None ＝静默降级成「该脚本无 MODULE_INFO」。
    现委托 auto_version.load_module_info_static（纯 AST、utf-8-sig、绝不 exec），
    与发布链三方共用同一真相源。

    ★委托无损已实测：对全部 13 个业务脚本逐字段比对 exec 与静态提取的结果，
    name / version / inputs / outputs / anchors_a / anchors_b / anchors_global /
    preserved_features / key_functions / known_pitfalls 十个字段全等（0 处差异）。
    原 docstring 顾虑的「@dataclass + from __future__ import annotations 会崩」
    在静态提取下不存在——它根本不执行模块，dataclass 装饰器也就不会被触发。

    返回 None（而非 {}）以保持调用方 `if info:` 的既有跳过语义。
    """
    info, _keys = load_module_info_static(script_path)
    if not info:
        print(f"[警告] 读 {script_path.name} 的 MODULE_INFO 失败或该脚本未声明")
        return None
    return info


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
        # ★条件产物并入「输出」列而不新增小节：它依赖本机 Word/Pillow 在场，
        #   缺库时脚本只提醒不阻断，故不进 MODULE_INFO.outputs（postflight 会按
        #   outputs 里含 {date} 的归档产物做存在性硬判，条件产物进去会在没装
        #   Word 的机器上必然误报失败）。这里只做如实登记，避免「产物无声明」。
        #   刻意不新开 ### 小节：SYSTEM_MAP 的 ### 计数是人工区完好性的校验锚。
        opt = m.get("optional_outputs", [])
        if opt:
            outputs += "；条件产物（依赖本机 Word/Pillow，缺库只提醒不阻断）：" \
                       + ", ".join(opt)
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