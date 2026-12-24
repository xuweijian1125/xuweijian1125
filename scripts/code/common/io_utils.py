"""io_utils.py (v1.0.0) — 通达信导出文件的唯一解析入口（只读）。

状态：**已实现**（2026-11-30）。此前为「空占位模块」，导致
`common/raw_integrity.py` 与 `00_validate.py` 各自实现了一份读文件逻辑，
两份口径不一致：

  维度            raw_integrity（旧）            00_validate（旧）
  --------------  ------------------------------  -----------------------------------
  编码            只认 gbk                        utf-8-sig / utf-8 / gb18030 / gbk
  分隔符          只认 \\t                        csv 走四编码×三分隔符探测
  备注行          只剔除「代码以#开头」          不剔除（靠 underlying_code 推断丢弃）
  行数判断        过滤备注行后 >=1                原始行数 >=10

本模块收编上述规则，给出唯一口径。两处调用方只保留各自的阈值（如
MIN_ROWS、MAX_NULL_RATE），读文件与清洗一律走这里。

统一口径（严格版，宁停勿算错）：
1. 文件形态：通达信 .xls 实为 GBK 制表符文本；也兼容真 Excel、csv。
2. 表头：第一条含「代码」列的行（容许表头前有空行）。
3. 备注行：`代码` 为空 或 以 `#` 开头（如 `#数据来源:通达信`）→ 剔除。
   备注行内的 `#` 之后内容一律丢弃。
4. 清洗后无任何数据行 → 返回空 DataFrame，由调用方决定是否阻断。
5. 只读，不修改原始文件。

不做什么：
- 不做业务校验（到期日/行权价/IV 合理性等），那是 00_validate 的职责；
- 不判断文件是否齐全（由 raw_integrity 的 dates/expected 检查负责）；
- 不写入任何文件。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

SCRIPT_VERSION = "1.0.0"

MODULE_INFO = {
    "name": "common/io_utils.py",
    "version": SCRIPT_VERSION,
    "inputs": ["data/raw/*.xls（GBK制表符文本伪装的 .xls）/ *.xlsx / *.csv"],
    "outputs": ["(DataFrame, encoding, separator) 统一返回值，供 raw_integrity / 00_validate 调用"],
    "key_functions": [
        "detect_encoding", "load_raw_text", "load_table", "drop_note_rows",
        "is_note_code", "read_raw_dir",
    ],
    "preserved_features": [
        "只读，不改任何原始文件",
        "备注行剔除口径唯一：代码为空或以 '#' 开头",
        "编码顺序 utf-8-sig / utf-8 / gb18030 / gbk，兼容 GBK 与 UTF-8 导出",
        "真 Excel 文件走 excel 引擎，不是制表符文本时自动改道",
        "清洗后为零行不清洗成假数据，返回空表由调用方决定阻断",
    ],
    "known_pitfalls": [
        "通达信xls实为GBK制表符文本，须按文本读而非Excel引擎（直接走xlrd会失败）",
        "末尾「#数据来源:通达信」不是合约行，且行内列数不足表头，不剔除会污染聚合",
        "表头前可能存在空行，须按「含代码列」定位而非固定首行",
        "现货观察池表头是「名称(22)」这类带后缀列名，列名匹配须允许包含匹配",
        "不要用 dtype=str 后对空串做 isnull 判断——空串不是 NaN，须显式判空",
    ],
}

ENCODINGS = ["utf-8-sig", "utf-8", "gb18030", "gbk"]
DELIMITERS = [",", "\t", ";"]
CODE_COL_CANDIDATES = ["代码", "证券代码", "基金代码", "合约代码", "code", "交易代码", "symbol", "sec_code"]
MIN_COLUMNS = 3


@dataclass
class LoadResult:
    """统一读取结果。"""
    df: object                      # pd.DataFrame（已剔除备注行）
    encoding: str = ""              # 实际使用的编码；excel 引擎为 "excel"
    separator: str = ""             # 实际分隔符；excel 为 ","
    note_rows_dropped: int = 0      # 剔除的备注行数
    raw_rows: int = 0               # 剔除前原始行数
    path: str = ""


def is_note_code(v) -> bool:
    """判断某个「代码」取值是否属于备注行（空 或 以 # 开头）。"""
    s = "" if v is None else str(v)
    s = s.strip().strip('"').strip("=").strip()
    if s == "" or s.lower() in ("nan", "none"):
        return True
    return s.startswith("#")


def detect_encoding(path: Path) -> Tuple[str, str]:
    """探测编码与分隔符（仅对文本形态文件有意义）。"""
    import pandas as pd
    for enc in ENCODINGS:
        for sep in DELIMITERS:
            try:
                df = pd.read_csv(path, encoding=enc, sep=sep, nrows=5, dtype=str)
                if len(df.columns) >= MIN_COLUMNS:
                    return enc, sep
            except Exception:
                continue
    raise ValueError(f"无法识别文件编码或分隔符: {path}")


