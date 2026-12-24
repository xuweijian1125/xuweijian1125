"""common/raw_integrity.py (v0.2.0) — 原始期权数据完整性门禁（只读）。

背景（2026-11-23 实测）：通达信盘后导出时，本地定价字段可能尚未计算完成：
- 「隐含波动率%」整列为 `--` 占位符（17:18 导出 725/725 全占位）；
- 「历史波动率%」「Gamma」「Delta」「理论价格」整列为 0.0000（伪零）。
17:48 重导后全部算完（724/724 有效，与 11-20 完整文件一致）。
用户要求：一键启动与一键补跑在开跑前识别这种"未算完"数据，
**直接停止并说明原因**，等重新导出齐全后再跑。

v0.2.0 变更（2026-11-30，用户明确要求）：
1. **新增交易所文件齐全性检查**：当日「上海股票期权{date}.xls」与
   「深圳股票期权{date}.xls」必须同时存在。此前缺一个仍会放行，
   只用另一个交易所的数据算全市场指标，属静默数据缺失。
   现缺任一个即阻断，并说清缺哪个、去哪里补。
2. **读文件改走 common/io_utils.py 唯一入口**：此前本模块与 00_validate
   各自实现了一份 GBK 解析与备注行剔除，口径不一致（本模块只认 gbk/只认 \\t，
   00_validate 认四编码）。现统一，避免两处规则漂移。

判定口径（严格，宁停勿算错）：
1. 齐全性：上海、深圳两个期权文件都要在；现货观察池缺失只提示不阻断
   （现货价缺失由 00_validate 的门禁处理）。
2. 合约行 = 「代码」非空且不以 # 开头（末尾"#数据来源:通达信"备注行忽略）；
3. IV 占位：任一合约行「隐含波动率%」为 `--`/空 → 未算完
   （实测完整导出 0 占位，出现即说明通达信还没算完）；
4. Greeks 伪零：IV 有效但「Gamma」全部为 0 → 未算完
   （正常文件深虚合约 Gamma 为 0 属真实值，但不会全 0；11-20 实测 114/717 零）。

只读检查，不修改任何文件。检查失败（文件读不了/格式不认识）也如实报告并阻断，
不静默放行——门禁自身出错不能把"未算完"放过去。
"""
from __future__ import annotations

import sys
from pathlib import Path

SCRIPT_VERSION = "0.2.0"

MODULE_INFO = {
    "name": "common/raw_integrity.py",
    "version": "0.2.0",
    "inputs": [
        "data/raw/上海股票期权{date}.xls（GBK制表符文本）",
        "data/raw/深圳股票期权{date}.xls（GBK制表符文本）",
        "data/raw/现货观察池{date}.xls（只做提示）",
    ],
    "outputs": ["(ok, problems) 检查结果，供 run_all/run_backfill 门禁调用"],
    "key_functions": [
        "check_option_file", "check_files_present", "check_raw_date",
        "format_block_message", "EXPECTED_OPTION_FILES",
    ],
    "preserved_features": [
        "只读检查，不改任何文件",
        "IV占位符任一出现即判未算完（完整导出实测0占位）",
        "Gamma全零判Greeks未算（深虚部分零属正常，不误伤）",
        "v0.2.0: 读文件走 common/io_utils.load_table 唯一入口，与 00_validate 同口径",
        "v0.2.0: 上海/深圳两个期权文件缺任一个即阻断（此前静默放行）",
        "现货观察池缺失只提示不阻断（现货价由 00_validate 判）",
    ],
    "known_pitfalls": [
        "通达信xls实为GBK制表符文本，须按文本读而非Excel引擎（已由 io_utils 收口）",
        "末尾#数据来源备注行不是合约，须排除（已由 io_utils.drop_note_rows 收口）",
        "深虚合约Gamma/Delta为0是真实计算结果，只有全零才是未算完",
        "齐全性检查只看文件名，不看内容；内容未算完由 IV/Gamma 检查负责",
    ],
}

IV_COL = "隐含波动率%"
GAMMA_COL = "Gamma"
CODE_COL = "代码"

# 当日必须存在的交易所期权文件（前缀 + 日期 + .xls）
EXPECTED_OPTION_FILES = ("上海股票期权", "深圳股票期权")
# 可选文件：缺失只提示
OPTIONAL_FILES = ("现货观察池",)


def _io_utils():
    """延迟导入 io_utils，避免门禁自身导入失败在模块层就炸。"""
    try:
        from common import io_utils as m
        return m
    except Exception:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from common import io_utils as m
        return m


def _load_tsv(path: Path):
    """按通达信导出格式读取，返回 (DataFrame, 已剔除备注行)。

    统一走 io_utils，编码/分隔符/备注行口径与 00_validate 完全一致。
    """
    iu = _io_utils()
    res = iu.load_table(path)
    return res.df, res.note_rows_dropped


