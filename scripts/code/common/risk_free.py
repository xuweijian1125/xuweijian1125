"""common/risk_free.py (v0.2.0) — 无风险利率抓取 + 同源交叉验证 + 口径标注。

用户要求（2026-11-23）：
  每次一键运行 / 生成B2B日报时，抓取中债国债收益率曲线（财政部/中央结算公司）
  与中国货币网（外汇交易中心）：一个取利率值，一个做同源交叉验证。
  所有日报靠前部分标注利率口径三态，并写明抓取源与验证源。

三态口径（严格区分，不含糊）：
  estimated    — 未取到真实利率，用系统估算的理论利率（配置值或默认0）
  unverified   — 取到真实利率，但未通过交叉验证（仅供参考，未采信）
  verified     — 取到真实利率且通过交叉验证（可采信）

数据源（均已实测可用，2026-11-23）：
  主源 中债国债收益率曲线（中央国债登记结算公司，财政部主管）
    GET https://yield.chinabond.com.cn/cbweb-mn/pgxh/xyQuery?workTime=YYYY-MM-DD
    返回 [[{"seriesData":[[期限(年), 收益率(%)], ...]}]]
    实测 2026-11-20：0.25→1.1744、0.5→1.1766、1.0→1.1753
  验证源 中国货币网（全国银行间同业拆借中心/外汇交易中心）Shibor
    GET https://www.chinamoney.com.cn/ags/ms/cm-u-bk-shibor/ShiborHis?lang=cn
    返回 records[{showDateCN, "3M","1Y",...}]
    实测 2026-11-23：3M 1.4000、1Y 1.4390

交叉验证口径（重要，避免误导）：
  Shibor 含银行信用溢价，**天然高于同期限国债**，两者不应相等。
  故验证不是「数值相等」，而是**量级与方向合理性**：
    ① 同期限 Shibor ≥ 国债收益率（信用溢价非负，允许极小负容差）
    ② 利差在合理区间 [MIN_SPREAD, MAX_SPREAD]（默认 -0.05% ~ 1.50%）
    ③ 国债收益率本身落在合理绝对区间 [0.05%, 8%]（排除解析错误/异常值）
  三条全过 → verified；任一不过 → unverified（如实标注，不采信）。

设计原则：
- **只读抓取，绝不自动改 pricing.risk_free_rate**：真实利率变更会改变 GEX，
  需重跑历史对照，属需用户决策的口径变更（见 switch_autopilot 分类）。
- 抓取失败/超时一律降级为 estimated，不阻断日报。
- 结果落盘 data/rates/risk_free_{date}.json，供日报与看板复用，避免重复请求。
- v0.2.0（2026-12-25）：**缓存过期自愈**——非可采信态（estimated/unverified 因源缺失）
  一旦过了该源发布时间即视同缓存失效，下次读取自动重取。根治「早晨抓到 estimated，
  傍晚中债已发布却整天复用旧缓存致 rf_used=0」的窗口期缺陷。verified 态仍无条件复用。
"""

from __future__ import annotations

import json
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

SCRIPT_VERSION = "0.2.0"

SCRIPT_DIR = Path(__file__).resolve().parent      # code/common
# v0.2.2: 快照运行时（releases/vX/code/common/）parent.parent 会指向版本目录，
# 缓存/历史表会误写进快照（实测 v0.2.40~47 均被污染）。与业务脚本同口径：
# 优先 OPTION_PROJECT_ROOT 环境变量（run_all/run_backfill 均设置），兜底相对路径。
import os as _os
_ROOT_ENV = _os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_ROOT_ENV) if _ROOT_ENV else SCRIPT_DIR.parent.parent
RATE_DIR = PROJECT_ROOT / "data" / "rates"

CHINABOND_URL = ("https://yield.chinabond.com.cn/cbweb-mn/pgxh/xyQuery"
                 "?workTime={date}")
CHINABOND_PAGE = "https://yield.chinabond.com.cn/cbweb-mn/pgxh/pgxhIndex"
CHINAMONEY_URL = ("https://www.chinamoney.com.cn/ags/ms/cm-u-bk-shibor/"
                  "ShiborHis?lang=cn")
CHINAMONEY_PAGE = "https://www.chinamoney.com.cn/chinese/bkshibor/"