def _read_text_like(path: Path) -> Tuple[object, str, str]:
    """按文本读取（含通达信伪装的 .xls）。"""
    import pandas as pd
    last_err: Optional[Exception] = None
    for enc in ENCODINGS:
        try:
            df = pd.read_csv(path, sep="\t", encoding=enc, dtype=str)
            if df.shape[1] > MIN_COLUMNS:
                return df, enc, "\t"
        except Exception as e:      # 编码不对会抛 UnicodeDecodeError
            last_err = e
            continue
    # 制表符失败 → 再试通用探测（逗号/分号分隔的 csv）
    try:
        enc, sep = detect_encoding(path)
        return pd.read_csv(path, encoding=enc, sep=sep, low_memory=False, dtype=str), enc, sep
    except Exception as e:
        raise ValueError(
            f"文件无法按文本解析: {path.name}（制表符尝试失败；探测亦失败: {e}）"
        ) from (last_err or e)


def load_raw_text(path) -> LoadResult:
    """读取通达信导出文件，返回 LoadResult（尚未剔除备注行）。

    真 Excel（openpyxl 能打开）优先走 excel 引擎；否则按文本读。
    """
    import pandas as pd
    path = Path(path)
    suffix = path.suffix.lower()
    df = None
    enc, sep = "", ""

    if suffix == ".xlsx":
        df = pd.read_excel(path, engine="openpyxl", dtype=str)
        enc, sep = "excel", ","
    elif suffix == ".xls":
        # 通达信 .xls 是 GBK 制表符文本，优先按文本读（比 xlrd 更可靠）
        try:
            df, enc, sep = _read_text_like(path)
        except Exception as text_err:
            try:
                df = pd.read_excel(path, engine="xlrd", dtype=str)
                enc, sep = "excel", ","
            except Exception as excel_err:
                raise ValueError(
                    f"xls 既非制表符文本也非 Excel: {path.name}"
                    f"（文本: {type(text_err).__name__}；Excel: {type(excel_err).__name__}）"
                )
    elif suffix == ".csv":
        df, enc, sep = _read_text_like(path)
    else:
        raise ValueError(f"不支持的文件类型: {path}")

    return LoadResult(df=df, encoding=enc, separator=sep, raw_rows=len(df), path=str(path))


def drop_note_rows(df, code_col: Optional[str] = None):
    """剔除备注行，返回 (清洗后 df, 剔除行数)。

    code_col 为空时自动在列名里找「代码」类列；找不到则不剔除只做空行清理。
    """
    import pandas as pd
    if df is None or len(df) == 0:
        return df, 0
    before = len(df)
    col = code_col or find_col(df, CODE_COL_CANDIDATES)
    out = df
    if col is not None:
        mask = out[col].apply(lambda v: not is_note_code(v))
        out = out[mask]
    # 备用清理：整行全空的行
    out = out.dropna(how="all")
    return out, before - len(out)


def find_col(df, candidates: List[str]) -> Optional[str]:
    """按候选列名找实际列（先精确、再包含匹配）。"""
    cols = [str(c).strip() for c in df.columns]
    for cand in candidates:
        for c in cols:
            if cand == c:
                return c
    for cand in candidates:
        for c in cols:
            if cand in c:
                return c
    return None


def load_table(path) -> LoadResult:
    """对外主入口：读文件 + 剔除备注行，一步到位。"""
    res = load_raw_text(path)
    res.df, res.note_rows_dropped = drop_note_rows(res.df)
    return res


def read_raw_dir(raw_dir, prefix: str, date: str):
    """按「{prefix}{date}.xls」定位文件并读取。

    只做存在性判断与读取，不判断「应有哪些文件」（那是调用方的清单职责）。
    返回 (path or None, LoadResult or None, 错误信息 or "")。
    """
    p = Path(raw_dir) / f"{prefix}{date}.xls"
    if not p.exists():
        return None, None, f"缺少文件 {p.name}"
    try:
        return p, load_table(p), ""
    except Exception as e:
        return p, None, f"{p.name} 读取失败: {type(e).__name__}: {e}"


def strip_inline_note(text: str) -> str:
    """截掉行内 `#` 之后的内容（备注行常带尾随列）。"""
    s = "" if text is None else str(text)
    idx = s.find("#")
    return s if idx < 0 else s[:idx]


def normalize_code(v) -> str:
    """把 `="10011425"` 清洗成 `10011425`（仅数字部分）。"""
    if v is None:
        return ""
    s = str(v).replace("=", "").replace('"', "").strip()
    m = re.search(r"(\d{6,})", s)
    return m.group(1) if m else s