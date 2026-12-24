"""04_percentile.py

职责：
- 读 data/features/features_history.parquet；
- 对每个 code 算：
  1) 5个变化率/持续性字段（距墙变化、GEX变化、量比趋势、动量衰减、贴墙次数）；
  2) 每个特征的历史分位（含当天，不含未来）；
- 输出 features_pct_{date}.parquet；
- 数据不足 60 天时标 cold_start=true。

不做：
- 不出信号；
- 不改历史库。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List

import numpy as np
import pandas as pd

SCRIPT_VERSION = "0.2.9"

PCT_FEATURES = ['atm_iv', 'hv', 'iv_hv_ratio', 'pcr_oi', 'gex_std', 'dist_put_pct', 'dist_call_pct', 'skew_near', 'term_near_far', 'chg', 'ret5', 'ret20', 'ret60', 'volratio', 'turnover', 'mainnet', 'ma5dist', 'amount', 'share_chg_5d',
                # v0.2.6: 两融进分位。此前两融只在 05b 当二元否决开关
                # （绝对阈值 0.60），从未有历史分位——无法回答「当前去杠杆
                # 速度在该标的历史上算不算极端」。列由 03 v0.4.3 注入历史长表；
                # 列不存在时 compute_for_code 自动置 NaN，不影响既有特征。
                'margin_deleverage_5d',
                # 接线1（03 v0.4.13）：成交量PCR进分位。仅观测，不进信号判定；
                # 历史无此列时 compute_for_code 自动置 NaN，不影响既有特征。
                'near_pcr_vol', 'far_pcr_vol', 'pcr_vol', 'proxy_pcr_vol']

# v0.2.3: 窗口与门槛改为从 settings.json 读取（此前硬编码，改配置不生效）。
# 用严格加载：配置损坏时抛错退出，不静默回退默认值。
WINDOWS = [60, 120, 252]
MAIN_WINDOW = 252
MIN_SAMPLE = 60


def _load_thresholds(strict: bool = False) -> None:
    """从配置读取窗口与门槛。

    strict=False 用于模块顶层导入（update_map.py 会 exec 顶层，
    不应因坏配置导致架构文档生成失败）；
    strict=True 在 run() 入口调用，配置损坏则抛错阻断业务运行。
    """
    global WINDOWS, MAIN_WINDOW, MIN_SAMPLE
    _here = str(Path(__file__).resolve().parent)
    if _here not in sys.path:
        sys.path.insert(0, _here)
    from common.config import load_settings, load_settings_strict, get_threshold
    s = load_settings_strict() if strict else load_settings()
    WINDOWS = list(get_threshold(s, "windows", WINDOWS))
    MAIN_WINDOW = int(get_threshold(s, "main_window", MAIN_WINDOW))
    MIN_SAMPLE = int(get_threshold(s, "min_sample", MIN_SAMPLE))


_load_thresholds()
# ============ MODULE_INFO（update_map.py 读取，勿删）============
MODULE_INFO = {
    "name": "04_percentile.py",
    "version": SCRIPT_VERSION,
    "inputs": ["data/features/features_history.parquet"],
    "outputs": ["data/features/features_pct_{date}.parquet"],
    "key_functions": ["compute_for_code", "compute_derived", "_pct_of", "share_signal_of"],
    "known_pitfalls": [
        "v0.2.5: volratio_trend 分母改为 shift(1).rolling(5)（前5日不含今日）；历史值口径变更须重跑，原含今日会低估放量约10%",
        "v0.2.4: share_signal_of 是唯一判定入口，05b 与 07 必须 import 复用，不得再复制（曾三处各存一份）",
        "v0.2.4: 价格持平(ret5==0)且份额显著变动时判横盘吸筹/横盘派发，不再落空成无显著信号",
        "首日所有变化率全NaN是正常，第2天volratio_trend有值，第6天diff(5)有值",
        "分位窗口252，另有60/120辅助，MIN_SAMPLE=60标cold_start",
        "_pct_of要求至少10个有效值才返回，否则NaN；"
        "current 本身为 NaN 时同样返回 NaN（不返回 0 分位）；"
        "有效值里 NaN 先剔除再比较，故分位样本量=非空历史值数，"
        "不等于历史天数（冷启动期两者差异大，勿混用）",
        "v0.2.1: share_chg_5d 进 PCT_FEATURES；share_signal 四象限阈值 |share_chg_5d|<3% 记噪声",
        "v0.2.1: share 原始值来自 03，04 只算变化率和信号，不回写 features_history",
        "v0.2.9(接线1): PCT_FEATURES 追加 near_pcr_vol/far_pcr_vol/pcr_vol/proxy_pcr_vol"
        "（03 v0.4.13 产出的成交量PCR）；仅观测分位，不进信号判定；"
        "历史无此列自动置NaN；分位样本量同样受 _pct_of 至少10个有效值约束",
    ],
}
# ================================================================

def _pct_of(values: np.ndarray, current: float) -> float:
    valid = values[~np.isnan(values)]
    if len(valid) < 10 or np.isnan(current):
        return np.nan
    return float((valid < current).mean() * 100.0)


def _num(g: pd.DataFrame, col: str) -> pd.Series:
    if col not in g.columns:
        return pd.Series(np.nan, index=g.index, dtype=float)
    return pd.to_numeric(g[col], errors="coerce")


SHARE_NOISE_THRESHOLD = 0.03


def share_signal_of(row) -> str:
    """份额四象限信号（唯一判定入口，05b 复用本函数）。

    v0.2.4 修复：原实现四个分支全部要求 ret5>0 或 ret5<0，
    ret5==0 时一个都不命中、直落"无显著信号"，
    把 +9.3% 这种远超噪声阈值的申购显示成了噪声（159516 实例）。

    现按"价格方向 × 份额方向"判定，价格持平单独成一类：
    - 价格持平 + 份额显著增 → 横盘吸筹
    - 价格持平 + 份额显著减 → 横盘派发
    噪声阈值 |share_chg_5d| < 3% 不变。
    """
    r5v = row.get("ret5")
    sc = row.get("share_chg_5d")
    if pd.isna(r5v) or pd.isna(sc):
        return "无份额数据"
    if abs(sc) < SHARE_NOISE_THRESHOLD:
        return "无显著信号"
    if r5v < 0 and sc > 0:
        return "逆势申购"
    if r5v > 0 and sc < 0:
        return "获利赎回"
    if r5v > 0 and sc > 0:
        return "顺势加仓"
    if r5v < 0 and sc < 0:
        return "顺势减仓"
    if r5v == 0 and sc > 0:
        return "横盘吸筹"
    if r5v == 0 and sc < 0:
        return "横盘派发"
    return "无显著信号"


def compute_derived(g: pd.DataFrame) -> pd.DataFrame:
    """变化率/持续性字段。需要按 date 升序。
    第一天所有结果都是 NaN，这是正确行为。
    v0.2.1：新增份额变化率（1/5/20日）+ 份额四象限信号。
    """
    g = g.sort_values("date").reset_index(drop=True)
    out = g.copy()

    # 1) 距墙变化（5日）
    dp = _num(g, "dist_put_pct")
    dc = _num(g, "dist_call_pct")
    out["dist_put_chg_5d"] = dp.diff(5)
    out["dist_call_chg_5d"] = dc.diff(5)

    # 2) GEX_std 变化（5日）
    gex = _num(g, "gex_std")
    out["gex_std_chg_5d"] = gex.diff(5)

    # 3) 量比趋势：今日量比 / 前5日均量比（不含今日）
    # v0.2.5 口径修正：原 rolling(5) 含当前点，分母被今日自身拉高，
    # 系统性低估放量幅度（588000 实测 1.4119 → 应为 1.5706，低估 10.1%）。
    # 改为 shift(1) 后再 rolling，分母只用今日之前的 5 个交易日。
    vr = _num(g, "volratio")
    ma5_prev = vr.shift(1).rolling(5, min_periods=2).mean()
    out["volratio_trend"] = vr / ma5_prev.replace(0, np.nan)

    # 4) 动量衰减：5日涨幅 - 20日涨幅/4
    r5 = _num(g, "ret5")
    r20 = _num(g, "ret20")
    out["momentum_decay"] = r5 - r20 / 4.0

    # 5) 贴墙次数：距最近墙 <1% 的天数
    state = g["wall_state"].astype(str) if "wall_state" in g.columns else pd.Series("", index=g.index)
    abs_dp = dp.abs()
    abs_dc = dc.abs()
    nearest = pd.concat([abs_dp, abs_dc], axis=1).min(axis=1)
    out["dist_nearest_wall_pct"] = nearest
    flag = (nearest < 1.0).fillna(False).astype(int)
    flag = flag.where(state == "钉区间", 0)
    out["near_wall_flag"] = flag
    out["wall_test_count_5d"] = flag.rolling(5, min_periods=1).sum().astype(int)
    out["wall_test_count_20d"] = flag.rolling(20, min_periods=1).sum().astype(int)

    # 6) 份额变化率（v0.2.1）
    def _pct_chg(s, n):
        prev = s.shift(n)
        v = s / prev - 1
        return v.replace([np.inf, -np.inf], np.nan)

    share = _num(g, "share")
    out["share_chg_1d"] = _pct_chg(share, 1)
    out["share_chg_5d"] = _pct_chg(share, 5)
    out["share_chg_20d"] = _pct_chg(share, 20)

    # 7) 份额四象限信号（v0.2.1，v0.2.4 修边界）
    # 价格用 ret5，份额用 share_chg_5d；|share_chg_5d|<3% 记噪声
    def _share_signal(row):
        """兼容外壳：保留原函数名，实际判定统一走 share_signal_of。

        不再在此处复制判定逻辑——05b 也 import 同一入口，
        避免两处各存一份导致口径漂移。
        """
        return share_signal_of(row)

    out["share_signal"] = out.apply(_share_signal, axis=1)

    return out


def compute_for_code(g: pd.DataFrame) -> pd.DataFrame:
    g = g.sort_values("date").reset_index(drop=True)
    out = compute_derived(g)

    for feat in PCT_FEATURES:
        if feat not in g.columns:
            out[f"{feat}_pct"] = np.nan
            for w in WINDOWS:
                out[f"{feat}_pct_{w}"] = np.nan
            continue

        vals = pd.to_numeric(g[feat], errors="coerce").values
        pcts = np.full(len(vals), np.nan)
        for i in range(len(vals)):
            start = max(0, i - MAIN_WINDOW + 1)
            pcts[i] = _pct_of(vals[start:i + 1], vals[i])
        out[f"{feat}_pct"] = pcts

        for w in WINDOWS:
            wp = np.full(len(vals), np.nan)
            for i in range(len(vals)):
                start = max(0, i - w + 1)
                wp[i] = _pct_of(vals[start:i + 1], vals[i])
            out[f"{feat}_pct_{w}"] = wp

    sample_days = np.arange(1, len(g) + 1)
    out["sample_days"] = sample_days
    out["cold_start"] = sample_days < MIN_SAMPLE
    return out


def run(features_dir: str, data_date: str) -> int:
    # v0.2.3: 业务入口严格校验配置，坏 JSON 直接抛错而非静默用默认值
    _load_thresholds(strict=True)
    feat_path = Path(features_dir)
    history_file = feat_path / "features_history.parquet"
    if not history_file.exists():
        print(f"[错误] 未找到历史特征库: {history_file}，先跑 03")
        return 1

    hist = pd.read_parquet(history_file)
    if hist.empty:
        print("[错误] 历史特征库为空")
        return 1

    print(f"[输入] 历史特征 {len(hist)} 行 / {hist['date'].nunique()} 个交易日")

    parts: List[pd.DataFrame] = []
    for code, g in hist.groupby("code"):
        parts.append(compute_for_code(g))
    out = pd.concat(parts, ignore_index=True, sort=False)

    today = out[out["date"] == data_date].copy()
    if today.empty:
        print(f"[警告] 历史库中没有日期 {data_date}，仍输出全量分位表")
    else:
        print(f"[OK] {data_date} 当天 {len(today)} 行")

    out_file = feat_path / f"features_pct_{data_date}.parquet"
    # v0.2.2: 原子写
    from atomic_write import atomic_write_parquet
    atomic_write_parquet(out, out_file, index=False)
    print(f"[OK] 分位+变化率表 -> {out_file}")

    if not today.empty:
        n_total = len(today)
        n_cold = int(today["cold_start"].sum())
        print(f"[分位] 当天 cold_start: {n_cold}/{n_total}")
        if n_cold == n_total:
            print("[提示] 全部冷启动，分位不可信，只作观察")
        sample_max = int(today["sample_days"].max())
        print(f"[分位] 最大样本天数: {sample_max}")

        # 变化率可用性检查
        for col, label in [
            ("dist_put_chg_5d", "距PutWall变化"),
            ("gex_std_chg_5d", "GEX变化"),
            ("volratio_trend", "量比趋势"),
            ("momentum_decay", "动量衰减"),
            ("wall_test_count_5d", "贴墙次数5日"),
        ]:
            if col in today.columns:
                n_ok = int(today[col].notna().sum())
                print(f"[变化率] {label}: {n_ok}/{n_total} 有值")

    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", required=True)
    parser.add_argument("--features-dir", default="data/features")
    args = parser.parse_args()
    sys.exit(run(args.features_dir, args.date))


if __name__ == "__main__":
    main()
