"""common/article_gen.py (v0.2.0) — 从同源数据自动生成盘友圈文章稿。

定位：把每日 B2B 日报背后的同一份数据（features parquet + structure 映射）
改写为 ≥300 字、纯客观、带风险声明的社区文章稿，供用户复制粘贴到
支付宝创作中心（PC）发布。不解析 MD，直接取数，保证数字与日报一致。

v0.2.0 改版（2026-11-24，用户六点建议，只增强吸引力不改客观定位）：
1. 标题=「期权结构日报」固定栏目 + 当日异动事实（动态取数，只描述异常不预测）；
2. 开头「30秒摘要」：GEX符号/墙位置/份额异动/两融利率状态，读者30秒抓住看点；
3. 「今日异动榜」表格卡片（5-8行，标的/指标/数值/状态），另出PNG供传播；
4. 术语白话一句（GEX/持仓墙/PCR），只表结构不表涨跌；
5. 文末「关注理由」：连续跟踪同一标的的结构变化，合规关注钩子，无付费诱导；
6. 系列化：固定栏目名+「从零建立历史库」第N天叙事（样本天数动态）。

合规设计（与 06b 同口径，不变）：
- 只描述客观事实：IV 水平与日变化、持仓墙位置、GEX 符号、两融存量变化、份额申赎。
- 不出现方向判断/买卖建议/价格预测/操作暗示词（偏强偏弱/看多看空/抄底/止损/
  压波动/放大波动/牵制/共振/加速下跌 等）。
- 主动声明冷启动、分位不可用、缺失不填充。
- 文首文末风险声明。

用法：
    from common.article_gen import build_article, build_movers_card
    text = build_article(today_df, structure_map, data_date)
    card_md = build_movers_card(today_df, structure_map, data_date)  # 供PNG渲染
"""

from __future__ import annotations

import numpy as np
import pandas as pd

SCRIPT_VERSION = "0.2.0"

MODULE_INFO = {
    "name": "common/article_gen.py",
    "version": "0.2.0",
    "inputs": ["features_pct/today parquet 当日行", "structure 映射（06_report._load_structure_map）"],
    "outputs": ["盘友圈文章稿 markdown（≥300字，纯客观+风险声明）", "异动榜卡片 markdown（供PNG）"],
    "key_functions": ["build_article", "build_movers_card", "_movers", "_title", "_summary"],
    "preserved_features": [
        "与B2B日报同源取数，数字一致",
        "纯客观描述，无方向/买卖/预测语义",
        "标题/摘要/异动榜全部动态取数，不写死样例数字",
        "冷启动与缺失主动声明；利率三态如实标注",
        "文首文末投资有风险声明；关注理由无付费诱导",
        "数据极少时仍保证≥300字（方法+边界声明兜底）",
    ],
    "known_pitfalls": [
        "chg/ret5等已是百分数不再乘100；IV/OI/份额/两融为0~1小数需乘100",
        "structure的IV日变化字段为0~1小数，展示乘100保留两位",
        "不得引入06的方向/信号函数，避免夹带判断语义",
        "标题与摘要只描述异常事实，禁止预测性措辞",
    ],
}


def _has_option(r) -> bool:
    v = r.get("near_atm_iv")
    return v is not None and pd.notna(v)


def _na(v) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v))


def _iv(v) -> str:
    return "—" if _na(v) else f"{float(v) * 100:.1f}%"


def _pct1(v) -> str:
    """0~1 小数 → 带符号一位小数百分比。"""
    return "—" if _na(v) else f"{float(v) * 100:+.1f}%"


def _pct2(v) -> str:
    return "—" if _na(v) else f"{float(v) * 100:+.2f}%"


def _num(v, n=2) -> str:
    return "—" if _na(v) else f"{float(v):.{n}f}"


_WALL = {"inside": "区间内", "between": "区间内", "below_put": "跌破下沿",
         "above_call": "突破上沿",
         # 原始数据为中文墙态词，统一转客观位置表述
         "钉区间": "区间内", "破PutWall": "跌破下沿", "破CallWall": "突破上沿"}


def _wall_cn(s) -> str:
    if _na(s):
        return "—"
    return _WALL.get(str(s), str(s))


def _gex_sign(v) -> str:
    if _na(v):
        return "缺失"
    return "为正" if float(v) > 0 else ("为负" if float(v) < 0 else "为零")


def _rate_brief(data_date: str) -> str:
    """利率状态短语（三态如实，供标题/摘要）。"""
    try:
        from common.risk_free import get_rate_state, rate_label, LABEL_REAL
        s = get_rate_state(str(data_date))
        if rate_label(s) == LABEL_REAL:
            return f"利率为真实验证值 {s.get('rate_used_pct', 0.0):.4f}%"
        if s.get("fetch_class") == "not_published":
            return "利率暂为估算值（未到发布时间，正常等待）"
        return "利率暂为估算值（未取到真实利率）"
    except Exception:
        return "利率状态未知"