SOURCE_NAME = "中债国债收益率曲线（中央国债登记结算公司 / 财政部）"
VERIFY_NAME = "中国货币网 Shibor（全国银行间同业拆借中心 / 外汇交易中心）"

# 取哪个期限作为无风险利率：ETF期权近月约30天、远月约60天，均在1年内，
# 且实测 3M/6M/1Y 三档几乎持平（1.17~1.18%），故统一取 1 年期。
TARGET_TENOR = 1.0
VERIFY_TENOR_KEY = "1Y"

MIN_SPREAD = -0.05   # Shibor - 国债 的最小合理利差（百分点）
MAX_SPREAD = 1.50    # 最大合理利差（百分点）
ABS_MIN, ABS_MAX = 0.05, 8.0   # 国债收益率合理绝对区间（%）

_UA = {"User-Agent": "Mozilla/5.0"}

MODULE_INFO = {
    "name": "common/risk_free.py",
    "version": SCRIPT_VERSION,
    "inputs": ["中债国债收益率曲线接口", "中国货币网 Shibor 接口",
               "config/settings.json 的 pricing.risk_free_rate（兜底估算值）"],
    "outputs": ["data/rates/risk_free_{date}.json", "利率口径说明文本（供日报）"],
    "key_functions": ["get_rate_state", "fetch_chinabond", "fetch_shibor",
                      "cross_validate", "format_rate_note", "rate_publish_expected"],
    "preserved_features": [
        "三态口径：estimated / unverified / verified，严格区分",
        "只读抓取，绝不自动改 pricing.risk_free_rate",
        "抓取失败降级 estimated，不阻断日报",
        "结果落盘缓存；verified 无条件复用，非可采信态过发布时点后自愈重取",
        "交叉验证用量级与利差合理性，不要求两源数值相等",
    ],
    "known_pitfalls": [
        "Shibor 含信用溢价天然高于国债，不得用『数值相等』做验证",
        "中债接口返回嵌套数组 [[{seriesData:[[期限,收益率]]}]]，需逐层解包",
        "workTime 需 YYYY-MM-DD 格式，非 YYYYMMDD",
        "非交易日/当日未发布时接口可能返回空曲线，须降级不报错",
        "缓存曾『存在即复用』不看状态，致早晨 estimated 缓存傍晚不自愈、rf_used=0；"
        "v0.2.0 起由 _cache_reusable 按源发布时间判过期",
    ],
}


def _http_json(url: str, referer: str, timeout: int = 25) -> Any:
    req = urllib.request.Request(url, headers={**_UA, "Referer": referer})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", errors="replace"))


def fetch_chinabond(date_iso: str) -> Optional[Dict[str, Any]]:
    """取中债国债收益率曲线上 TARGET_TENOR 的收益率（%）。失败返回 None。"""
    try:
        data = _http_json(CHINABOND_URL.format(date=date_iso), CHINABOND_PAGE)
        # 结构：[[{"seriesData": [[tenor, yield], ...]}]]
        series = None
        def _walk(o):
            nonlocal series
            if series is not None:
                return
            if isinstance(o, dict):
                if "seriesData" in o and isinstance(o["seriesData"], list):
                    series = o["seriesData"]
                    return
                for v in o.values():
                    _walk(v)
            elif isinstance(o, list):
                for v in o:
                    _walk(v)
        _walk(data)
        if not series:
            return None
        best, best_gap = None, 1e9
        for pt in series:
            if not isinstance(pt, (list, tuple)) or len(pt) < 2:
                continue
            try:
                tenor, y = float(pt[0]), float(pt[1])
            except (TypeError, ValueError):
                continue
            gap = abs(tenor - TARGET_TENOR)
            if gap < best_gap:
                best, best_gap = (tenor, y), gap
        if best is None or best_gap > 0.30:   # 期限必须足够接近
            return None
        return {"tenor": best[0], "yield_pct": best[1],
                "source": SOURCE_NAME, "url": CHINABOND_PAGE,
                "date": date_iso}
    except Exception:
        return None


