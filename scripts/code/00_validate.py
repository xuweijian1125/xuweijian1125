"""00_validate.py (adapted) v0.2.3

期权链原始数据校验脚本（支持通达信原始中文列名）。
职责：
- 读取通达信 .xls（含制表符文本 fallback）、.xlsx、.csv；
- 列名映射：中文 -> 英文 schema；
- 代码清洗：="10011425" -> 10011425；
- 类型映射：认购/认沽 -> CALL/PUT；
- 标的推断：从合约名称推断 underlying_code；
- 现货价补充：从现货观察池读取 spot_price；
- 日期提取：从文件名 20YYYYMMDD 提取 data_date；
- schema/空值/重复/业务规则/未来函数校验；
- 输出 manifest 与 validated parquet；失败阻断。

不做：
- 不计算 HV/IV_HV/GEX/Wall；
- 不修改原始文件；
- 不生成交易信号。

v0.2.7 变更（2026-11-30，用户明确要求）：
- **读文件与备注行剔除统一走 common/io_utils.py**：此前 _load_raw 与
  common/raw_integrity.py 各实现一份（编码集合、分隔符、备注行口径都不同），
  现收口为唯一入口 load_table()，本文件的 _load_raw/_detect_encoding 仅做转发。
- 返回的 df 已剔除「#数据来源:通达信」备注行（此前靠 underlying_code 推断
  顺带丢弃，属偶然正确）。
- 其余校验阈值与判据逐项未动（MIN_ROWS/MAX_NULL_RATE/合理性校验全部保持）。

v0.2.3 变更（相对 v0.2.2）：
- _adapt_option_df 开头无条件保证 underlying_code 和 spot_price 两列存在；
- underlying_code 推断失败时打印实际列名 + 文件名 + 名称样例，直接定位列名问题；
- run_validation 按 data_date 过滤 all_files，多日文件混放时只处理匹配日期的文件；
- run_validation 排除所有现货池文件（不只是第一个），避免其他日期的现货文件被当期权文件；
- run_validation 报错信息包含原始列名，便于用户直接把缺失列名加入 COLUMN_ALIASES。

v0.2.2 变更：
- _adapt_option_df 开头强制创建 spot_price 列（NaN），防止 underlying_code 推断失败时下游 KeyError；
- _read_spot_map 扩充现货池列名候选（证券代码/基金代码/最新价/收盘），失败时打印实际列名；
- run_validation 打印数据日期/现货池/期权文件清单，便于排查多日文件混入。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import platform
import re
import sys
from dataclasses import dataclass, field, asdict
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# 常量与默认配置
# ---------------------------------------------------------------------------

SCRIPT_VERSION = "0.2.8"

# 主动剔除（流动性不足，缺现货价不算异常）
EXPECTED_EXCLUDE = {"588080", "159919", "159922", "159901"}

# 英文 schema 是最终输出列
REQUIRED_COLUMNS = {
    "contract_code", "underlying_code", "option_type", "strike_price",
    "expire_date", "iv", "oi", "volume", "contract_multiplier",
    "spot_price", "snapshot_time",
}

# 中文 -> 英文 列名别名（v0.2.3 扩充常见变体）
COLUMN_ALIASES = {
    "contract_code":       ["contract_code", "代码", "合约代码"],
    "contract_name":       ["contract_name", "名称", "合约名称", "合约简称", "证券名称", "基金名称", "标的名称"],
    "option_type":         ["option_type", "类型", "买卖方向", "期权类型", "认购认沽"],
    "strike_price":        ["strike_price", "行权价", "执行价"],
    "expire_date":         ["expire_date", "到期日期", "到期日", "行权日"],
    "iv":                  ["iv", "隐含波动率%", "隐含波动率"],
    "hv_raw":              ["hv_raw", "历史波动率%", "历史波动率"],
    "oi":                  ["oi", "持仓量"],
    "volume":              ["volume", "总量", "成交量"],
    "contract_multiplier": ["contract_multiplier", "合约单位"],
    "days_to_expiry":      ["days_to_expiry", "剩余天数"],
    "gamma_raw":           ["gamma_raw", "Gamma"],
    "delta_raw":           ["delta_raw", "Delta"],
    "option_price":        ["option_price", "现价"],
    "settle_price":        ["settle_price", "结算价"],
}

TYPE_MAP = {
    "认购": "CALL", "认沽": "PUT",
    "C": "CALL", "P": "PUT",
    "CALL": "CALL", "PUT": "PUT",
}

# 标的名称前缀 -> 6位代码（长前缀优先）
PREFIX_MAP = {
    "科创50ETF华夏": "588000",
    "科创板50ETF易方达": "588080",
    "沪深300ETF": "159919",
    "中证500ETF": "159922",
    "深证100ETF": "159901",
    "创业板ETF": "159915",
    "500ETF": "510500",
    "300ETF": "510300",
    "50ETF": "510050",
    # 短前缀兜底，放最后
    "科创板50": "588080",
    "科创50": "588000",
}
IV_MIN, IV_MAX = 0.0, 3.0
STRIKE_MIN = 1e-6
OI_MIN, VOLUME_MIN = 0, 0
MULTIPLIER_MIN = 1e-6
MAX_NULL_RATE = 0.0
MAX_DUP_RATE = 0.05
MIN_ROWS = 10

ENCODINGS = ["utf-8-sig", "utf-8", "gb18030", "gbk"]
DELIMITERS = [",", "\t", ";"]

# 现货池列名候选
SPOT_CODE_CANDIDATES = ["代码", "证券代码", "基金代码", "code", "交易代码", "symbol", "sec_code"]
SPOT_PRICE_CANDIDATES = ["现价", "最新价", "收盘价", "收盘", "close", "price", "spot_price", "closeprice"]

# ============ MODULE_INFO（update_map.py 读取，勿删）============
MODULE_INFO = {
    "name": "00_validate.py",
    "version": SCRIPT_VERSION,
    "inputs": ["data/raw/*.xls（上海期权/深圳期权/现货观察池）"],
    "outputs": [
        "data/validated/validated_{date}.parquet",
        "data/validated/validation_{date}.json",
    ],
    "key_functions": [
        "_adapt_option_df", "_validate_contracts", "_validate_schema",
        "_validate_future_leakage", "_read_spot_map", "_infer_underlying",
        "_null_rate",
    ],
    "known_pitfalls": [
        "v0.2.8: _null_rate 必须显式判字符串占位符，不能只用 isna()。期权链列是 str 类型，交易所未算完时填 '--'/纯空白，isna() 数不到（2026-11-06 实测 714 行占位符报 0.0000 空值率被放行）。占位符集合内联在 _null_rate 内，与 common/raw_integrity.py 同向；改判空口径两处一起改",
        "v0.2.8: MAX_NULL_RATE = 0.0（原 0.30）。原始数据是唯一不可补回的资源，任一必填列出现任何缺失即阻断并提示当日重新下载。回溯已双路径实测：34 个交易日 × 11 必填列全部 0.000000%（重跑适配层 + 读 validated 产物），收到 0% 不会卡死任何历史日期",
        "v0.2.8: IV 超范围（如到期日当天 dte->0 反解发散到 300%+）不得改成 error 阻断——那是完整数据不是缺失，历史日期无法重下，阻断会让每月到期日永久卡死。占位符已由 _null_rate 在校验层拦住，无需再动 _validate_contracts",
        "option_type映射必须用str(x).strip().upper()，x.upper()会因float崩溃",
        "v0.2.7: 读文件与备注行剔除统一走 common/io_utils.load_table()，本文件不再自带一份解析逻辑；改解析规则只改 io_utils 一处，否则 raw_integrity 与 00_validate 会再次口径漂移",
        "_validate_contracts必须有return df，否则去重不生效",
        "重复合约去重不阻断，快照时间晚于当前只warning",
        "缺现货价标的：EXPECTED_EXCLUDE主动剔除走info，其余走warning",
        "PREFIX_MAP需含短前缀'科创50'/'科创板50'兜底",
        "v0.2.6: _validate_value_plausibility 校验项清单（覆盖到字段在但数值荒谬）：① IV 取值种类≤2 种 或 IV 最大值<1%（疑似未计算/字段错位）；② 某标的全部合约行权价相同（疑似列错位）；③ 持仓量整列同值且≥20行（疑似填充/占位）；④ 到期月数量>12 或 <2（常规3~6）；⑤ 快照时间>3种取值（疑似混入不同时点）。只报 warning 不修数值、不阻断——修数值等于伪造事实。未覆盖：现价与期权隐含价背离、跨日行数突变、行权价间距异常，如需可后续追加",
        "v0.2.3: _adapt_option_df 无条件保证 underlying_code/spot_price 两列存在，推断失败打印实际列名",
        "v0.2.3: run_validation 按 data_date 过滤 all_files，排除所有现货池文件（不只第一个）",
        "v0.2.2: _read_spot_map 扩充现货池列名候选，失败时打印实际列名",
    ],
}
# ================================================================

# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------

@dataclass
class ValidationResult:
    data_date: Optional[str] = None
    run_time: Optional[str] = None
    input_dir: Optional[str] = None
    report_dir: Optional[str] = None
    files_scanned: int = 0
    files_valid: int = 0
    files_failed: int = 0
    total_rows: int = 0
    valid_rows: int = 0
    encoding_used: Optional[str] = None
    delimiter_used: Optional[str] = None
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    infos: List[str] = field(default_factory=list)
    column_null_rates: Dict[str, float] = field(default_factory=dict)
    duplicate_contracts: int = 0
    outlier_rows: int = 0
    blocked: bool = False
    spot_map_size: int = 0
    manifest: Dict[str, Any] = field(default_factory=dict)

    def add_error(self, msg: str):
        self.errors.append(msg); self.blocked = True

    def add_warning(self, msg: str):
        self.warnings.append(msg)

    def add_info(self, msg: str):
        self.infos.append(msg)

# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _file_hash(path: Path) -> str:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                h.update(chunk)
    except Exception:
        return ""
    return h.hexdigest()

def _clean_code(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    m = re.search(r'(\d{6,})', str(v))
    return m.group(1) if m else str(v).strip()

def _infer_underlying(name) -> Optional[str]:
    if name is None:
        return None
    s = str(name).upper()
    for p in sorted(PREFIX_MAP.keys(), key=len, reverse=True):
        if p.upper() in s:
            return PREFIX_MAP[p]
    return None

def _parse_date_maybe(text: Optional[str]) -> Optional[date]:
    if not text:
        return None
    text = str(text).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None

def _extract_date_from_name(name: str) -> Optional[date]:
    m = re.search(r'(20\d{6})', str(name))
    if m:
        try:
            return datetime.strptime(m.group(1), "%Y%m%d").date()
        except ValueError:
            return None
    return _parse_date_maybe(name)

def _parse_datetime_maybe(text: Optional[str]) -> Optional[datetime]:
    if not text:
        return None
    text = str(text).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y%m%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None

def _safe_float(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")

def _safe_float_single(v) -> float:
    try:
        return float(str(v).replace(",", "").replace("=", "").replace('"', ""))
    except Exception:
        return float("nan")

def _null_rate(series: pd.Series) -> float:
    """空值率 = NaN 占比 + 字符串占位符占比（v0.2.8 起）。

    为什么不能只用 isna()：期权链各列经 common/io_utils 读入后是 **str 类型**，
    交易所尚未算完时填的是 '--' / 纯空白 这类**字符串占位符**，不是 NaN。
    旧实现 float(series.isna().mean()) 对它们完全瞎——2026-11-06 那天
    IV 列有 714 行 '--' 占位符，却报「最大空值率 0.0000」被放行。
    common/io_utils.py 的 known_pitfalls 早就写明「空串不是 NaN，须显式判空」，
    但一直未落实到本函数。

    占位符集合与 common/raw_integrity.py 的 IV 判空口径同向（那边是任一 '--'
    即判未算完）：raw_integrity 只查 IV/Gamma 两列且在开跑前，本函数覆盖全部
    11 个必填列且在 schema 校验层，两道闸口径一致不漂移。集合内联于此，本函数
    是唯一消费者，无需另立模块常量。
    """
    placeholders = frozenset({"", "--", "-", "nan", "none", "null", "n/a", "na"})
    if len(series) == 0:
        return 0.0
    isna = series.isna()
    text = series.astype(str).str.strip().str.lower()
    hit = isna | text.isin(placeholders)
    return float(hit.mean())

def _io_utils():
    """延迟导入统一解析入口 common/io_utils.py（v0.2.7 起，读文件口径唯一）。"""
    try:
        from common import io_utils as m
        return m
    except Exception:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from common import io_utils as m
        return m

def _detect_encoding(path: Path) -> Tuple[str, str]:
    return _io_utils().detect_encoding(path)

def _load_raw(path: Path) -> Tuple[pd.DataFrame, str, str]:
    """读取原始导出文件，返回 (df, encoding, separator)。

    v0.2.7：**读文件与备注行剔除统一走 common/io_utils.py**。
    此前本函数与 common/raw_integrity.py 各写一份（编码集合、分隔符、
    备注行剔除口径均不同），现收口为唯一入口，避免两处规则漂移。
    返回的 df 已剔除 `#数据来源:通达信` 备注行。
    """
    iu = _io_utils()
    res = iu.load_table(path)
    if res.note_rows_dropped > 0:
        print(f"[INFO][_load_raw] {path.name}: 剔除备注/空行 {res.note_rows_dropped} 行")
    return res.df, res.encoding, res.separator

def _find_col(df: pd.DataFrame, candidates: List[str]) -> Optional[str]:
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

def _read_spot_map(path: Path) -> Dict[str, float]:
    """读现货观察池，返回 {6位代码: 现价}。
    v0.2.3：扩充列名候选；识别失败时打印实际列名，便于排查。
    """
    df, _, _ = _load_raw(path)
    code_col = _find_col(df, SPOT_CODE_CANDIDATES)
    price_col = _find_col(df, SPOT_PRICE_CANDIDATES)
    if code_col is None or price_col is None:
        print(f"[WARN][_read_spot_map] 现货池列名识别失败: {path.name}")
        print(f"  实际列名: {[str(c) for c in df.columns]}")
        print(f"  code_col={code_col}, price_col={price_col}")
        return {}
    out = {}
    skipped = 0
    for _, r in df.iterrows():
        c = _clean_code(r[code_col])
        p = _safe_float_single(r[price_col])
        if len(c) == 6 and pd.notna(p) and p > 0:
            out[c] = float(p)
        else:
            skipped += 1
    print(f"[INFO][_read_spot_map] {path.name}: 解析 {len(out)} 条现货价（跳过 {skipped} 行），"
          f"样例: {list(out.items())[:3]}")
    return out

# ---------------------------------------------------------------------------
# 适配层：通达信原始 -> 英文 schema
# ---------------------------------------------------------------------------

def _adapt_option_df(
    raw: pd.DataFrame,
    spot_map: Dict[str, float],
    data_date: date,
    source_file: str = "",
) -> pd.DataFrame:
    df = raw.copy()

    # v0.2.3: 无条件保证两列存在，防止下游 KeyError。
    # 注意：如果 raw 里已有 underlying_code，不覆盖。
    if "underlying_code" not in df.columns:
        df["underlying_code"] = None
    df["spot_price"] = np.nan

    # 列名映射
    for target, aliases in COLUMN_ALIASES.items():
        if target in df.columns:
            continue
        for a in aliases:
            if a in df.columns:
                df = df.rename(columns={a: target})
                break

    if "contract_code" in df.columns:
        df["contract_code"] = df["contract_code"].apply(_clean_code)

    if "option_type" in df.columns:
        df["option_type"] = (
            df["option_type"]
            .astype(object)
            .map(lambda x: TYPE_MAP.get(str(x).strip().upper(), str(x).strip()))
        )

    # underlying_code 推断（仅当全空时）
    if df["underlying_code"].isna().all():
        if "contract_name" in df.columns:
            inferred = df["contract_name"].apply(_infer_underlying)
            n_ok = int(inferred.notna().sum())
            df["underlying_code"] = inferred
            if n_ok == 0:
                sample = df["contract_name"].dropna().astype(str).head(5).tolist()
                print(f"[WARN][_adapt_option_df] {source_file}: '名称' 列存在但 PREFIX_MAP 全部未命中。")
                print(f"  名称样例: {sample}")
                print(f"  → 请把缺失的标的名称前缀加入 PREFIX_MAP。")
        else:
            actual_cols = [str(c) for c in raw.columns]
            print(f"[WARN][_adapt_option_df] {source_file}: 未找到 'underlying_code' 也找不到 '名称' 列。")
            print(f"  实际列名: {actual_cols}")
            print(f"  → 请把实际名称列名加入 COLUMN_ALIASES['contract_name']。")

    # 映射 spot_price
    df["spot_price"] = df["underlying_code"].map(spot_map)
    n_unmapped = int(df["spot_price"].isna().sum())
    if n_unmapped > 0 and len(df) > 0:
        unmapped = df.loc[df["spot_price"].isna(), "underlying_code"].dropna().unique().tolist()
        if unmapped:
            print(f"[INFO][_adapt_option_df] {source_file}: spot_price 未映射 {n_unmapped}/{len(df)} 行，"
                  f"未命中标的: {unmapped[:10]}")

    if "snapshot_time" not in df.columns:
        df["snapshot_time"] = f"{data_date.isoformat()} 15:00:00"

    df["data_date"] = str(data_date)

    # 过滤：underlying_code 非空
    before = len(df)
    df = df[df["underlying_code"].notna()].copy()
    n_drop_underlying = before - len(df)

    # 过滤：option_type 有效
    n_drop_type = 0
    if "option_type" in df.columns:
        before2 = len(df)
        df = df[df["option_type"].isin(["CALL", "PUT"])].copy()
        n_drop_type = before2 - len(df)

    if n_drop_underlying > 0:
        print(f"[INFO][_adapt_option_df] {source_file}: 过滤 underlying_code 为空 {n_drop_underlying} 行，剩余 {len(df)}")
    if n_drop_type > 0:
        print(f"[INFO][_adapt_option_df] {source_file}: 过滤 option_type 无效 {n_drop_type} 行，剩余 {len(df)}")

    return df

# ---------------------------------------------------------------------------
# 校验逻辑（在适配后的 df 上跑，保持不变）
# ---------------------------------------------------------------------------

def _validate_schema(df: pd.DataFrame, result: ValidationResult):
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        result.add_error(f"适配后仍缺必填列: {sorted(missing)}")
    extra = set(df.columns) - REQUIRED_COLUMNS
    if extra:
        result.add_warning(f"存在未映射列: {sorted(extra)[:20]}")
    for col in REQUIRED_COLUMNS & set(df.columns):
        nr = _null_rate(df[col])
        # 精度 4->6 位：阈值收到 0 后，4 位小数会把极小缺失显示成 0.0000，
        # 报错信息里看不出到底缺了几行。
        result.column_null_rates[col] = round(nr, 6)
        if nr > MAX_NULL_RATE:
            n_bad = int(round(nr * len(df)))
            result.add_error(
                f"列 {col} 存在缺失/占位符: {n_bad} 行（{nr:.4%}），"
                f"超过阈值 {MAX_NULL_RATE:.0%}。原始数据必须 100% 完整，"
                f"过时就无法补回——多半是交易所尚未算完就导出，"
                f"请当日重新下载该日原始数据后重跑"
            )

def _validate_contracts(df: pd.DataFrame, data_date: date, result: ValidationResult):
    df = df.copy()

    if "contract_code" in df.columns:
        bad = df["contract_code"].astype(str).str.strip().apply(lambda x: not x.isdigit())
        if bad.mean() > 0:
            result.add_warning(f"合约代码非纯数字占比: {bad.mean():.2%}")

    if "expire_date" in df.columns:
        df["_expire"] = df["expire_date"].apply(_parse_date_maybe)
        na = df["_expire"].isna()
        past = df["_expire"] < data_date
        if na.any():
            result.add_error(f"到期日无法解析行数: {na.sum()}")
        if past.any():
            result.add_error(f"到期日早于数据日期行数: {past.sum()}, data_date={data_date}")

    if "strike_price" in df.columns:
        s = _safe_float(df["strike_price"])
        bad = (s <= STRIKE_MIN) | s.isna()
        if bad.any():
            result.add_error(f"行权价异常行数: {bad.sum()}")

    if "iv" in df.columns:
        iv = _safe_float(df["iv"])
        iv = iv.where(iv <= IV_MAX, iv / 100.0)
        bad = (iv < IV_MIN) | (iv > IV_MAX) | iv.isna()
        if bad.any():
            sample = df.loc[bad, "iv"].head(10).tolist()
            result.add_warning(f"IV异常行数: {bad.sum()}, 示例原值: {sample}")

    if "oi" in df.columns:
        oi = _safe_float(df["oi"])
        bad = (oi < OI_MIN) | oi.isna()
        if bad.any():
            result.add_warning(f"持仓量异常行数: {bad.sum()}")

    if "volume" in df.columns:
        v = _safe_float(df["volume"])
        bad = (v < VOLUME_MIN) | v.isna()
        if bad.any():
            result.add_warning(f"成交量异常行数: {bad.sum()}")

    if "contract_multiplier" in df.columns:
        m = _safe_float(df["contract_multiplier"])
        bad = (m <= MULTIPLIER_MIN) | m.isna()
        if bad.any():
            result.add_error(f"合约单位异常行数: {bad.sum()}")

    key_cols = ["contract_code", "expire_date", "strike_price", "option_type"]
    if all(c in df.columns for c in key_cols):
        dup = df.duplicated(subset=key_cols, keep=False)
        cnt = int(dup.sum())
        result.duplicate_contracts = cnt
        if cnt > 0:
            rate = cnt / max(len(df), 1)
            dup_codes = df.loc[dup, "contract_code"].head(10).tolist()
            result.add_warning(f"重复合约: {cnt} 行 ({rate:.2%}), 示例代码: {dup_codes}")
            before = len(df)
            df = df.drop_duplicates(subset=key_cols, keep="first").reset_index(drop=True)
            result.add_warning(f"重复合约已去重: {before - len(df)} 行，剩余 {len(df)}")

    if all(c in df.columns for c in ("strike_price", "spot_price")):
        s = _safe_float(df["strike_price"])
        sp = _safe_float(df["spot_price"])
        ratio = (s / sp).replace([np.inf, -np.inf], np.nan)
        out = (ratio < 0.3) | (ratio > 3.0) | ratio.isna()
        if out.any():
            result.outlier_rows += int(out.sum())
            result.add_warning(f"行权价偏离现货过远行数: {out.sum()}")

    if "snapshot_time" in df.columns:
        snap = df["snapshot_time"].apply(_parse_datetime_maybe)
        now = datetime.now()
        late = snap > now
        if late.any():
            result.add_warning(f"快照时间晚于当前时间行数: {late.sum()}（凌晨跑当天数据属正常，不阻断）")
        uniq = snap.dropna().dt.strftime("%Y-%m-%d %H:%M:%S").unique()[:5]
        result.add_warning(f"snapshot_time 样例: {list(uniq)}")

    _validate_value_plausibility(df, data_date, result)
    return df


def _validate_value_plausibility(df: pd.DataFrame, data_date: date,
                                 result: "ValidationResult"):
    """数值合理性校验（v0.1.6，2026-11-29）。

    背景：此前只校验"文件在、格式对、字段非空"，不校验数值本身是否合理
    （技术债 #8）。文件完整性门禁拦不住"字段都在但数值荒谬"的情况，
    例如 IV 全为 0.01%、行权价与现货差三个数量级、持仓量整列同一值。

    设计原则（对齐真实性原则）：只报不修。异常统一记 warning 并在报告中
    如实展示，绝不静默修正或填充——修正数值等于伪造事实。
    """
    n = max(len(df), 1)

    # 1) IV 分布合理性：真实期权 IV 极少全为同一常数（多为"未计算"的残留值）
    if "iv" in df.columns:
        iv = _safe_float(df["iv"])
        iv = iv.where(iv <= IV_MAX, iv / 100.0)
        v = iv.dropna()
        if len(v) >= 10:
            if v.nunique() <= 2:
                result.add_warning(
                    f"IV 取值种类过少（{v.nunique()} 种，{len(v)} 行）——"
                    f"疑似未计算或占位值，请核对导出是否完整")
            if v.max() < 0.01:
                result.add_warning(
                    f"IV 最大值仅 {v.max():.4%}，期权 IV 不应如此低——疑似字段错位")

    # 2) 行权价聚集度：同一标的全部合约行权价相同 → 解析错列
    if all(c in df.columns for c in ("strike_price", "underlying_code")):
        g = df.groupby("underlying_code")["strike_price"].nunique()
        flat = g[g <= 1]
        if len(flat) and len(g) >= 1:
            result.add_warning(
                f"以下标的全部合约行权价相同（疑似列错位）: {list(flat.index)[:5]}")

    # 3) 持仓量整列同值：真实市场各合约 OI 必有差异
    if "oi" in df.columns:
        oi = _safe_float(df["oi"])
        v = oi.dropna()
        if len(v) >= 20 and v.nunique() == 1:
            result.add_warning(
                f"持仓量整列为同一值 {v.iloc[0]}（{len(v)} 行）——疑似填充或占位")

    # 4) 到期日跨度：单日快照通常覆盖 3~6 个到期月，过多或过少都异常
    if "expire_date" in df.columns:
        exp = df["expire_date"].apply(_parse_date_maybe).dropna()
        n_exp = exp.nunique()
        if n_exp and (n_exp > 12 or n_exp < 2):
            result.add_warning(
                f"到期月数量异常: {n_exp} 个（常规 3~6 个），请核对数据完整性")

    # 5) 快照时间离散度：整批应来自同一次行情快照
    if "snapshot_time" in df.columns:
        snap = df["snapshot_time"].apply(_parse_datetime_maybe).dropna()
        if len(snap) and snap.nunique() > 3:
            result.add_warning(
                f"快照时间有 {snap.nunique()} 种取值（应为同一次快照）——"
                f"疑似混入了不同时点的数据")

    return

def _validate_future_leakage(df: pd.DataFrame, data_date: date, result: ValidationResult):
    if "expire_date" in df.columns:
        exp = df["expire_date"].apply(_parse_date_maybe)
        if (exp < data_date).any():
            result.add_error("存在到期日早于数据日期的合约，可能引入未来函数")
    if "snapshot_time" in df.columns:
        snap = df["snapshot_time"].apply(_parse_datetime_maybe)
        cutoff = datetime(data_date.year, data_date.month, data_date.day, 23, 59, 59)
        late = snap > cutoff
        if late.any():
            result.add_warning(f"快照时间晚于数据日期当日收盘行数: {late.sum()}")

# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def run_validation(
    input_dir: str,
    report_dir: str,
    data_date_str: Optional[str] = None,
    spot_file: Optional[str] = None,
) -> ValidationResult:
    result = ValidationResult()
    result.run_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    result.input_dir = input_dir
    result.report_dir = report_dir

    input_path = Path(input_dir)
    report_path = Path(report_dir)
    report_path.mkdir(parents=True, exist_ok=True)

    if not input_path.exists():
        result.add_error(f"输入目录不存在: {input_dir}")
        return result

    # 1. 扫描所有文件
    all_files = sorted(
        p for p in input_path.iterdir()
        if p.is_file() and p.suffix.lower() in (".csv", ".xls", ".xlsx")
    )
    result.files_scanned = len(all_files)
    if not all_files:
        result.add_error("输入目录中没有 csv/xls/xlsx 文件")
        return result

    # 2. 推断 data_date（优先参数，其次文件名）
    data_date: Optional[date] = _parse_date_maybe(data_date_str) if data_date_str else None
    if data_date is None:
        for f in all_files:
            data_date = _extract_date_from_name(f.stem)
            if data_date:
                break
    if data_date is None:
        data_date = date.today()
        result.add_warning("未能从参数/文件名解析数据日期，fallback 到当天")
    result.data_date = str(data_date)

    # 3. 按 data_date 过滤 all_files（v0.2.3：避免多日文件混入）
    date_str = data_date.strftime("%Y%m%d")
    matched = [f for f in all_files if date_str in f.name]
    unmatched = [f for f in all_files if date_str not in f.name]
    if unmatched:
        msg = f"跳过 {len(unmatched)} 个与数据日期 {date_str} 不匹配的文件: {[f.name for f in unmatched]}"
        print(f"[WARN] {msg}")
        result.add_warning(msg)
    if matched:
        all_files = matched
    else:
        result.add_error(f"没有与数据日期 {date_str} 匹配的文件（共 {len(all_files)} 个）")
        return result

    # 4. 分离现货池和期权文件（v0.2.3：排除所有现货池文件，不只第一个）
    spot_candidates = [f for f in all_files if ("现货" in f.name or "观察" in f.name)]
    if spot_file:
        spot_path = Path(spot_file)
        if not spot_path.exists():
            result.add_error(f"现货文件不存在: {spot_file}")
            return result
    else:
        spot_path = spot_candidates[0] if spot_candidates else None
    option_files = [f for f in all_files if f not in spot_candidates]

    if not option_files:
        result.add_error("没有找到期权链文件（排除现货池后为空）")
        return result

    print(f"[INFO] 数据日期: {data_date}")
    print(f"[INFO] 现货池: {spot_path.name if spot_path else '未指定'}")
    print(f"[INFO] 期权文件 ({len(option_files)} 个): {[f.name for f in option_files]}")

    # 5. 读现货池
    spot_map: Dict[str, float] = {}
    if spot_path is not None:
        try:
            spot_map = _read_spot_map(spot_path)
            result.spot_map_size = len(spot_map)
            if not spot_map:
                result.add_warning(f"现货池读取到 0 条 spot_price: {spot_path.name}")
        except Exception as e:
            result.add_warning(f"现货池读取失败: {e}")
    else:
        result.add_warning("未找到现货观察池，spot_price 可能全空")

    # 6. 处理每个期权文件
    all_dfs: List[pd.DataFrame] = []

    for fpath in option_files:
        try:
            raw, enc, sep = _load_raw(fpath)
            if result.encoding_used is None:
                result.encoding_used = enc
                result.delimiter_used = sep
        except Exception as e:
            result.add_error(f"文件加载失败 {fpath.name}: {e}")
            continue

        if raw.empty or len(raw) < MIN_ROWS:
            result.add_error(f"文件行数不足 {MIN_ROWS}: {fpath.name}, rows={len(raw)}")
            continue
        result.total_rows += len(raw)

        adapted = _adapt_option_df(raw, spot_map, data_date, source_file=fpath.name)

        if adapted.empty:
            raw_cols = [str(c) for c in raw.columns]
            result.add_error(f"适配后为空: {fpath.name}")
            result.add_error(f"  原始列名: {raw_cols}")
            result.add_error(f"  underlying_code 推断失败，请检查 COLUMN_ALIASES['contract_name'] 或 PREFIX_MAP")
            continue

        # v0.2.3: 防御性保证两列存在（双保险）
        if "spot_price" not in adapted.columns:
            adapted["spot_price"] = np.nan
            result.add_warning(f"spot_price 列缺失，已补全 NaN: {fpath.name}")
        if "underlying_code" not in adapted.columns:
            adapted["underlying_code"] = None
            result.add_warning(f"underlying_code 列缺失，已补全 None: {fpath.name}")

        # 诊断：缺现货价标的。主动剔除走 info，意外缺失走 warning。
        missing_mask = adapted["spot_price"].isna() | (adapted["spot_price"] <= 0)
        if missing_mask.any():
            miss_codes = set(adapted.loc[missing_mask, "underlying_code"].dropna().unique())
            expected = miss_codes & EXPECTED_EXCLUDE
            unexpected = miss_codes - EXPECTED_EXCLUDE

            if expected:
                sub = adapted[missing_mask & adapted["underlying_code"].isin(expected)]
                detail = sub["underlying_code"].value_counts()
                detail_str = ", ".join(f"{c}({n}行)" for c, n in detail.items())
                result.add_info(f"主动剔除缺现货价标的（预期内）: {detail_str}")
                print(f"[信息] 主动剔除缺现货价标的: {detail_str}")

            if unexpected:
                sub = adapted[missing_mask & adapted["underlying_code"].isin(unexpected)]
                detail = sub["underlying_code"].value_counts()
                detail_str = ", ".join(f"{c}({n}行)" for c, n in detail.items())
                result.add_warning(f"意外缺现货价标的（将过滤）: {detail_str}，请加入现货观察池")
                print(f"[警告] 意外缺现货价标的（将过滤）: {detail_str}")

            before = len(adapted)
            adapted = adapted[~missing_mask].copy()
            print(f"[提示] 过滤缺现货价行: {before - len(adapted)}，剩余 {len(adapted)}")

        if adapted.empty:
            result.add_error(
                f"过滤缺现货价后为空: {fpath.name}，"
                f"请把对应 ETF 加入现货观察池，或用 put-call parity 估算"
            )
            continue
        _validate_schema(adapted, result)
        adapted = _validate_contracts(adapted, data_date, result)
        _validate_future_leakage(adapted, data_date, result)

        adapted["source_file"] = fpath.name
        all_dfs.append(adapted)

    if result.errors:
        result.files_failed = len(option_files)
    else:
        result.files_valid = len(option_files)
        result.valid_rows = sum(len(d) for d in all_dfs)

    manifest: Dict[str, Any] = {
        "script": "00_validate.py", "version": SCRIPT_VERSION,
        "python": platform.python_version(),
        "data_date": result.data_date, "run_time": result.run_time,
        "input_dir": input_dir, "report_dir": report_dir,
        "files_scanned": result.files_scanned,
        "files_valid": result.files_valid, "files_failed": result.files_failed,
        "total_rows": result.total_rows, "valid_rows": result.valid_rows,
        "encoding_used": result.encoding_used, "delimiter_used": result.delimiter_used,
        "duplicate_contracts": result.duplicate_contracts,
        "outlier_rows": result.outlier_rows,
        "spot_map_size": result.spot_map_size,
        "expected_exclude": sorted(EXPECTED_EXCLUDE),
        "blocked": result.blocked,
        "errors": result.errors, "warnings": result.warnings, "infos": result.infos,
        "column_null_rates": result.column_null_rates,
        "file_hashes": {f.name: _file_hash(f) for f in all_files},
    }
    result.manifest = manifest

    report_file = report_path / f"validation_{result.data_date}.json"
    with open(report_file, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2, default=str)

    if all_dfs and not result.blocked:
        out_df = pd.concat(all_dfs, ignore_index=True)
        out_file = report_path / f"validated_{result.data_date}.parquet"
        # v0.2.4: 原子写，避免中断留下半截 parquet 打断 02 及下游
        from atomic_write import atomic_write_parquet
        atomic_write_parquet(out_df, out_file, index=False)
    elif result.blocked:
        result.add_error("校验未通过，阻断进入 02_compute_indicators.py")

    return result

def main():
    parser = argparse.ArgumentParser(description="期权链原始数据校验（通达信适配版）")
    parser.add_argument("--date", default=None)
    parser.add_argument("--input-dir", default="data/raw")
    parser.add_argument("--report-dir", default="data/validated")
    parser.add_argument("--spot-file", default=None,
                        help="现货观察池路径；不传则自动在 input-dir 找含'现货'或'观察'的文件")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    result = run_validation(args.input_dir, args.report_dir, args.date, args.spot_file)

    if result.blocked:
        logging.error("校验失败，流程阻断")
        for e in result.errors:
            logging.error("ERROR: %s", e)
        for w in result.warnings:
            logging.warning("WARN: %s", w)
        for i in result.infos:
            logging.info("INFO: %s", i)
        sys.exit(1)
    logging.info("校验通过")
    for w in result.warnings:
        logging.warning("WARN: %s", w)
    for i in result.infos:
        logging.info("INFO: %s", i)
    sys.exit(0)

if __name__ == "__main__":
    main()