def _margin_brief(structure_map: dict) -> str:
    n_ok = sum(1 for st in structure_map.values()
               if str(st.get("margin_data_status", "")) == "ok")
    if n_ok:
        return f"两融 {n_ok} 个标的已披露"
    return "两融未披露（交易所T+1节奏），次日补"


def _movers(today: pd.DataFrame, structure_map: dict) -> list[dict]:
    """今日异动榜：纯客观事实行，按显著度排序，最多8行。

    收录：|份额5日|≥3%、远月/近月墙在区间外、|IV日变化|≥3个百分点。
    状态列只写事实分类（份额异动/墙位置/IV变化），不写判断。
    """
    rows = []
    for _, r in today.iterrows():
        name = str(r.get("name", ""))
        st = structure_map.get(str(r.get("code", "")), {})
        sc = r.get("share_chg_5d")
        if not _na(sc) and abs(float(sc)) >= 0.03:
            rows.append({"标的": name, "指标": "份额5日变化", "数值": _pct1(sc),
                         "状态": "份额异动", "_w": abs(float(sc))})
        for key, lab in (("far_wall_state", "远月持仓墙"), ("near_wall_state", "近月持仓墙")):
            w = _wall_cn(r.get(key))
            if w in ("跌破下沿", "突破上沿"):
                rows.append({"标的": name, "指标": lab, "数值": w,
                             "状态": "墙位置记录", "_w": 0.05})
        chg = st.get("near_atm_iv_chg_1d")
        if not _na(chg) and abs(float(chg)) >= 0.03:
            rows.append({"标的": name, "指标": "近月IV日变化", "数值": _pct2(chg),
                         "状态": "IV变化", "_w": abs(float(chg))})
    rows.sort(key=lambda x: -x["_w"])
    return rows[:8]


def build_movers_card(today: pd.DataFrame, structure_map: dict, data_date: str) -> str:
    """异动榜卡片 markdown（供 PNG 渲染与正文嵌入），图下注明客观声明。"""
    ds = f"{data_date[:4]}-{data_date[4:6]}-{data_date[6:]}"
    rows = _movers(today, structure_map)
    L = [f"# 今日异动榜｜{ds}", ""]
    if rows:
        L.append("| 标的 | 指标 | 数值 | 状态 |")
        L.append("|---|---|---|---|")
        for x in rows:
            L.append(f"| {x['标的']} | {x['指标']} | {x['数值']} | {x['状态']} |")
    else:
        L.append("今日无达到收录阈值的异动（份额|5日|≥3%、墙在区间外、IV日变化≥3个百分点）。")
    L.append("")
    L.append("> 仅客观记录，不构成建议。数据可于交易所公开渠道复核。")
    return "\n".join(L)