def fetch_shibor(date_iso: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """取中国货币网 Shibor 1Y（%）作交叉验证。失败返回 None。"""
    try:
        # 默认接口只返回近约21个交易日；实测（2026-11-23）加 startDate/endDate
        # 可精确取任意历史日，故优先按日期查，保证「同日对同日」交叉验证。
        url = CHINAMONEY_URL
        if date_iso:
            url = f"{CHINAMONEY_URL}&startDate={date_iso}&endDate={date_iso}"
        d = _http_json(url, CHINAMONEY_PAGE)
        recs = d.get("records") or []
        if not recs and date_iso:
            d = _http_json(CHINAMONEY_URL, CHINAMONEY_PAGE)   # 回退默认窗口
            recs = d.get("records") or []
        if not recs:
            return None
        pick = None
        if date_iso:
            for r in recs:
                if str(r.get("showDateCN", "")) == date_iso:
                    pick = r
                    break
        if pick is None:
            # 指定了日期却没取到该日 → 不用别日冒充，直接判为取不到
            if date_iso:
                return None
            pick = recs[0]      # 未指定日期时取最新
        v = pick.get(VERIFY_TENOR_KEY)
        if v is None:
            return None
        return {"tenor_key": VERIFY_TENOR_KEY, "yield_pct": float(v),
                "date": str(pick.get("showDateCN", "")),
                "source": VERIFY_NAME, "url": CHINAMONEY_PAGE}
    except Exception:
        return None


def cross_validate(cb: Dict[str, Any],
                   sh: Dict[str, Any]) -> Dict[str, Any]:
    """量级与利差合理性验证。Shibor 含信用溢价，天然高于国债，不比相等。"""
    checks = []
    g = float(cb["yield_pct"])
    s = float(sh["yield_pct"])
    spread = s - g
    checks.append({"name": "国债收益率绝对区间",
                   "pass": ABS_MIN <= g <= ABS_MAX,
                   "detail": f"{g:.4f}% 应在 [{ABS_MIN}%, {ABS_MAX}%]"})
    checks.append({"name": "信用溢价非负（Shibor≥国债）",
                   "pass": spread >= MIN_SPREAD,
                   "detail": f"利差 {spread:+.4f}pp 应 ≥ {MIN_SPREAD}pp"})
    checks.append({"name": "利差不过大",
                   "pass": spread <= MAX_SPREAD,
                   "detail": f"利差 {spread:+.4f}pp 应 ≤ {MAX_SPREAD}pp"})
    return {"passed": all(c["pass"] for c in checks),
            "spread_pp": spread, "checks": checks}


def _rate_publish_expected(d8: str, source: str,
                           now: Optional[datetime] = None) -> bool:
    """该数据日的利率是否已过发布时间（应已发布）。

    披露规律（实测 2026-11-23）：
      chinabond 中债曲线：当日**傍晚**发布（约17:00后），故当日早上抓不到属正常；
      shibor    货币网：当日 **11:00** 发布。
    用自然日粗判（节假日由接口空返回兜底），仅用于区分"未披露/真失败"。
    """
    now = now or datetime.now()
    try:
        d = datetime.strptime(str(d8), "%Y%m%d")
    except Exception:
        return True
    hour = 17 if source == "chinabond" else 11
    due = d.replace(hour=hour, minute=0, second=0, microsecond=0)
    return now >= due


def rate_publish_expected(d8: str, source: str = "chinabond",
                          now: Optional[datetime] = None) -> bool:
    """公开出口：该数据日某源是否已过发布时间（应已发布）。

    v0.2.0 新增。外部消费方（体检脚本、一键运行门禁）判断「窗口期是否已过」
    一律走这里，**不得各自复制 17:00/11:00 常量**，避免判据分叉（单一真相源）。
    内部实现仍复用 `_rate_publish_expected`，行为完全一致。
    """
    return _rate_publish_expected(d8, source, now)


def _fetch_class(got: bool, d8: str, source: str,
                 now: Optional[datetime] = None) -> str:
    """抓取结果三分类：ok / not_published / fail（与两融同规范）。"""
    if got:
        return "ok"
    return "fail" if _rate_publish_expected(d8, source, now) else "not_published"


def _estimated_rate() -> float:
    """系统估算的理论利率：取配置值（年化小数），读不到则 0。"""
    try:
        from common.config import load_settings
        return float((load_settings().get("pricing", {}) or {}).get("risk_free_rate", 0.0))
    except Exception:
        return 0.0


def _cache_reusable(data_date: str, st: Dict[str, Any]) -> bool:
    """缓存的利率状态是否可继续复用（v0.2.0 缓存自愈判据）。

    只有「可采信态」或「重取也拿不到新结果的态」才复用；
    「因某源缺失而降级、且该源现已过发布时间」的态一律失效重取，
    根治『早晨 estimated 缓存傍晚不自愈致 rf_used=0』的窗口期缺陷。

    分流（判据全部复用 _rate_publish_expected，不写死小时数）：
      verified              → 复用（唯一可采信态）
      两源齐但校验未过       → 复用（重取结果相同，不白打接口）
      chinabond 缺（主源）   → 未过中债发布时点复用；已过 → 失效重取
      shibor 缺（验证源）    → 未过货币网发布时点复用；已过 → 失效重取
    """
    status = st.get("status")
    if status == "verified":
        return True
    if st.get("chinabond") and st.get("shibor"):
        # 两源都取到了却非 verified（mismatch/量级校验未过）：重取结果不变。
        return True
    if st.get("chinabond") is None:
        # 主源缺失：过了中债发布时点才有重取意义。
        return not _rate_publish_expected(data_date, "chinabond")
    if st.get("shibor") is None:
        # 主源在、验证源缺失：过了货币网发布时点才有重取意义。
        return not _rate_publish_expected(data_date, "shibor")
    # 兜底：结构不明时保守复用，不因判据缺陷制造重复请求。
    return True


def get_rate_state(data_date: str, refresh: bool = False) -> Dict[str, Any]:
    """返回利率三态状态。同日缓存复用；任何失败降级 estimated。

    data_date: YYYYMMDD（业务数据日期）
    v0.2.0：缓存命中改为「存在 **且** _cache_reusable 为真」才复用——
    非可采信态过了发布时间自动失效重取，傍晚自愈，不必手动 refresh。
    """
    date_iso = f"{data_date[:4]}-{data_date[4:6]}-{data_date[6:]}"
    cache = RATE_DIR / f"risk_free_{data_date}.json"
    if cache.exists() and not refresh:
        try:
            _cached = json.loads(cache.read_text(encoding="utf-8"))
            if _cache_reusable(data_date, _cached):
                return _cached
        except Exception:
            pass

    est = _estimated_rate()
    state: Dict[str, Any] = {
        "data_date": data_date, "query_date": date_iso,
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": "estimated",
        "rate_used_pct": est * 100.0,
        "estimated_pct": est * 100.0,
        "chinabond": None, "shibor": None, "validation": None,
        "note": "",
    }
    cb = fetch_chinabond(date_iso)
    state["fetch_class"] = _fetch_class(cb is not None, data_date, "chinabond")
    if cb is None:
        if state["fetch_class"] == "not_published":
            state["note"] = ("中债曲线尚未到发布时间（当日傍晚发布），正常等待，"
                             "采用系统估算理论利率")
        else:
            state["note"] = "已过发布时间仍取不到真实利率（接口异常），采用系统估算理论利率"
        state["verify_class"] = "not_published" if state["fetch_class"] == "not_published" else "fail"
    else:
        state["chinabond"] = cb
        state["rate_used_pct"] = cb["yield_pct"]
        sh = fetch_shibor(date_iso)
        state["verify_fetch_class"] = _fetch_class(sh is not None, data_date, "shibor")
        if sh is None:
            state["status"] = "unverified"
            state["verify_class"] = state["verify_fetch_class"]
            state["note"] = ("取到真实利率，但验证源尚未到发布时间（当日11:00），"
                             "正常等待，未通过验证"
                             if state["verify_fetch_class"] == "not_published"
                             else "取到真实利率，但验证源已过发布时间仍不可用，未通过验证")
        else:
            state["shibor"] = sh
            v = cross_validate(cb, sh)
            state["validation"] = v
            state["status"] = "verified" if v["passed"] else "unverified"
            state["verify_class"] = "ok" if v["passed"] else "mismatch"
            state["note"] = ("真实利率已通过同源交叉验证" if v["passed"]
                             else "取到真实利率，但量级/利差校验未通过，不采信")

    try:
        RATE_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(state, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    except Exception:
        pass
    return state


_STATUS_CN = {
    "estimated": "系统估算利率（未取到真实利率）",
    "unverified": "系统估算利率（取到真实值但未通过交叉验证，不采信）",
    "verified": "真实验证利率（已取到且通过交叉验证）",
}

# v0.2.0（2026-11-23）用户定案：**系统只保留两个利率标签**
#   real      = 真实验证过的利率（取到 + 通过交叉验证）
#   estimated = 系统估算的利率（未取到，或取到但未通过验证 → 一律不采信）
# 三态里的 unverified 在**入模与打分口径上等同 estimated**，
# 仅在说明文字里保留"为何未采信"的细节，便于排查。
LABEL_REAL = "real"
LABEL_EST = "estimated"
LABEL_CN = {LABEL_REAL: "真实验证利率", LABEL_EST: "系统估算利率"}


def rate_label(state: Dict[str, Any]) -> str:
    """把抓取状态归一为两个标签之一。只有 verified 才算 real。"""
    return LABEL_REAL if state.get("status") == "verified" else LABEL_EST


def history_trading_dates() -> list[str]:
    """从 features_history 取全部交易日。真实性须按全历史统计，不能只看当日。"""
    p = PROJECT_ROOT / "data" / "features" / "features_history.parquet"
    try:
        import pandas as _pd
        h = _pd.read_parquet(p, columns=["date"])
        return sorted(h["date"].astype(str).unique().tolist())
    except Exception:
        return []


def authenticity_summary(dates: Optional[list[str]] = None) -> Dict[str, Any]:
    """按「用了多少真实利率 / 多少估算利率」算真实性百分比。

    用户口径：向前看不向后看——历史已算出的结果不重跑，
    只标注每个交易日用的是哪种利率，并给出真实利率覆盖比例。
    """
    if dates is None:
        dates = history_trading_dates()
    # v0.2.1: 优先按「计算实际用的利率」统计——02 v0.3.5 起逐日落 rf_label。
    # 这样真实性度量的是 GEX 真正建立在真实利率上的比例，而非仅抓取覆盖度，
    # 且日报与评分卡共用同一口径，不会两个数字打架。
    rf_map: Dict[str, str] = {}
    try:
        import pandas as _pd
        _p = PROJECT_ROOT / "data" / "features" / "features_history.parquet"
        if _p.exists():
            _h = _pd.read_parquet(_p, columns=["date", "rf_label"])
            if "rf_label" in _h.columns:
                rf_map = {str(d): str(l) for d, l in
                          _h.groupby("date")["rf_label"].first().items()}
    except Exception:
        rf_map = {}
    n_real = n_est = 0
    detail = []
    for d8 in dates:
        try:
            s = get_rate_state(str(d8))
        except Exception:
            s = {"status": "estimated"}
        lab = rf_map.get(str(d8)) or rate_label(s)
        if lab == LABEL_REAL:
            n_real += 1
        else:
            n_est += 1
        detail.append({"date": str(d8), "label": lab,
                       "rate_pct": s.get("rate_used_pct"),
                       "status": s.get("status")})
    n = n_real + n_est
    return {
        "n_days": n, "n_real": n_real, "n_estimated": n_est,
        "authenticity_pct": round(100.0 * n_real / n, 2) if n else None,
        "detail": detail,
    }


def format_authenticity_line(summary: Dict[str, Any]) -> str:
    """一行式真实性说明，供日报与评分卡引用。"""
    n = summary.get("n_days", 0)
    if not n:
        return "利率真实性：暂无可统计交易日"
    return (f"利率真实性 {summary['authenticity_pct']}%"
            f"（{summary['n_real']}/{n} 个交易日用真实验证利率，"
            f"{summary['n_estimated']}/{n} 用系统估算利率）")


def format_rate_note(state: Dict[str, Any],
                     summary: Optional[Dict[str, Any]] = None,
                     external: bool = False) -> list[str]:
    """生成日报靠前部分的利率口径说明（markdown 行列表）。

    v0.2.0：只呈现**两个标签**（真实验证利率 / 系统估算利率），
    并明确区分「记录到的利率」与「实际入模的利率」，避免读者误以为
    GEX 已按真实利率计算。附真实性百分比（向前不向后，历史不重跑）。

    v0.2.3（对外收口）：external=True 用于对外产出（B2B），
    只给结果标注（标签/取值/来源/验证通过与否/真实性%），
    隐去验证判据、逐条校验明细、配置路径与口径机制解释——核心技术不外泄。
    内部完整版（06）仍用 external=False 保留全量细节。
    """
    st = state.get("status", "estimated")
    lab = rate_label(state)
    L = ["## 利率口径说明\n"]
    L.append(f"- **利率标签**：**{LABEL_CN[lab]}**")
    if lab == LABEL_EST and st == "unverified":
        L.append("  - 说明：已取到真实值但**未通过交叉验证**，按口径不采信，"
                 "归入系统估算利率")
    L.append(f"- **本日记录利率**：{state.get('rate_used_pct', 0.0):.4f}%（年化）")
    if lab == LABEL_REAL:
        L.append(f"- **实际入模利率**：{state.get('rate_used_pct', 0.0):.4f}%"
                 f"（02 计算层已接入真实验证利率，GEX/墙/机制/评分按此值计算）")
    else:
        L.append(f"- **实际入模利率**：{_estimated_rate() * 100:.4f}%"
                 f"（未通过验证，02 沿用 config 估算值计算 GEX/墙/机制/评分）")
    if summary:
        L.append(f"- **{format_authenticity_line(summary)}**")
    cb = state.get("chinabond")
    sh = state.get("shibor")
    if cb:
        L.append(f"- **抓取源**：{cb['source']}，{cb['date']} "
                 f"{cb['tenor']}年期 = {cb['yield_pct']:.4f}%")
    else:
        L.append(f"- **抓取源**：{SOURCE_NAME} —— 本次未取到"
                 f"（接口不可用或当日未发布）")
        if external:
            L.append("- **估算依据**：系统估算值（未采信真实利率）")
        else:
            L.append(f"- **估算依据**：config/settings.json 的 pricing.risk_free_rate "
                     f"= {state.get('estimated_pct', 0.0):.4f}%（零利率近似或用户设定值）")
    if sh:
        L.append(f"- **交叉验证源**：{sh['source']}，{sh['date']} "
                 f"{sh['tenor_key']} = {sh['yield_pct']:.4f}%")
    else:
        L.append(f"- **交叉验证源**：{VERIFY_NAME} —— 本次未取到")
    v = state.get("validation")
    if v:
        if external:
            L.append(f"- **交叉验证**：{'已通过' if v['passed'] else '未通过'}")
        else:
            L.append(f"- **验证方式**：Shibor 含银行信用溢价，天然高于同期限国债，"
                     f"故比对**量级与利差合理性**而非数值相等；"
                     f"本次利差 {v['spread_pp']:+.4f} 个百分点")
            for c in v["checks"]:
                L.append(f"  - {'✅' if c['pass'] else '❌'} {c['name']}：{c['detail']}")
    L.append(f"- **结论**：{state.get('note', '')}")
    if external:
        L.append("- 历史结果不追溯改写；真实性百分比为结果可信度的度量。")
    else:
        L.append("- **口径原则（向前不向后）**：历史已算出的结果**不重跑、不追溯改写**；"
                 "系统逐日标注该交易日用的是真实验证利率还是系统估算利率，"
                 "并按真实利率覆盖比例给出**真实性百分比**，作为结果可信度的度量。")
        # v0.2.4（2026-11-29）：修正与「实际入模利率」行自相矛盾的表述。
        # 旧文只说"不自动修改 pricing.risk_free_rate…是否入模由人工确认"，
        # 而 02 计算层实际已按当日真实验证利率入模（02:506 RISK_FREE_RATE 赋值），
        # 读者会误以为"还没生效、要人工确认"。现区分两个对象：
        #   · 配置文件 settings.json 的 pricing.risk_free_rate —— 不写回（保留人工设定）
        #   · 02 计算的运行时取值 —— 每日按当日真实验证利率入模
        L.append("- ⚠️ 口径区分：**本模块不写回配置文件** settings.json 的 pricing.risk_free_rate"
                 "（该值仅作取不到真实利率时的兜底）；而 **02 计算层每日运行时已按当日"
                 "真实验证利率入模**，见上方「实际入模利率」行。两者不冲突。")
    L.append("")
    return L