def check_option_file(path: Path) -> list[str]:
    """检查单个期权文件是否已算完，返回问题列表（空列表=完整）。"""
    problems: list[str] = []
    try:
        df, _ = _load_tsv(path)
    except Exception as e:
        return [f"{path.name}: 无法解析（{type(e).__name__}: {str(e)[:80]}），"
                f"无法确认数据是否算完，按未算完处理"]
    if CODE_COL not in df.columns or IV_COL not in df.columns:
        return [f"{path.name}: 缺少「{CODE_COL}」或「{IV_COL}」列，格式不认识，按未算完处理"]
    # 合约行：代码非空且非备注行（io_utils 已剔除，这里再兜一层）
    import pandas as pd
    code = df[CODE_COL].fillna("").astype(str).str.strip().str.replace('"', "", regex=False)
    df = df[(code != "") & (~code.str.startswith("#"))]
    n = len(df)
    if n == 0:
        return [f"{path.name}: 没有任何合约行，空文件"]
    iv = df[IV_COL].fillna("--").astype(str).str.strip()
    n_dash = int(((iv == "--") | (iv == "")).sum())
    if n_dash > 0:
        problems.append(
            f"{path.name}: 隐含波动率有 {n_dash}/{n} 个合约为「--」占位符"
            f"（通达信尚未计算完成；完整导出应为 0 占位）")
    # Greeks 伪零：IV 有效但 Gamma 全 0
    if n_dash == 0 and GAMMA_COL in df.columns:
        g = pd.to_numeric(df[GAMMA_COL].astype(str).str.strip(), errors="coerce")
        if g.notna().all() and (g == 0).all():
            problems.append(
                f"{path.name}: Gamma 全部 {n} 个合约为 0"
                f"（Greeks 尚未计算；正常文件深虚合约部分为0但不会全0）")
    return problems


def check_files_present(raw_dir: Path, date: str) -> list[str]:
    """检查当日应有哪些文件。返回问题列表（空列表=齐全）。

    v0.2.0 新增：两个交易所的期权文件缺任一个都算问题（阻断）。
    现货观察池缺失只作为提示信息，不由本函数返回（见 check_raw_date 的 infos）。
    """
    problems: list[str] = []
    for prefix in EXPECTED_OPTION_FILES:
        p = Path(raw_dir) / f"{prefix}{date}.xls"
        if not p.exists():
            problems.append(f"缺少 {p.name}（{prefix[:2]}交易所当日期权文件不存在）")
    return problems


def check_raw_date(raw_dir: Path, date: str) -> tuple[bool, list[str]]:
    """检查某交易日 raw 里的文件齐全性与内容完整性。返回 (ok, problems)。

    v0.2.0：齐全性先于内容检查。缺文件 → 直接阻断（不再从缺一个交易所
    的文件里静默算出全市场指标）。文件齐全但内容没算完 → 阻断并提示重导。
    """
    problems: list[str] = []
    raw_dir = Path(raw_dir)

    # 1) 文件齐全性（阻断项）
    problems.extend(check_files_present(raw_dir, date))
    if problems:
        return False, problems

    # 2) 内容完整性（阻断项）
    loaded_any = False
    for prefix in EXPECTED_OPTION_FILES:
        p = raw_dir / f"{prefix}{date}.xls"
        loaded_any = True
        problems.extend(check_option_file(p))
    if not loaded_any:
        # 理论上不可达（齐全性已拦截），保底同样阻断
        return False, [f"{date}: 未找到任何期权文件"]
    return (len(problems) == 0), problems


def missing_optional(raw_dir: Path, date: str) -> list[str]:
    """可选文件的缺失提示（不阻断），供调用方打印。"""
    out = []
    for prefix in OPTIONAL_FILES:
        p = Path(raw_dir) / f"{prefix}{date}.xls"
        if not p.exists():
            out.append(f"{p.name} 不存在（现货价将缺失，由第 0 步校验处理）")
    return out


def format_block_message(date: str, problems: list[str]) -> list[str]:
    """生成阻断提示（说清原因与补救办法）。"""
    # 区分「缺文件」与「未算完」，两类的补救动作不同
    is_missing = any(p.startswith("缺少") for p in problems)
    lines = ["!" * 60]
    if is_missing:
        lines.append(f"[停止] {date} 的期权原始数据文件不齐全，本次不启动/不补跑。")
        lines.extend([
            "原因：上海、深圳两个交易所的期权导出文件必须同时存在。",
            "      只拿一个交易所的文件计算，会把单边市场误当成全市场（静默数据缺失）。",
        ])
    else:
        lines.append(f"[停止] {date} 的期权原始数据未计算完成，本次不启动/不补跑。")
        lines.extend([
            "原因：通达信盘后导出时本地定价字段（IV/Greeks）尚未算完，",
            "      此时计算会把缺失当 0/空值，产出误导性指标（如 GEX 伪零）。",
        ])
    lines.extend(f"  - {p}" for p in problems)
    if is_missing:
        lines.extend([
            "补救：1) 在通达信补导缺失交易所的期权行情（上海/深圳各一份）；",
            "      2) 文件名为「上海股票期权{日期}.xls」「深圳股票期权{日期}.xls」，",
            "         放入 data/raw/ 覆盖同名文件；",
            "      3) 再跑一键运行/一键补跑即可。",
        ])
    else:
        lines.extend([
            "补救：1) 在通达信做盘后数据下载并刷新期权行情；",
            "      2) 等「隐含波动率」列全部有值后重新导出，覆盖 raw 同名文件；",
            "      3) 再跑一键运行/一键补跑即可。",
        ])
    lines.append("!" * 60)
    return lines