def _signals(today: pd.DataFrame, structure_map: dict,
             prev: pd.DataFrame = None) -> list[dict]:
    """当日异动信号池：把五类异动各自量化后统一排序（v0.4.0）。

    目的：标题/钩子不再固定先看份额，而是由"今天最异常的是什么"决定。
    每项含 score（归一化强度 0~1）、kind、主体、事实短语、涉及标的列表。

    五类信号：
    - 份额异动 |share_chg_5d| ≥3%
    - IV 突变 |near_atm_iv_chg_1d| ≥3pp
    - 墙越界  近/远月墙态为突破上沿/跌破下沿
    - GEX 翻转 与上一期相比符号变化
    - 两融去杠杆 |margin_deleverage_5d| ≥9%
    全部为客观阈值，不含判断。
    """
    sigs = []
    n = max(len(today), 1)

    # 1) 份额异动
    for _, r in today.iterrows():
        v = r.get("share_chg_5d")
        if _na(v):
            continue
        fv = float(v)
        if abs(fv) >= 0.03:
            sigs.append({
                "kind": "份额异动", "score": min(abs(fv) / 0.30, 1.0),
                "name": str(r.get("name", "")), "code": str(r.get("code", "")),
                "fact": f"{r.get('name', '')}份额5日{fv * 100:+.1f}%",
                "val": fv,
            })

    # 2) IV 突变
    for _, r in today.iterrows():
        st = structure_map.get(str(r.get("code", "")), {})
        c = st.get("near_atm_iv_chg_1d")
        if _na(c):
            continue
        fc = float(c)
        if abs(fc) >= 0.03:
            sigs.append({
                "kind": "IV突变", "score": min(abs(fc) / 0.08, 1.0),
                "name": str(r.get("name", "")), "code": str(r.get("code", "")),
                "fact": f"{r.get('name', '')}近月IV日变化{fc * 100:+.2f}%",
                "val": fc,
            })

    # 3) 墙越界（同一标的近/远月只记一条，取远月优先）
    for _, r in today.iterrows():
        for key, lab, sc in (("far_wall_state", "远月", 0.55),
                             ("near_wall_state", "近月", 0.50)):
            w = _wall_cn(r.get(key))
            if w in ("跌破下沿", "突破上沿"):
                sigs.append({
                    "kind": "墙越界", "score": sc,
                    "name": str(r.get("name", "")), "code": str(r.get("code", "")),
                    "fact": f"{r.get('name', '')}{lab}持仓墙{w}",
                    "short": f"{r.get('name', '')}{lab}墙{w}",
                    "val": w,
                })
                break

    # 4) GEX 翻转（需上一期）
    if prev is not None and not prev.empty:
        pmap = {str(x.get("code")): x.get("near_gex") for _, x in prev.iterrows()}
        for _, r in today.iterrows():
            cur, old = r.get("near_gex"), pmap.get(str(r.get("code")))
            if _na(cur) or _na(old):
                continue
            if float(old) == 0 or float(cur) == 0:
                continue
            if (float(old) > 0) != (float(cur) > 0):
                sigs.append({
                    "kind": "GEX翻转", "score": 0.60,
                    "name": str(r.get("name", "")), "code": str(r.get("code", "")),
                    "fact": f"{r.get('name', '')}GEX由{'正' if float(old) > 0 else '负'}转"
                            f"{'正' if float(cur) > 0 else '负'}",
                    "val": "flip",
                })

    # 5) 两融去杠杆
    for _, r in today.iterrows():
        st = structure_map.get(str(r.get("code", "")), {})
        d = st.get("margin_deleverage_5d")
        if _na(d):
            continue
        fd = float(d)
        if abs(fd) >= 0.09:
            sigs.append({
                "kind": "两融去杠杆", "score": min(abs(fd) / 0.30, 1.0),
                "name": str(r.get("name", "")), "code": str(r.get("code", "")),
                "fact": f"{r.get('name', '')}融资余额5日{fd * 100:+.1f}%",
                "val": fd,
            })

    sigs.sort(key=lambda x: -x["score"])
    return sigs


def _rarity_score(kind: str, count: int, base: float, total: int) -> float:
    """稀有度加权：同类型命中越多标的 → 越可能是"常态"而非"异动"。

    v0.4.1：实测发现"两融去杠杆≥9%"几乎每天都有 4~6 个标的命中，
    若按单标的强度排序，标题会长期被它占据，又变回单调。

    v0.4.2 修复：原实现把"多标的加权(+0.05×个数)"算进 base 后又叠加
    稀有度折扣，两个方向互相抵消——实测 5 个标的的两融去杠杆得分
    (0.370) 仍高于 2 个标的的墙越界(0.330)，稀有度形同虚设。
    现在**不再叠加多标的加分**，仅按占比打折：
    命中占比越高（越像常态）折扣越狠，让真正稀缺的事件胜出。
    """
    if total <= 0:
        return base
    ratio = count / total           # 命中占比越高越像常态
    if ratio >= 0.45:               # 近半标的都命中 → 常态，重罚
        return base * 0.35
    if ratio >= 0.25:
        return base * 0.60
    if ratio >= 0.12:
        return base * 0.85
    return base                     # 稀有事件保持原值


def _group_signals(sigs: list[dict]) -> list[dict]:
    """把同类型信号聚合：同一 kind 命中多个标的时，合并为"N个标的"表述。

    雪球的分发机制里，标题命中更多标的名 → 覆盖更多个股流页面；
    但标题有长度上限，故合并同类、保留最强的一个作代表。
    """
    groups = {}
    for s in sigs:
        groups.setdefault(s["kind"], []).append(s)
    total = len({s["code"] for s in sigs}) or 1
    merged = []
    for kind, items in groups.items():
        items.sort(key=lambda x: -x["score"])
        top = items[0]
        # v0.4.2：base 只用单标的强度，不再叠加"多标的加分"——
        # 否则会与稀有度折扣互相抵消（命中越多反而越容易上标题）。
        base = top["score"]
        merged.append({
            "kind": kind,
            "score": _rarity_score(kind, len({x["code"] for x in items}), base, total),
            "base_score": base,
            "count": len({x["code"] for x in items}),
            "names": [x["name"] for x in items],
            "codes": [x["code"] for x in items],
            "fact": top["fact"],
            "top": top,
        })
    merged.sort(key=lambda x: -x["score"])
    return merged


