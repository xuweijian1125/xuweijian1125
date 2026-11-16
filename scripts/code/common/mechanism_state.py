"""mechanism_state.py — 机制状态层（规则版，阶段一）

融入现有体系，不新建独立管线：
- 由 05b_structure_validation.compute_structure_labels 调用；
- 结果作为 mech_* 列并入既有 structure_{date}.parquet，不新建目录；
- 日报由既有 structure_map 通路展示，不新增区段。

设计边界（与用户定稿方案一致）：
1. 本模块只做**规则状态层**，不含 Hamilton filter、不含 SVAR。
   那两层需 120/180+ 交易日样本，当前 6 天，属阶段二/三。
2. 不做自然冲击 vs 机制冲击的因果分解，不输出"自然占比"。
   规则层只回答"当前结构偏牵制还是偏放大"，不回答成因占比。
3. 缺失变量一律 NaN + 在 missing 列表登记，**禁止填 0 伪造**。
4. 状态计数按**完整状态清单** reindex(fill_value=0)，
   否则从未出现的状态会被 value_counts 漏掉（实测踩过）。

字段命名统一 mech_ 前缀，已核实四张现有表均无该前缀，无撞名。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

MODULE_INFO = {
    "name": "common/mechanism_state.py",
    "version": "0.1.2",
    "purpose": "机制状态规则层：把 Gamma/墙位/赎回/流动性合成放大器与缓冲器评分",
    "inputs": ["05b 传入的 features_ext 当日行（含 proxy_*/gex_*/share_chg_*/liquid_ratio）"],
    "outputs": ["mech_* 列，并入 structure_{date}.parquet"],
    "key_functions": ["compute_mechanism_state", "regime_counts", "MECH_COLUMNS"],
    "preserved_features": [
        "不改 00-07 任何现有列与判定",
        "mech_ 前缀独立，与现有列零撞名",
        "缺失变量 NaN + missing 登记，不填 0",
    ],
    "known_pitfalls": [
        "本模块是规则层，不得据其输出声称已做因果分解或自然冲击占比",
        "mech_leverage_pressure 恒 NaN：真正的强平判据(维持担保比例)自2023-02-20停止披露；"
        "两融去杠杆是替代观测量，走 mech_deleverage_pressure，不得填进本字段冒名",
        "v0.1.2: buffer 只由 gamma+wall 决定、不看资金面，实测21.4%两融样本出现"
        "'牵制高分+余额5日大跌'(515220跌31.9%仍判buffer)；故加资金面否决，"
        "去杠杆压力>=0.60 时 buffer 降级为 contested，评分公式不变只改标签",
        "v0.1.2: contested 必须登记进 MECH_REGIMES，否则 regime_counts 的 reindex "
        "漏掉该状态，阶段三准入会按不完整状态集判定",
        "v0.1.2: 杠杆水位比分母 share(亿份)×1e8×close 是估算流通市值，"
        "份额单位由比值区间反推确认(5只标的1.7%~4.2%)，非交易所口径，只作参考不进评分",
        "mech_homogeneity 需 60 日滚动相关 + 250 日分位 = 309 个交易日，早期恒 NaN",
        "regime_counts 必须 reindex 完整状态清单，否则缺席状态被漏判",
        "状态计数门槛按最稀有状态观测数判定，不是按总天数（sample_days 不等价）",
        "v0.1.1 实测缺陷: proxy_wall_score 只对行业ETF(B区)计算，宽基(A区)恒NaN；"
        "_wall_score 必须回退读 near_wall_state，否则破PutWall信息不进评分，"
        "会算出'已破位却牵制1.00'的反向结论",
        "v0.1.1: _weighted 剔除缺失分量后重新归一，会让剩余单一分量决定满分；"
        "故新增 mech_buffer_coverage 记录权重覆盖率，<1 时状态标 partial_buffer_coverage",
    ],
}

# 完整状态清单：顺序固定，供 reindex 用。
# v0.1.2 新增 contested：期权结构偏牵制但杠杆资金在撤离，两股力量相反。
# 必须登记进清单，否则 regime_counts 的 reindex 会漏掉该状态，
# 阶段三准入门槛就会按不完整的状态集判定。
MECH_REGIMES = ["buffer", "amplify", "resonance", "contested"]

# 本模块产出的列（供 05b 合并、供技术档案登记）
MECH_COLUMNS = [
    "mech_gamma_regime",
    "mech_wall_score",
    "mech_redemption_pressure",
    "mech_liquidity_stress",
    "mech_deleverage_pressure",
    "mech_margin_level_ratio",
    "mech_leverage_pressure",
    "mech_homogeneity",
    "mech_amplifier_score",
    "mech_buffer_score",
    "mech_regime_label",
    "mech_buffer_coverage",
    "mech_state_missing",
    "mech_state_status",
]

# 默认权重与阈值。可被 settings.json 的 mechanism 段覆盖。
DEFAULT_CONFIG: Dict[str, Any] = {
    "enabled": True,
    # 放大器/缓冲器合成权重（和不必为1，内部归一）
    # v0.1.2: 新增 deleverage 通道（两融余额5日变化）。
    # 权重从 redemption/liquidity 各让出一部分，gamma/wall 不动，
    # 保证期权结构仍是主导项（合计 0.60）。
    "amplifier_weights": {
        "gamma": 0.35,
        "wall": 0.25,
        "redemption": 0.20,
        "liquidity": 0.10,
        "deleverage": 0.10,
    },
    "buffer_weights": {
        "gamma": 0.60,
        "wall": 0.40,
    },
    # 状态判定阈值
    "amplify_threshold": 0.60,
    "buffer_threshold": 0.60,
    "resonance_min_channels": 2,
    # v0.1.2: 去杠杆压力达此值时否决 buffer 标签（改判 contested）
    "deleverage_veto": 0.60,
    # 同质化：相对分位而非绝对值（5个宽基基线相关本就高）
    "homogeneity_roll_window": 60,
    "homogeneity_pct_window": 250,
    "homogeneity_high_quantile": 0.80,
    "homogeneity_codes": ["510300", "510050", "510500", "159915", "588000"],
    # 阶段三准入门槛（本模块只登记，不估 VAR）
    "min_obs_per_regime": 60,
}


def _num(v) -> float:
    try:
        f = float(v)
        return f if not np.isnan(f) else np.nan
    except Exception:
        return np.nan


def _clip01(v: float) -> float:
    if pd.isna(v):
        return np.nan
    return float(min(max(v, 0.0), 1.0))


def _gamma_regime(row: Dict[str, Any]) -> float:
    """Gamma 环境 → [0,1]，1=放大（负Gamma），0=牵制（正Gamma）。

    只取符号与墙位，不做强度加权——与现有 proxy_gamma_score 的
    "只取符号"设计保持一致（见 03 known_pitfalls）。
    """
    g = _num(row.get("proxy_gamma_score"))
    if pd.isna(g):
        g = _num(row.get("near_gex"))
        if pd.isna(g):
            return np.nan
        g = 1.0 if g > 0 else (-1.0 if g < 0 else 0.0)
    # proxy_gamma_score: +1=正Gamma压波动, -1=负Gamma放大
    return _clip01((1.0 - g) / 2.0)


def _wall_score(row: Dict[str, Any]) -> float:
    """墙位状态 → [0,1]，1=下方破位（放大），0=钉区间（牵制）。

    v0.1.1 修复（实测缺陷）：
    原实现只读 proxy_wall_score，但该列**只对行业ETF（B区）计算**，
    宽基（A区，has_option=1）自己不走代理逻辑 → 该列恒 NaN。
    于是 _weighted 剔除 wall 分量后重新归一，buffer 只剩 gamma，
    算出"牵制 1.00"——而 159915/510300 当时明明"已破PutWall"。
    破位信息完全没进评分，方向说反。

    现按优先级回退：
      1) proxy_wall_score（行业ETF的加权代理值）
      2) near_wall_state（标的自身墙态，宽基有这列）
      3) wall_state（旧列名兜底）
    都拿不到才返回 NaN。
    """
    w = _num(row.get("proxy_wall_score"))
    if pd.notna(w):
        # proxy_wall_score 为负=偏下方破位；归一到 [0,1]
        return _clip01((1.0 - w) / 2.0)

    # 回退：用标的自身墙态。破PutWall=放大倾向，破CallWall=上行突破。
    state = row.get("near_wall_state")
    if state is None or (isinstance(state, float) and pd.isna(state)):
        state = row.get("wall_state")
    s = str(state or "").strip()
    if s in ("破PutWall",):
        return 1.0
    if s in ("钉区间",):
        return 0.0
    if s in ("破CallWall",):
        # 上方突破：不是下方失守，但也脱离箱体，给中性偏高
        return 0.5
    return np.nan


def _redemption_pressure(row: Dict[str, Any]) -> float:
    """赎回压力 → [0,1]。份额显著减少 + 价格下跌 → 压力高。

    输入 share_chg_5d 由 05b 的 _enrich_with_changes 从 history 自算，
    与 04/07 同口径（已实测零误差）。
    """
    sc = _num(row.get("share_chg_5d"))
    if pd.isna(sc):
        return np.nan
    r5 = _num(row.get("ret5"))
    # 份额流出幅度：-10% 视为满压
    out = _clip01(-sc / 0.10)
    if pd.isna(out):
        return np.nan
    # 价格同向下跌时压力放大（赎回与下跌互相强化）
    if pd.notna(r5) and r5 < 0:
        out = _clip01(out * 1.2)
    return out


def _liquidity_stress(row: Dict[str, Any]) -> float:
    """流动性压力 → [0,1]。用现有 liquid_ratio，越低越紧。"""
    lr = _num(row.get("liquid_ratio"))
    if pd.isna(lr):
        return np.nan
    return _clip01(1.0 - lr)


def _deleverage_pressure(row: Dict[str, Any]) -> float:
    """去杠杆速度 → [0,1]。融资余额5日跌幅越大，压力越高。

    v0.1.2 新增，数据源为沪深交易所两融明细（fetch_margin.py 下载）。

    命名边界：这是**去杠杆速度**，不是强平压力。
    融资偿还额里混了主动还款，无法分离被动强平；
    真正的强平判据（维持担保比例）自 2023-02-20 起停止披露。
    故 mech_leverage_pressure 仍恒 NaN，本字段是替代观测量。

    口径：-15% 视为满压（实测 510500/588000 在 11-13 达 -14.5%，
    属历史上罕见的快速去杠杆，故 -15% 作为满压刻度合理）。
    余额上升（加杠杆）→ 压力 0，不产生负值。
    """
    d5 = _num(row.get("margin_deleverage_5d"))
    if pd.isna(d5):
        return np.nan
    return _clip01(-d5 / 0.15)


def _margin_level_ratio(row: Dict[str, Any]) -> float:
    """融资余额 / 估算流通市值，原样透传（不是压力评分）。

    分母 = share(亿份) × 1e8 × close。份额单位经区间反推确认为亿份
    （5 只标的比值落在 1.7%~4.2%，另两种量纲假设偏离 4~8 个数量级）。
    这是**估算**流通市值，非交易所口径，故只作水位参考，不进评分。
    """
    return _num(row.get("margin_level_ratio"))


def _weighted(parts: Dict[str, float], weights: Dict[str, float]) -> float:
    """按可用分量加权；缺失分量剔除后重新归一，不填 0。

    全部分量缺失 → 返回 NaN（不返回 0，避免伪造"无压力"）。
    """
    num = 0.0
    den = 0.0
    for k, w in weights.items():
        v = parts.get(k, np.nan)
        if pd.isna(v) or w <= 0:
            continue
        num += float(v) * float(w)
        den += float(w)
    if den <= 0:
        return np.nan
    return _clip01(num / den)


def compute_mechanism_state(row: Dict[str, Any],
                            config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """对单个标的算机制状态。返回 mech_* 字典，供并入 structure 行。

    row 需含：proxy_gamma_score / proxy_wall_score / near_gex /
              share_chg_5d / ret5 / liquid_ratio
    """
    cfg = dict(DEFAULT_CONFIG)
    if config:
        cfg.update(config)

    if not cfg.get("enabled", True):
        out = {c: np.nan for c in MECH_COLUMNS}
        out["mech_state_status"] = "disabled"
        out["mech_state_missing"] = ""
        out["mech_regime_label"] = ""
        return out

    gamma = _gamma_regime(row)
    wall = _wall_score(row)
    redem = _redemption_pressure(row)
    liq = _liquidity_stress(row)
    delev = _deleverage_pressure(row)
    mlev = _num(row.get("margin_level_ratio"))

    missing: List[str] = []
    # 真正的"强平压力"仍无数据源：维持担保比例自 2023-02-20 停止披露。
    # 去杠杆速度是**替代观测量**，走 mech_deleverage_pressure，
    # 不得填进本字段冒名——两者不是一回事。
    leverage = np.nan
    missing.append("mech_leverage_pressure")
    # 需 309 个交易日（60滚动+250分位-1），阶段一恒缺失
    homog = np.nan
    missing.append("mech_homogeneity")

    for name, v in [("mech_gamma_regime", gamma), ("mech_wall_score", wall),
                    ("mech_redemption_pressure", redem),
                    ("mech_liquidity_stress", liq),
                    ("mech_deleverage_pressure", delev)]:
        if pd.isna(v):
            missing.append(name)

    amp = _weighted(
        {"gamma": gamma, "wall": wall, "redemption": redem,
         "liquidity": liq, "deleverage": delev},
        cfg["amplifier_weights"])
    buf = _weighted({"gamma": gamma, "wall": wall}, cfg["buffer_weights"])
    # buffer 是"牵制"，与 gamma/wall 的放大方向相反
    buf = _clip01(1.0 - buf) if pd.notna(buf) else np.nan

    # v0.1.1: 记录 buffer 评分的权重覆盖率。
    # 缺失分量被剔除后重新归一，会让剩余单一分量决定满分——
    # 例如 wall 缺失时 buffer 只由 gamma 决定，正Gamma 即得 1.00。
    # 覆盖率低于 1 说明该评分不是完整口径，读报告时须打折。
    _bw = cfg["buffer_weights"]
    _avail = sum(float(w) for k, w in _bw.items()
                 if pd.notna({"gamma": gamma, "wall": wall}.get(k, np.nan)) and w > 0)
    _total = sum(float(w) for w in _bw.values() if w > 0)
    buf_cov = _clip01(_avail / _total) if _total > 0 else np.nan

    label, status = _regime_label(amp, buf, gamma, wall, redem, liq, cfg, delev)
    # 覆盖率不足时降级状态说明，避免"牵制1.00"被当完整结论
    if status == "ok" and pd.notna(buf_cov) and buf_cov < 1.0:
        status = f"partial_buffer_coverage_{buf_cov:.2f}"

    return {
        "mech_gamma_regime": gamma,
        "mech_wall_score": wall,
        "mech_redemption_pressure": redem,
        "mech_liquidity_stress": liq,
        "mech_deleverage_pressure": delev,
        "mech_margin_level_ratio": mlev,
        "mech_leverage_pressure": leverage,
        "mech_homogeneity": homog,
        "mech_amplifier_score": amp,
        "mech_buffer_score": buf,
        "mech_regime_label": label,
        "mech_buffer_coverage": buf_cov,
        "mech_state_missing": ";".join(missing),
        "mech_state_status": status,
    }


def _regime_label(amp, buf, gamma, wall, redem, liq, cfg,
                  delev=np.nan) -> tuple[str, str]:
    """规则状态标签。不做因果归因，只描述当前结构偏向。

    v0.1.2: 去杠杆通道纳入共振计数。delev 默认 NaN 以兼容旧调用。
    """
    if pd.isna(amp) and pd.isna(buf):
        return "unknown", "insufficient_inputs"

    n_active = sum(1 for v in (gamma, wall, redem, liq, delev)
                   if pd.notna(v) and v >= 0.6)
    amp_hi = pd.notna(amp) and amp >= cfg["amplify_threshold"]
    buf_hi = pd.notna(buf) and buf >= cfg["buffer_threshold"]

    if amp_hi and n_active >= cfg["resonance_min_channels"]:
        # 注意：定稿方案的 resonance 还要求 homogeneity 高，
        # 但该变量需 309 天，阶段一恒缺失 → 此处只标"疑似共振"，
        # 不声称已满足完整 resonance 定义。
        return "resonance", "homogeneity_unavailable_provisional"
    if amp_hi:
        return "amplify", "ok"
    if buf_hi:
        # v0.1.2 资金面否决：buffer 只由 gamma+wall（期权结构）决定，
        # 完全不看资金面。实测 21.4% 的两融样本出现
        # "牵制高分 + 融资余额5日大跌"（515220 跌31.9% 仍判 buffer）。
        # 期权结构说压波动、杠杆资金却在撤，此时不能报"牵制"。
        # 不改评分公式（保持口径可比），只降级标签并说明原因。
        if pd.notna(delev) and delev >= cfg.get("deleverage_veto", 0.60):
            return "contested", "buffer_vetoed_by_deleverage"
        return "buffer", "ok"
    return "neutral", "ok"


def regime_counts(state_df: pd.DataFrame,
                  regimes: Optional[List[str]] = None) -> pd.DataFrame:
    """按标的统计各状态观测数，**必须含从未出现的状态（计 0）**。

    这是阶段三准入门槛的正确判据：
    - 不能用 groupby(date).nunique()（那是标的天数，不是状态观测数）
    - 不能直接 value_counts().min()（缺席状态会漏判）

    实测反例：某标的 buffer=150/amplify=70/resonance 从未出现，
    直接 min() 得 70 会放行，reindex 后得 0 才正确拦住。
    """
    regs = list(regimes or MECH_REGIMES)
    if state_df.empty or "mech_regime_label" not in state_df.columns:
        return pd.DataFrame(columns=regs, dtype=int)
    vc = (state_df.groupby("code")["mech_regime_label"]
          .value_counts().unstack(fill_value=0))
    return vc.reindex(columns=regs, fill_value=0).astype(int)


def check_regime_admission(counts: pd.DataFrame,
                           min_obs: int = 60) -> Dict[str, Any]:
    """阶段三准入检查：最稀有状态观测数是否达标。

    本模块只提供判据，不估 VAR。返回结果供 manifest 登记。
    """
    if counts.empty:
        return {"admitted": False, "reason": "no_state_data",
                "rarest_min": 0, "counts": {}}
    rarest = int(counts.min(axis=1).min())
    return {
        "admitted": rarest >= min_obs,
        "reason": "ok" if rarest >= min_obs else "rarest_regime_insufficient",
        "rarest_min": rarest,
        "min_required": int(min_obs),
        "counts": counts.to_dict(),
    }