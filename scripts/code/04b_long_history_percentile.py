"""04b_long_history_percentile.py

职责：
- 读长历史（11 年）聚合表 data/long_history/features/iv_term_long_by_code.parquet；
- 对每个 code 的 10 个 IV/偏度/风险逆转水平值算**长窗历史分位**
  （252 / 504 / 全历史三档，PIT 滚动，不含未来值）；
- 输出两份产物到 data/features/：
    long_history_pct.parquet          全序列（8484 行，供审计与回溯）
    long_history_pct_current.parquet  当前快照长表（code × feature，
                                      到期日回退已在此处一次性应用）
- 幂等：输入 SHA256 签名未变则跳过重写，二跑零漂移。

为什么要这个脚本（批3 接线的全部价值所在）：
- 短历史 features_history 只有 34 个交易日，04_percentile 的 252 日主窗
  **结构性算不出来**（实测 features_pct_20261224 的 cold_start 760/760、
  sample_days 最大 34、主分位列非空率仅 39.0%）。
- 长历史提供 863~2883 个交易日的真实窗口，使「当前 IV 水平在该标的
  11 年历史上处于什么分位」第一次可算。

不做（边界，逐条对应 data/long_history/README.md §四）：
- 不写 long_history/ 下任何文件（只读资产，state 落在 data/features/）；
- 不改 iv_history_rules.json（判据 sealed，hash dd32dea4…）；
- 不把分位喂进 common/option_direction 的投票链（gate=enabled:false 期间
  本产物只是观测层，接入判定须用户另行批准）；
- 不进 run_backfill.SCRIPT_ORDER（长历史是冻结快照，与补跑日期无关）；
- 不与短历史 features_pct_* 做任何拼接/合并（口径已实测证伪，见
  工作区/批3长历史接线_方案定稿_20261225.md 第二节）。

★命名 04b_ 会被 run_all.discover_scripts 的 glob "[0-9][0-9]*_*.py"
  自动纳入日链，故本脚本必须吃下 --date 参数并幂等秒退。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

SCRIPT_VERSION = "0.1.0"

# ---- 10 个水平值列（照抄 iv_term_long_by_code.parquet，不改名不派生）----
LH_LEVELS: List[str] = [
    "iv_near_atm",        # 近月 ATM 隐含波动率
    "iv_far_atm",         # 远月 ATM 隐含波动率
    "iv_mid_atm",         # 中间月 ATM 隐含波动率
    "iv_term_spread",     # 期限利差 = iv_far_atm - iv_near_atm（rules:35 实测确认）
    "iv_hv_ratio_near",   # 近月 IV / 20 日已实现波动率
    "iv_near_skew",       # 近月偏度
    "iv_far_skew",        # 远月偏度
    "rr25_near",          # 近月 25 delta 风险逆转
    "rr25_far",           # 远月 25 delta 风险逆转
    "rr_term",            # 风险逆转期限差
]

# 长窗档位。252 = 与 04 的 MAIN_WINDOW 同长度但样本充足；
# 504 ≈ 两年；all = 全历史扩张窗（该标的自上市以来）。
LH_WINDOWS: List[int] = [252, 504]
LH_MIN_SAMPLE = 60          # 与 04 的 MIN_SAMPLE 同语义：不足则标 cold_start
LH_MIN_VALID = 10           # 与 04 的 _pct_of 硬门槛一致

INPUT_REL = ("features", "iv_term_long_by_code.parquet")
RULES_REL = ("config", "iv_history_rules.json")

OUT_FULL_NAME = "long_history_pct.parquet"
OUT_CURRENT_NAME = "long_history_pct_current.parquet"
STATE_NAME = "long_history_pct_state.json"

# ============ MODULE_INFO（update_map.py 读取，勿删）============
MODULE_INFO = {
    "name": "04b_long_history_percentile.py",
    "version": SCRIPT_VERSION,
    "inputs": [
        "data/long_history/features/iv_term_long_by_code.parquet",
        "data/long_history/config/iv_history_rules.json",
    ],
    "outputs": [
        "data/features/long_history_pct.parquet",
        "data/features/long_history_pct_current.parquet",
        "data/features/long_history_pct_state.json",
    ],
    "key_functions": [
        "compute_for_code", "_rolling_pct", "_pct_of",
        "build_current", "resolve_asof", "run",
    ],
    "known_pitfalls": [
        "长历史是**冻结快照**：末日 20261223 落后于日链 data_date，"
        "且无重建脚本在位。current 快照按 (code, feature) 各自回退到最近"
        "非 NaN 日，不同特征的 asof_date 可能不同，不可当成同一天读",
        "near 桶在到期日附近会缺失/失真（临期 IV 飙升，510050 实测 "
        "0.191→0.473），故 asof 回退是必需步骤而非可选优化",
        "分位列后缀 _lpct_* 与短历史 04 的 _pct_* 严格区分：两者口径已实测"
        "证伪不可互换（iv_term_spread vs term_near_far 相关仅 -0.4679、"
        "iv_near_atm vs atm_iv 系统偏 +0.02095），禁止互相替代或混用",
        "本产物**不进** common/option_direction 投票链、**不写入** "
        "run_backfill.SCRIPT_ORDER；rules gate=enabled:false 期间只作观测层",
        "by_code 表已无哨兵污染（IV 列 ≥2.999 计数 0、非有限值 0），故按原值"
        "读入不裁剪；iv_hv_ratio_near 有 69 个 ≥2.999 但它是比值列"
        "（max 7.1721、p99 2.9355），属合法取值，哨兵阈值不适用。"
        "README §二 的哨兵警告针对的是 iv_history_contracts.parquet 的 iv_bs",
        "恒 exit 0：输入缺失或异常都只披露不阻断日链，异常摘要写入 state 的 "
        "last_error 供事后审计",
        "幂等签名含 SCRIPT_VERSION + 窗口常量 + data_date + 两个输入文件的"
        " SHA256，任一变化即重算；未变则跳过写盘，保证二跑零漂移",
        "lvalid_* 列是该窗口内**非空值个数**，不等于窗口长度（长历史里 "
        "near 桶有 4.9~5.6% 的天然 NaN）；判读分位可信度须看它而非 "
        "lh_sample_days",
    ],
}
# ================================================================


def _pct_of(values: np.ndarray, current: float) -> float:
    """历史分位（与 04_percentile._pct_of 逐字同式，保证两套分位算法同源）。

    至少 LH_MIN_VALID(=10) 个有效值才返回，否则 NaN；
    current 本身为 NaN 时同样返回 NaN（不返回 0 分位）。
    """
    valid = values[~np.isnan(values)]
    if len(valid) < LH_MIN_VALID or np.isnan(current):
        return np.nan
    return float((valid < current).mean() * 100.0)


def _rolling_pct(vals: np.ndarray, window: Optional[int]) -> Tuple[np.ndarray, np.ndarray]:
    """PIT 滚动分位。window=None 表示全历史扩张窗。

    与 04_percentile.compute_for_code 同式：start = max(0, i - w + 1)，
    取 vals[start : i+1]（含当日、不含未来）交给 _pct_of。

    返回 (分位序列, 每点窗口内有效样本数)。
    """
    n = len(vals)
    out = np.full(n, np.nan)
    nvalid = np.zeros(n, dtype=np.int64)
    for i in range(n):
        start = 0 if window is None else max(0, i - window + 1)
        seg = vals[start:i + 1]
        nvalid[i] = int(seg.size - np.count_nonzero(np.isnan(seg)))
        out[i] = _pct_of(seg, vals[i])
    return out, nvalid


def compute_for_code(g: pd.DataFrame) -> pd.DataFrame:
    """单标的全序列长窗分位。输入须已按 date 升序。"""
    g = g.sort_values("date").reset_index(drop=True)
    n = len(g)
    out = pd.DataFrame({
        "date": g["date"].astype(str).values,
        "code": g["code"].astype(str).values,
        "lh_sample_days": np.arange(1, n + 1, dtype=np.int64),
    })

    for feat in LH_LEVELS:
        if feat not in g.columns:
            for w in LH_WINDOWS:
                out[f"{feat}_lpct_{w}"] = np.nan
                out[f"{feat}_lvalid_{w}"] = 0
            out[f"{feat}_lpct_all"] = np.nan
            out[f"{feat}_lvalid_all"] = 0
            continue
        vals = pd.to_numeric(g[feat], errors="coerce").values.astype(float)
        for w in LH_WINDOWS:
            p, nv = _rolling_pct(vals, w)
            out[f"{feat}_lpct_{w}"] = p
            out[f"{feat}_lvalid_{w}"] = nv
        p, nv = _rolling_pct(vals, None)
        out[f"{feat}_lpct_all"] = p
        out[f"{feat}_lvalid_all"] = nv

    out["lh_cold_start"] = out["lh_sample_days"] < LH_MIN_SAMPLE
    return out


def resolve_asof(g: pd.DataFrame, feat: str, idx_ok: List[int]) -> Optional[int]:
    """到期日回退：在 <= data_date 的行里，从后往前找该特征最近一个非 NaN 行号。

    返回行号（相对 g 已排序后的位置），全缺则 None。
    ★这是全系统唯一一处实现该回退的地方；06r 只读本脚本产出的
      current 快照，不自己再算一遍，避免口径复制漂移。
    """
    if feat not in g.columns or not idx_ok:
        return None
    vals = pd.to_numeric(g[feat], errors="coerce").values.astype(float)
    for i in reversed(idx_ok):
        if not np.isnan(vals[i]):
            return int(i)
    return None


def build_current(
    per_code: Dict[str, Tuple[pd.DataFrame, pd.DataFrame]],
    data_date: str,
    rules_meta: Dict,
    generated_at: str,
) -> pd.DataFrame:
    """当前快照长表：一行一个 (code, feature)，回退已应用。

    长表而非宽表的原因：每个特征的 asof_date 可能不同（near 桶到期日缺失），
    宽表无法在单一行里诚实表达「这一格的值是哪天的」。
    """
    rows: List[Dict] = []
    for code in sorted(per_code.keys()):
        pc, g = per_code[code]
        dates = g["date"].astype(str).tolist()
        idx_ok = [i for i, d in enumerate(dates) if d <= data_date]
        lh_last = dates[idx_ok[-1]] if idx_ok else None

        # 快照自身相对 data_date 的日历滞后（冻结快照落后，须如实披露）
        snap_lag_cal = None
        if lh_last:
            try:
                d1 = datetime.strptime(lh_last, "%Y%m%d")
                d2 = datetime.strptime(str(data_date), "%Y%m%d")
                snap_lag_cal = (d2 - d1).days
            except Exception:
                snap_lag_cal = None

        for feat in LH_LEVELS:
            i = resolve_asof(g, feat, idx_ok)
            base = {
                "code": code,
                "feature": feat,
                "data_date": str(data_date),
                "lh_last_date": lh_last,
                "snapshot_lag_cal_days": snap_lag_cal,
                "n_days_le_data_date": len(idx_ok),
                "rules_version": rules_meta.get("version"),
                "rules_file_sha256": rules_meta.get("file_sha256"),
                "rules_registered_hash": rules_meta.get("registered_hash"),
                "gate_enabled": rules_meta.get("gate_enabled"),
                "script_version": SCRIPT_VERSION,
                "generated_at": generated_at,
            }
            if i is None:
                base.update({
                    "asof_date": None,
                    "value": np.nan,
                    "lag_trading_days": None,
                    "lh_sample_days": len(idx_ok),
                    "lh_cold_start": bool(len(idx_ok) < LH_MIN_SAMPLE),
                    "available": False,
                    "unavailable_reason": (
                        "长表无此列" if feat not in g.columns
                        else ("无 <= data_date 的行" if not idx_ok else "该特征在可用区间内全为 NaN")
                    ),
                })
                for w in LH_WINDOWS:
                    base[f"lpct_{w}"] = np.nan
                    base[f"n_valid_{w}"] = 0
                base["lpct_all"] = np.nan
                base["n_valid_all"] = 0
                rows.append(base)
                continue

            vals = pd.to_numeric(g[feat], errors="coerce").values.astype(float)
            base.update({
                "asof_date": dates[i],
                "value": float(vals[i]),
                # 长表内部滞后：asof 之后、仍 <= data_date 的长表交易日数
                "lag_trading_days": int((len(idx_ok) - 1) - i),
                "lh_sample_days": int(i + 1),
                "lh_cold_start": bool((i + 1) < LH_MIN_SAMPLE),
                "available": True,
                "unavailable_reason": None,
            })
            for w in LH_WINDOWS:
                base[f"lpct_{w}"] = _f(pc[f"{feat}_lpct_{w}"].iloc[i])
                base[f"n_valid_{w}"] = int(pc[f"{feat}_lvalid_{w}"].iloc[i])
            base["lpct_all"] = _f(pc[f"{feat}_lpct_all"].iloc[i])
            base["n_valid_all"] = int(pc[f"{feat}_lvalid_all"].iloc[i])
            rows.append(base)

    return pd.DataFrame(rows)


def _f(x) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return np.nan
    return v


# ---- 输入签名 / 状态（幂等跳过）----

def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _input_signature(lh_file: Path, rules_file: Path, data_date: str) -> str:
    h = hashlib.sha256()
    h.update(f"04b|{SCRIPT_VERSION}|".encode("utf-8"))
    h.update(json.dumps(
        {"levels": LH_LEVELS, "windows": LH_WINDOWS,
         "min_sample": LH_MIN_SAMPLE, "min_valid": LH_MIN_VALID},
        ensure_ascii=False, sort_keys=True).encode("utf-8"))
    h.update(f"|date={data_date}|".encode("utf-8"))
    for f in (lh_file, rules_file):
        h.update((f.name + "=").encode("utf-8"))
        h.update((_sha256_file(f) if f.is_file() else "__missing__").encode("utf-8"))
        h.update(b"|")
    return h.hexdigest()


def _read_state(p: Path) -> Dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _load_rules_meta(rules_file: Path) -> Dict:
    """只读判据文件，取版本/hash/gate 用于披露。读不到不阻断（恒 exit 0）。"""
    meta: Dict = {"version": None, "file_sha256": None,
                  "registered_hash": None, "gate_enabled": None}
    try:
        if rules_file.is_file():
            meta["file_sha256"] = _sha256_file(rules_file)
            r = json.loads(rules_file.read_text(encoding="utf-8"))
            meta["version"] = r.get("version")
            meta["registered_hash"] = r.get("registered_hash")
            g = r.get("gate")
            if isinstance(g, dict):
                meta["gate_enabled"] = g.get("enabled")
    except Exception as e:
        meta["read_error"] = f"{type(e).__name__}: {e}"
    return meta


# ---- 目录解析（发布副本运行时相对路径会落到 releases/ 下，须防御）----

def _resolve_dir(given: str, *sub: str) -> Path:
    """把可能是相对路径的目录解析到真实工作区根。

    优先级：原样存在 > OPTION_PROJECT_ROOT/given > PROJECT_ROOT/given。
    run_all 已设 cwd=PROJECT_ROOT 且写入 OPTION_PROJECT_ROOT，正常两者等价；
    这一层是给「从发布副本直接手跑」兜底。
    """
    p = Path(given)
    if p.is_absolute() or (p.joinpath(*sub) if sub else p).exists():
        return p
    for root in (os.environ.get("OPTION_PROJECT_ROOT", "").strip(), None):
        base = Path(root) if root else Path(__file__).resolve().parent.parent
        cand = base / given
        if cand.exists():
            return cand
    return p


def run(features_dir: str, data_date: Optional[str], force: bool = False) -> int:
    """恒返回 0：数据缺失/异常只披露，不阻断日链（README §四.4 red_lines）。"""
    try:
        return _run_inner(features_dir, data_date, force)
    except Exception as e:
        print(f"[错误] 04b 未预期异常（已按红线吞掉，不阻断日链）: {type(e).__name__}: {e}")
        traceback.print_exc()
        try:
            fd = _resolve_dir(features_dir)
            fd.mkdir(parents=True, exist_ok=True)
            st = _read_state(fd / STATE_NAME)
            st["last_error"] = f"{type(e).__name__}: {e}"
            st["last_error_at"] = datetime.now().isoformat(timespec="seconds")
            (fd / STATE_NAME).write_text(
                json.dumps(st, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        except Exception:
            pass
        return 0


def _run_inner(features_dir: str, data_date: Optional[str], force: bool) -> int:
    here = Path(__file__).resolve().parent
    if str(here) not in sys.path:
        sys.path.insert(0, str(here))
    from common.paths import get_long_history_dir
    from atomic_write import atomic_write_parquet, atomic_write_json

    lh_dir = get_long_history_dir()
    lh_file = lh_dir.joinpath(*INPUT_REL)
    rules_file = lh_dir.joinpath(*RULES_REL)
    feat_dir = _resolve_dir(features_dir)

    print(f"[输入] 长历史目录: {lh_dir}")
    if not lh_dir.is_dir():
        print("[降级] 长历史目录不存在，本脚本跳过（只读观测层，不影响日链其余环节）")
        return 0
    if not lh_file.is_file():
        print(f"[降级] 未找到长历史主入口表: {lh_file}，本脚本跳过")
        return 0

    rules_meta = _load_rules_meta(rules_file)
    print(f"[判据] rules version={rules_meta.get('version')} "
          f"gate_enabled={rules_meta.get('gate_enabled')}")
    print(f"[判据] rules_file_sha256={rules_meta.get('file_sha256')}")
    if rules_meta.get("registered_hash"):
        print(f"[判据] registered_hash(文件内字段)={rules_meta.get('registered_hash')}")
    if rules_meta.get("gate_enabled") is not True:
        print("[边界] gate 未启用：本产物只作观测层展示，不进 option_direction 判定链")

    lh = pd.read_parquet(lh_file)
    if lh.empty:
        print("[降级] 长历史主入口表为空，本脚本跳过")
        return 0
    if "date" not in lh.columns or "code" not in lh.columns:
        print(f"[降级] 长表缺 date/code 列（实有 {list(lh.columns)[:6]}…），本脚本跳过")
        return 0

    lh["date"] = lh["date"].astype(str)
    lh["code"] = lh["code"].astype(str)
    lh = lh.sort_values(["code", "date"]).reset_index(drop=True)

    all_dates = sorted(lh["date"].unique().tolist())
    if not data_date:
        data_date = all_dates[-1]
        print(f"[参数] 未传 --date，取长表末日: {data_date}")
    data_date = str(data_date)
    print(f"[输入] 长表 {len(lh)} 行 / {len(all_dates)} 个交易日 "
          f"({all_dates[0]}→{all_dates[-1]}) / {lh['code'].nunique()} 标的")

    # 越界披露：长表里晚于 data_date 的行数（冻结快照正常应为 0）
    n_beyond = int((lh["date"] > data_date).sum())
    if n_beyond:
        print(f"[披露] 长表有 {n_beyond} 行晚于 data_date={data_date}，已按 PIT 排除")

    # ---- 幂等：签名未变则跳过重写（保证二跑零漂移）----
    feat_dir.mkdir(parents=True, exist_ok=True)
    state_path = feat_dir / STATE_NAME
    sig = _input_signature(lh_file, rules_file, data_date)
    prev = _read_state(state_path)
    out_full = feat_dir / OUT_FULL_NAME
    out_cur = feat_dir / OUT_CURRENT_NAME
    if (not force) and prev.get("signature") == sig \
            and out_full.is_file() and out_cur.is_file():
        print(f"[跳过] 输入签名未变（{sig[:16]}…），两份产物保持原样，零漂移")
        prev["skipped_runs"] = int(prev.get("skipped_runs", 0)) + 1
        prev["last_checked_at"] = datetime.now().isoformat(timespec="seconds")
        atomic_write_json(state_path, prev)
        return 0

    generated_at = datetime.now().isoformat(timespec="seconds")
    per_code: Dict[str, Tuple[pd.DataFrame, pd.DataFrame]] = {}
    parts: List[pd.DataFrame] = []
    for code, g in lh.groupby("code", sort=True):
        g = g.sort_values("date").reset_index(drop=True)
        pc = compute_for_code(g)
        per_code[str(code)] = (pc, g)
        parts.append(pc)
    full = pd.concat(parts, ignore_index=True, sort=False)

    cur = build_current(per_code, data_date, rules_meta, generated_at)

    atomic_write_parquet(full, out_full, index=False)
    atomic_write_parquet(cur, out_cur, index=False)
    print(f"[OK] 全序列长窗分位 {len(full)} 行 × {len(full.columns)} 列 -> {out_full}")
    print(f"[OK] 当前快照长表 {len(cur)} 行 -> {out_cur}")

    # ---- 诚实披露：可得性、滞后、分位非空率 ----
    n_av = int(cur["available"].sum())
    print(f"[可得] {n_av}/{len(cur)} 格有值（不可得原因见 unavailable_reason 列）")
    for reason, cnt in cur.loc[~cur["available"], "unavailable_reason"].value_counts().items():
        print(f"       - {reason}: {cnt} 格")

    asof_set = sorted({str(x) for x in cur.loc[cur["available"], "asof_date"].dropna().unique()})
    print(f"[回退] asof_date 取值: {asof_set}（各特征独立回退，非同一天）")
    if len(asof_set) > 1:
        print("[回退] ★出现多个 asof：near 桶到期日缺失所致，展示时须逐格标注日期")

    for w in LH_WINDOWS + ["all"]:
        col = f"lpct_{w}"
        nn = int(cur[col].notna().sum())
        print(f"[分位] {col:<10} 非空 {nn}/{len(cur)}（{nn / max(len(cur), 1) * 100:.1f}%）")

    lag = cur.loc[cur["available"], "lag_trading_days"]
    if len(lag):
        print(f"[滞后] 特征级回退滞后（长表交易日内）: 最大 {int(lag.max())} 日")
    if cur["snapshot_lag_cal_days"].notna().any():
        print(f"[滞后] 快照相对 data_date 的日历滞后: "
              f"{int(cur['snapshot_lag_cal_days'].dropna().max())} 日（冻结快照，无重建脚本在位）")

    state = {
        "signature": sig,
        "script_version": SCRIPT_VERSION,
        "data_date": data_date,
        "generated_at": generated_at,
        "last_checked_at": generated_at,
        "skipped_runs": 0,
        "rows_full": int(len(full)),
        "cols_full": int(len(full.columns)),
        "rows_current": int(len(cur)),
        "n_available": n_av,
        "asof_dates": asof_set,
        "n_beyond_data_date": n_beyond,
        "lh_rows": int(len(lh)),
        "lh_trading_days": len(all_dates),
        "lh_range": [all_dates[0], all_dates[-1]],
        "lh_codes": sorted(lh["code"].unique().tolist()),
        "rules_version": rules_meta.get("version"),
        "rules_file_sha256": rules_meta.get("file_sha256"),
        "rules_registered_hash": rules_meta.get("registered_hash"),
        "gate_enabled": rules_meta.get("gate_enabled"),
        "long_history_dir": str(lh_dir),
        "outputs": [str(out_full), str(out_cur)],
        "last_error": None,
    }
    atomic_write_json(state_path, state)
    print(f"[状态] 签名 {sig[:16]}… 已记账 -> {state_path}")
    print("[边界] 未写入 long_history/ 任何文件；未改判据；未接入判定链")
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="长历史（11 年）IV 水平值的长窗历史分位，只读观测层")
    parser.add_argument("--date", required=False, default=None,
                        help="数据日 YYYYMMDD；省略则取长表末日。"
                             "run_all 会传，必须能吃下")
    parser.add_argument("--features-dir", default="data/features",
                        help="产物输出目录（与 04 同目录，便于对照）")
    parser.add_argument("--force", action="store_true",
                        help="忽略幂等签名强制重算")
    args = parser.parse_args()
    sys.exit(run(args.features_dir, args.date, args.force))


if __name__ == "__main__":
    main()