def _related_line(today: pd.DataFrame, structure_map: dict,
                  sigs: list[dict]) -> list[str]:
    """关联标的行：列出当日涉及异动的全部标的与代码（v0.4.0）。

    作用：雪球内容会分发到"个股流"（对应股票页面），
    标题受长度限制只能放 1~2 个标的，此行列全，
    便于正文命中更多个股页，同时给读者索引。
    纯客观罗列，不含判断。
    """
    if not sigs:
        return []
    seen, items = set(), []
    for s in sorted(sigs, key=lambda x: -x["score"]):
        code = s["code"]
        if code in seen:
            continue
        seen.add(code)
        items.append(f"{s['name']}（{code}）")
        if len(items) >= 12:
            break
    if len(items) < 2:
        return []
    return ["**本文涉及的标的**：" + "、".join(items) + "\n"]


def _title(today: pd.DataFrame, structure_map: dict, data_date: str) -> str:
    """栏目标题：按"当日最异常信号"动态选材（v0.4.0）。

    旧版固定先取份额最大标的一只，导致标题永远"单标的+份额"。
    新版用 _signals 打分，取最强信号作主事实、次强作补充，
    并支持"多标的"聚合表述，使标题随行情变化而变。

    结构：栏目名｜日期：主事实（≤1个标的）+；+ 次事实（可为计数型）
    长度控制在约 30 汉字内，避免手机端截断关键信息。
    """
    ds = f"{data_date[4:6]}月{data_date[6:]}日"
    prev = _load_prev(today, data_date)
    groups = _group_signals(_signals(today, structure_map, prev))

    if not groups:
        return f"期权结构日报｜{ds}：今日全池无达标异动，结构平稳"

    parts = []
    used_names = set()          # 已上标题的标的，避免同一标的重复占位
    used_kinds = set()
    budget = 26                 # 副标题字数预算（手机端约22-26汉字后截断）
    for g in groups:
        if len(parts) >= 2 or budget <= 6:
            break
        if g["kind"] in used_kinds:
            continue
        if g["count"] >= 3:
            txt = f"{g['count']}个标的{g['kind']}"
            if g is groups[0] and g["top"]["name"] not in used_names:
                cand = txt + f"，{g['top']['name']}最显著"
                txt = cand if len(cand) <= budget else txt
                if txt == cand:
                    used_names.add(g["top"]["name"])
        else:
            nm = g["top"]["name"]
            if nm in used_names:
                continue
            # 单标的：优先用信号自带的简写（如"XX远月墙跌破下沿"），
            # 保证压缩后仍保留主语，不出现"跌破下沿"这种无主语句
            short = g["top"].get("short") or g["top"]["fact"]
            txt = short if len(short) <= budget else g["top"]["fact"]
            used_names.add(nm)
        if len(txt) > budget and parts:
            break               # 第一条已占满预算，第二条放不下就停
        parts.append(txt)
        budget -= len(txt) + 1
        used_kinds.add(g["kind"])

    tail = "；".join(parts) if parts else groups[0]["top"]["fact"]
    return f"期权结构日报｜{ds}：{tail}"


def _history_path():
    """features_history.parquet 路径（用于上期对比与历史排名）。"""
    try:
        from common.config import PROJECT_ROOT as _PR
    except Exception:
        from pathlib import Path as _P
        _PR = _P(__file__).resolve().parent.parent.parent
    return _PR / "data" / "features" / "features_history.parquet"


def _load_prev(today: pd.DataFrame, data_date: str):
    """读取上一交易日同数据集（用于"谁变了"对比）。失败返回 None。

    只读历史长表里 date < 当前日期的最后一天，不含任何预测。
    """
    try:
        p = _history_path()
        if not p.exists():
            return None
        h = pd.read_parquet(p)
        h["date"] = h["date"].astype(str)
        prev_dates = sorted(d for d in h["date"].unique() if d < str(data_date))
        if not prev_dates:
            return None
        return h[h["date"] == prev_dates[-1]].copy()
    except Exception:
        return None


def _hook(today: pd.DataFrame, structure_map: dict, data_date: str) -> list[str]:
    """开头钩子：今日最反常的**客观事实**（不预测、不评价、不推荐）。

    只做三件事：找最大背离、给出历史排名、说明为什么值得看。
    全部陈述均为事实描述，无方向判断。
    """
    prev = _load_prev(today, data_date)
    rows = []
    sc_col = today.get("share_chg_5d")
    sc = pd.to_numeric(sc_col, errors="coerce") if isinstance(sc_col, pd.Series) else None
    if sc is None or not sc.notna().any():
        return rows

    # 1) 用信号打分找"今天最异常的是什么"（v0.4.0）
    groups = _group_signals(_signals(today, structure_map, prev))
    if not groups:
        return ["> **今天没有达标异动**：全部标的的份额、IV、墙位置、GEX 与两融"
                "都未触及收录阈值。结构平稳本身也是一种信息。\n"]

    top = groups[0]
    hook = []
    if top["count"] >= 3:
        hook.append(f"**{top['count']} 个标的同现{top['kind']}**"
                    f"，其中 {top['top']['name']} 最显著（{top['top']['fact'].split('，')[-1]}）")
    else:
        hook.append(f"**{top['top']['fact']}**")

    # 份额类信号额外给出价格对比（背离信息量最大）
    name = top["top"]["name"]
    r = today[today["code"].astype(str) == top["top"]["code"]]
    price_v = None
    if len(r):
        price = r.iloc[0].get("ret5")
        price_v = float(price) if not _na(price) else None
    if top["kind"] == "份额异动" and price_v is not None:
        kind = top["top"].get("val", 0)
        has_div = kind * price_v < 0
        hook.append(f"同期价格 {price_v:+.2f}%"
                    + ("，份额与价格方向完全相反" if has_div else ""))
    share_v = top["top"].get("val") if top["kind"] == "份额异动" else None

    # 2) 历史排名（纯客观：这是过去 N 天里第几大）
    rank_txt = ""
    try:
        if share_v is not None:
            p = _history_path()
            if p.exists():
                h = pd.read_parquet(p)
                h["date"] = h["date"].astype(str)
                hist = h[(h["code"].astype(str) == top["top"]["code"])
                         & (h["date"] <= str(data_date))]
                if "share" in hist.columns and len(hist) > 6:
                    hist = hist.sort_values("date")
                    chg = hist["share"].pct_change(5)
                    valid = chg.dropna()
                    if len(valid) >= 5:
                        rank = int((valid.abs() <= abs(share_v)).sum())
                        total = len(valid)
                        if rank == total:
                            rank_txt = f"这是该标的近 {total} 个交易日中**最大**的一次"
                        elif rank >= total - 1:
                            rank_txt = f"排在该标的近 {total} 个交易日的**第二高**"
                        elif rank <= 2:
                            rank_txt = f"在该标的近 {total} 个交易日里属于偏低水平"
    except Exception:
        pass
    has_div = bool(rank_txt) and price_v is not None and share_v * price_v < 0

    if hook:
        body = "；".join(hook)
        if rank_txt:
            body += "，" + rank_txt
        body += "。"
        if has_div:
            body += ("\n>\n> 份额和价格朝相反方向走，通常有两种解释——"
                     "但那是观点，本文只记数据。往下看完整结构，文末有个问题留给你。\n")
        elif top["kind"] == "份额异动":
            body += "\n>\n> 这么大的份额变化不常见，下面把当日全部结构数据列出来，供你自己判断。\n"
        else:
            body += (f"\n>\n> 今天是{top['kind']}最显眼，下面把全部结构数据列出来，"
                     f"供你自己判断。\n")
        rows.append("> **今天最不寻常的一件事**：" + body)
    return rows


def _change_vs_prev(today: pd.DataFrame, data_date: str) -> list[str]:
    """本期 vs 上期：谁变了（纯对比，不含预测）。

    输出形如「上一期 GEX 4 正 1 负，本期 5 正 0 负；科创50 由负转正」。
    无上期数据则整段省略，不编造。
    """
    prev = _load_prev(today, data_date)
    if prev is None or prev.empty:
        return []

    def _gex_counts(df):
        a = df[df.apply(_has_option, axis=1)]
        vals = [x for x in a["near_gex"] if not _na(x)] if len(a) else []
        return (sum(1 for x in vals if float(x) > 0),
                sum(1 for x in vals if float(x) < 0))

    p_pos, p_neg = _gex_counts(prev)
    c_pos, c_neg = _gex_counts(today)
    items = []
    if (p_pos, p_neg) != (c_pos, c_neg) and (p_pos + p_neg):
        items.append(f"GEX 符号分布由 {p_pos} 正 {p_neg} 负 变为 {c_pos} 正 {c_neg} 负")

    # 逐标的找"由负转正/由正转负"
    p_map = {str(x.get("code")): x.get("near_gex") for _, x in prev.iterrows()}
    flips = []
    for _, x in today.iterrows():
        code = str(x.get("code"))
        cur, old = x.get("near_gex"), p_map.get(code)
        if _na(cur) or _na(old):
            continue
        if float(old) <= 0 < float(cur):
            flips.append(f"{x.get('name', '')} 由负转正")
        elif float(old) >= 0 > float(cur):
            flips.append(f"{x.get('name', '')} 由正转负")
    if flips:
        items.append("、".join(flips[:3]))

    # 墙位置变化
    p_wall = {str(x.get("code")): x.get("near_wall_state") for _, x in prev.iterrows()}
    wall_chg = []
    for _, x in today.iterrows():
        code = str(x.get("code"))
        cur, old = _wall_cn(x.get("near_wall_state")), _wall_cn(p_wall.get(code))
        if cur != "—" and old != "—" and cur != old:
            wall_chg.append(f"{x.get('name', '')} 近月由{old}变为{cur}")
    if wall_chg:
        items.append("、".join(wall_chg[:3]))

    if not items:
        return []
    return ["## 和上一期比，什么变了\n",
            "> 只做前后对比，不含预测。\n",
            "- " + "；".join(items) + "。\n"]


def _open_question(today: pd.DataFrame) -> list[str]:
    """文末开放问题：把解释权交给读者，本文不给观点（合规）。

    问题由当日最强背离动态生成；无背离时用通用提问。
    """
    sc_col = today.get("share_chg_5d")
    sc = pd.to_numeric(sc_col, errors="coerce") if isinstance(sc_col, pd.Series) else None
    if sc is None or not sc.notna().any():
        return []
    idx = sc.abs().idxmax()
    r = today.loc[idx]
    share_v = float(sc.loc[idx])
    price = r.get("ret5")
    price_v = float(price) if not _na(price) else None
    name = str(r.get("name", ""))

    L = ["## 留个问题\n"]
    if price_v is not None and share_v * price_v < 0:
        L.append(f"**{name} 份额 5 日 {share_v * 100:+.1f}%，同期价格 {price_v:+.2f}%——"
                 f"份额在增、价格在跌。**\n")
        L.append("这可能有两种完全不同的解释：\n")
        L.append(f"- 一种是配置型资金在左侧分批买入，用份额承接价格下跌；")
        L.append(f"- 另一种是被动资金因为指数成分调整而机械申购，与看法无关。\n")
        L.append("**你怎么看？评论区说说你的判断依据。**\n")
        L.append("（本文只记录结构，不给结论——数据摆在这里，解释权在你。）\n")
    else:
        L.append(f"今日池内份额变化最大的是 {name}（{share_v * 100:+.1f}%）。\n")
        L.append("**你觉得这类份额异动更能反映配置意愿，还是被动申赎？** 欢迎评论区讨论。\n")
        L.append("（本文只记录结构，不给结论。）\n")
    return L


def _summary(today: pd.DataFrame, structure_map: dict, data_date: str) -> list[str]:
    """30秒摘要：当日值得看的事实，全部动态取数。"""
    a = today[today.apply(_has_option, axis=1)]
    L = ["## 30秒摘要", ""]
    if len(a):
        gex = [x for x in a["near_gex"] if not _na(x)]
        if gex:
            pos = sum(1 for x in gex if float(x) > 0)
            neg = sum(1 for x in gex if float(x) < 0)
            L.append(f"- {len(a)} 个期权标的近月 GEX：{pos} 个为正、{neg} 个为负"
                     f"（只表对冲敞口方向，不表涨跌）；")
        outs = [f"{r.get('name', '')}" for _, r in a.iterrows()
                if _wall_cn(r.get("far_wall_state")) in ("跌破下沿", "突破上沿")]
        if outs:
            L.append(f"- 远月持仓墙在区间外：{'、'.join(outs)}（仅位置记录）；")
    _sc_col = today.get("share_chg_5d")
    sc = pd.to_numeric(_sc_col, errors="coerce") if isinstance(_sc_col, pd.Series) else None
    if sc is not None:
        big = today.loc[sc.abs().fillna(0) >= 0.03]
        if len(big):
            vals = sorted(((float(sc.loc[i]), str(r.get("name", "")))
                           for i, r in big.iterrows()), key=lambda x: -abs(x[0]))[:3]
            L.append("- 份额5日异动：" + "、".join(f"{n} {v * 100:+.1f}%" for v, n in vals) + "；")
    L.append(f"- {_margin_brief(structure_map)}；{_rate_brief(data_date)}。")
    L.append("")
    return L


def build_article(today: pd.DataFrame, structure_map: dict, data_date: str) -> str:
    ds = f"{data_date[:4]}-{data_date[4:6]}-{data_date[6:]}"
    n_total = len(today)
    a = today[today.apply(_has_option, axis=1)]
    n_cold = n_total
    if "cold_start" in today.columns and n_total:
        _cs = today["cold_start"].fillna(False).astype(bool)
        n_cold = int(_cs.sum())
    sample_max = 0
    if "sample_days" in today.columns and n_total:
        _sm = pd.to_numeric(today["sample_days"], errors="coerce").max()
        sample_max = int(_sm) if pd.notna(_sm) else 0
    n_margin_ok = sum(1 for st in structure_map.values()
                      if str(st.get("margin_data_status", "")) == "ok")

    L = []
    L.append(f"# {_title(today, structure_map, data_date)}\n")
    # v0.2.1: 数据日期与生成日期明示（跨日生成时说明标题=数据日非运行日）
    from datetime import datetime as _dt
    _now = _dt.now()
    _cross = _now.strftime("%Y%m%d") != str(data_date)
    L.append(f"- 数据日期：{ds}｜生成于：{_now:%Y-%m-%d %H:%M}"
             + ("（跨日生成：标题日期为最新完整数据日，非运行日）" if _cross else "") + "\n")
    L.append("> 本文仅为公开市场数据的客观记录与结构描述，不构成任何投资建议或交易信号。投资有风险，决策需独立。\n")

    # v0.3.0：开头钩子——今日最反常的客观事实（提升打开后的停留与转发）
    L.extend(_hook(today, structure_map, data_date))

    # v0.4.0：关联标的行——雪球内容会分发到个股流页面，
    # 标题受长度限制只放最显著 1~2 个标的，此行列全便于命中更多个股页。
    _sigs = _signals(today, structure_map, _load_prev(today, data_date))
    L.extend(_related_line(today, structure_map, _sigs))

    # 30秒摘要（放方法之前，读者先抓住看点）
    L.extend(_summary(today, structure_map, data_date))

    # 今日异动榜（表格卡片，另有同名PNG供传播）
    L.append("## 今日异动榜\n")
    rows = _movers(today, structure_map)
    if rows:
        L.append("| 标的 | 指标 | 数值 | 状态 |")
        L.append("|---|---|---|---|")
        for x in rows:
            L.append(f"| {x['标的']} | {x['指标']} | {x['数值']} | {x['状态']} |")
        L.append("")
        L.append("> 仅客观记录，不构成建议。收录阈值：份额|5日变化|≥3%、持仓墙在区间外、近月IV日变化≥3个百分点。\n")
    else:
        L.append("今日无达到收录阈值的异动，各标的结构见下文分项记录。\n")

    L.append("## 一、数据范围与方法\n")
    L.append(f"本文基于 {ds} 收盘后沪深交易所股票期权公开数据及现货行情，覆盖 {n_total} 个 ETF 标的"
             f"（其中 {len(a)} 个有自身期权）。所有指标均为客观计算结果；历史样本目前最多 {sample_max} 个交易日，"
             f"{'处于冷启动阶段，历史分位类统计不具意义，本文不作任何分位回归或均值回归推断' if n_cold else '部分统计已具备样本基础'}。"
             "缺失数据以「—」标注，不做填充或反推。\n")

    # 利率口径与来源（与日报同口径，简版）
    try:
        from common.risk_free import get_rate_state
        rs = get_rate_state(str(data_date))
        _st = {"estimated": "系统估算理论利率（未取到真实利率）",
               "unverified": "真实利率但未通过交叉验证（仅供参考）",
               "verified": "真实利率且已通过交叉验证"}.get(rs.get("status"), "未知")
        L.append(f"**利率口径**：{_st}，取值 {rs.get('rate_used_pct', 0.0):.4f}%（年化）。"
                 "抓取源为中债国债收益率曲线（中央国债登记结算公司/财政部），"
                 "交叉验证源为中国货币网 Shibor（全国银行间同业拆借中心/外汇交易中心）。"
                 "本文只标注利率口径，不因此调整已发布指标的计算参数。\n")
        # 真实性百分比（数据质量指标，纯客观，与日报/评分卡同口径）
        from common.risk_free import authenticity_summary, format_authenticity_line
        L.append(f"**{format_authenticity_line(authenticity_summary())}**。"
                 "该比例度量历史计算中真实验证利率的覆盖程度，属数据质量说明，不构成任何判断。\n")
    except Exception:
        pass

    # 统一数据说明（估算/缺失/披露时点），与日报同口径。
    try:
        from common.data_note import build_data_note
        L.extend(build_data_note(str(data_date)))
    except Exception:
        pass

    # v0.3.0：与上一期对比（谁变了），驱动"追更"型关注。
    # 位置：数据说明之后、分项指标之前——读者看完口径再看变化，符合阅读顺序。
    L.extend(_change_vs_prev(today, data_date))

    L.append("## 二、波动率定价记录\n")
    if len(a):
        L.append("各标的近月/远月平值隐含波动率（IV）及近月较前一日变化如下（客观记录，不作方向解读）：\n")
        for _, r in a.iterrows():
            st = structure_map.get(str(r.get("code", "")), {})
            chg = st.get("near_atm_iv_chg_1d")
            L.append(f"- {r.get('name', '')}（{r.get('code', '')}）：近月 IV {_iv(r.get('near_atm_iv'))}"
                     f"（较前一日 {_pct2(chg)}）；远月 IV {_iv(r.get('far_atm_iv'))}；"
                     f"近月偏斜 {_num(r.get('near_skew'), 3)}，近月 PCR {_num(r.get('near_pcr'), 2)}")
        L.append("")
        L.append("做市商 gamma 敞口（GEX）符号：" +
                 "；".join(f"{r.get('name', '')}近月{_gex_sign(r.get('near_gex'))}" for _, r in a.iterrows()) +
                 "。正负仅表对冲敞口方向，本文不据此给出操作结论。\n")
    else:
        L.append("当日无自身期权标的纳入观察。\n")

    L.append("## 三、持仓墙位置记录\n")
    if len(a):
        L.append("以持仓最集中的行权价作为「墙」，价格相对位置如下（仅描述位置，不预测涨跌）：\n")
        for _, r in a.iterrows():
            L.append(f"- {r.get('name', '')}：近月 {_wall_cn(r.get('near_wall_state'))}"
                     f"｜远月 {_wall_cn(r.get('far_wall_state'))}")
        L.append("")
    else:
        L.append("当日无持仓墙位置记录。\n")

    L.append("## 四、资金面客观记录（两融与份额）\n")
    margin_lines = []
    share_lines = []
    for _, r in today.iterrows():
        st = structure_map.get(str(r.get("code", "")), {})
        d5 = st.get("margin_deleverage_5d")
        if not _na(d5):
            rb = st.get("margin_repay_buy_ratio")
            extra = f"，偿还/买入 {_num(rb, 2)}" if not _na(rb) else ""
            margin_lines.append(f"- {r.get('name', '')}：融资余额5日 {_pct1(d5)}{extra}")
        sc = r.get("share_chg_5d")
        if not _na(sc) and abs(float(sc)) >= 0.03:
            share_lines.append(f"- {r.get('name', '')}：份额5日 {_pct1(sc)}")
    if margin_lines:
        L.append("两融（融资余额较5个交易日前的存量变化，客观记录）：\n")
        # 观察池合计（客观汇总，数据齐才显示；余额单位元→亿元）
        try:
            _mb = pd.to_numeric(today.get("margin_balance"), errors="coerce")
            _d5s = pd.to_numeric(today.get("margin_deleverage_5d"), errors="coerce")
            if _mb is not None and _mb.notna().sum() >= 2:
                _tot = float(_mb.sum()) / 1e8
                _n5 = int(_d5s.notna().sum()) if _d5s is not None else 0
                _med = f"{float(_d5s.median()) * 100:+.1f}%" if _n5 else "—"
                L.append(f"- 观察池合计：融资余额 {_tot:.0f} 亿元（{_mb.notna().sum()} 个标的有数据），"
                         f"余额5日变化中位数 {_med}（{_n5} 个标的可算）")
        except Exception:
            pass
        L.extend(margin_lines[:8])
        L.append("")
    else:
        L.append("当日两融数据不可用（无文件/历史不足），不作资金面描述。\n")
    if share_lines:
        L.append("份额申赎（5日口径，|变化|≥3% 者列示）：\n")
        L.extend(share_lines[:8])
        L.append("")

    L.append("## 五、数据质量说明\n")
    L.append(f"- 冷启动标的 {n_cold}/{n_total}，样本最多 {sample_max} 天，分位类指标不可用；")
    L.append(f"- 两融数据 {n_margin_ok}/{len(structure_map)} 个标的可用，其余为无文件/历史不足，非数值为零；")
    L.append("- 两融按交易所节奏披露：上交所于次一交易日开市前公布前一交易日数据"
             "（细则第51条），深交所更晚，故当日两融需次日方可获得；"
             "本文按实际可得日期记录，未做填充。\n")

    # 术语白话（只表结构，不表涨跌）
    L.append("## 六、术语白话\n")
    L.append("- **GEX**：做市商 gamma 敞口方向，只表对冲方向，不表涨跌；")
    L.append("- **持仓墙**：持仓最集中的行权价，只表位置，不表突破意义；")
    L.append("- **PCR**：看跌/看涨期权持仓比，只表结构；")
    L.append("- **IV**：期权价格隐含的预期波动幅度，只表保险费贵贱，不表方向。\n")

    L.append("## 七、边界声明\n")
    L.append("本文只记录「是什么」，不回答「会怎样」「该怎么做」。不含方向判断、买卖建议、价格预测；"
             "所有数值可于交易所公开渠道复核。市场结构描述不等于未来走势，请勿将本文作为投资决策依据。\n")

    # v0.3.0：文末开放问题（把解释权交给读者，本文不给观点，合规且驱动评论）
    L.extend(_open_question(today))

    # 关注理由（合规钩子：连续跟踪，无付费诱导）
    L.append("## 关注理由\n")
    L.append(f"「期权结构日报」每日收盘后记录期权结构，两融数据按交易所节奏次日补齐。"
             f"本号正在从零建立历史库（今天是第 {sample_max} 个交易日），"
             "关注后可连续查看同一标的的 IV、PCR、GEX 与持仓墙位置变化。只记录结构，不做方向判断。\n")
    L.append("**投资有风险，入市需谨慎。**\n")
    return "\n".join(L)