"""fetch_index_weights.py — 指数成分股权重抓取与调样检测（v0.1.1）

背景（用户 2026-11-29 提供）：
    用户从中证指数官网手动下载了 000300closeweight.xls，确认这是官方权威数据。
    经浏览器实测，真实下载域名是 `oss-ch.csindex.com.cn`（不是 csi-web-dev），
    提供带权重的 xls 文件。本脚本把它自动化。

为什么需要这份数据：
    1. 指数调样（5月/11月定期调整）会让跟踪该指数的 ETF 发生**机械申赎**，
       污染份额信号。现有 03 的「份额≥30%提示」只能事后发现异常，
       有了调样名单就能**事前标记事件窗口**。
    2. 成分股权重可用于控制「成分变动」这个混杂。

能抓的指数（实测 200 OK）：
    000300 沪深300 ✅
    000016 上证50  ✅
    000905 中证500 ✅
    000688 科创50  ✅

抓不到的：
    399006 创业板指 —— 该指数由**深证信息**发布，不在中证体系，
    中证 OSS 路径下不存在（实测 404，尝试多种代码后缀均失败）。
    需另找深证信息来源，或手动放入。

用法：
    python code/fetch_index_weights.py                 # 抓最新
    python code/fetch_index_weights.py --dry-run       # 只报告不写盘
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Optional

SCRIPT_VERSION = "0.1.1"

_SCRIPT_DIR = Path(__file__).resolve().parent
_ROOT_ENV = os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_ROOT_ENV) if _ROOT_ENV else _SCRIPT_DIR.parent
OUT_DIR = PROJECT_ROOT / "data" / "index_weights"

# 实测可下载的中证指数（代码 → 名称）
CSI_INDICES = {
    "000300": "沪深300",
    "000016": "上证50",
    "000905": "中证500",
    "000688": "科创50",
}

# 已知抓不到、需手动处理的指数（写进报告，不静默跳过）
MANUAL_INDICES = {
    "399006": "创业板指（深证/国证发布，不在中证体系）",
}

# 手动目录：用户自行下载的文件放这里
# 创业板指实测需从国证指数官网手动下载（Vue 动态下载按钮无法自动抓）
MANUAL_DIR = OUT_DIR / "manual"

# 手动文件命名：接受多种写法
MANUAL_NAME_PATTERNS = [
    "{code}closeweight.xls", "{code}closeweight.xlsx",
    "{code}.xls", "{code}.xlsx",
    "{code}_cons.xlsx", "{code}_cons (4).xlsx",   # 国证实际下载默认名
    "{code}cons.xls", "{code}cons.xlsx",
]

URL_TMPL = ("https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/"
            "file/autofile/closeweight/{code}closeweight.xls")

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    "Referer": "https://www.csindex.com.cn/",
}

# OLE2 文件头（真 .xls）：D0 CF 11 E0 A1 B1 1A E1
OLE2_MAGIC = bytes([0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1])
MIN_BYTES = 5_000

MODULE_INFO = {
    "name": "fetch_index_weights.py",
    "version": SCRIPT_VERSION,
    "inputs": ["https://oss-ch.csindex.com.cn/.../{code}closeweight.xls"],
    "outputs": [
        "data/index_weights/{code}_closeweight_{date}.xls",
        "data/index_weights/latest/{code}.xls",
        "data/index_weights/index_events.md",
    ],
    "key_functions": ["fetch_one", "parse_weights", "diff_weights",
                      "_latest_snapshot", "_write_index_events", "main"],
    "preserved_features": [
        "只抓中证体系指数，创业板指标注为需手动",
        "校验 OLE2 文件头，防止把错误页存成 xls",
        "diff 上一份权重，生成调进/调出/权重变动事件",
    ],
    "known_pitfalls": [
        "399006 创业板指不在中证 OSS 路径下，各种代码后缀均 404",
        "中证只发布 closeweight（带权重）与 cons（仅名单）两类文件",
        "定期调样在 5 月/11 月下旬公告、6 月/12 月第二周五后生效",
        "v0.1.1(接线2)：归档前解析旧 latest 表留底，diff_weights 结果追加写 "
        "index_events.md（兑现 outputs 声明）；只记录不参与判定，失败不阻塞归档；"
        "dry-run 不写事件；首次归档无基线只记说明",
    ],
}


def _download(code: str, dst: Path) -> tuple:
    """下载单个指数文件。返回 (ok, msg)。

    v0.1.1：大文件（沪深300 72KB、中证500 117KB）首次请求易超时，
    加重试（3 次、超时 30s→60s 递增）。实测单次超时率约 50%。
    """
    url = URL_TMPL.format(code=code)
    last_err = ""
    for attempt in range(3):
        timeout = 30 + attempt * 15
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
            if len(data) < MIN_BYTES:
                last_err = f"文件过小（{len(data)} 字节）"
                continue
            if not data.startswith(OLE2_MAGIC):
                last_err = f"非 OLE2（头 {data[:16].hex()}）"
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
            md5 = hashlib.md5(data).hexdigest()[:12]
            retry = f"（第{attempt+1}次成功）" if attempt else ""
            return True, f"{len(data)} 字节 md5={md5}{retry}"
        except Exception as e:
            last_err = str(e)
    return False, f"下载失败（重试3次）: {last_err}"


def parse_weights(path: Path) -> Optional["object"]:
    """解析成分股权重文件，**同时支持中证与国证两种格式**。

    中证格式（closeweight.xls，10 列）：
        第0列 日期 | 1 指数代码 | 2 指数名称 | ... |
        4 成份券代码 | 5 成份券名称 | ... | 7 交易所 | ... | 末列 权重(%)

    国证格式（399006_cons.xlsx，6 列）：
        0 日期 | 1 样本代码 | 2 样本简称 | 3 所属行业 |
        4 总市值(亿元) | 5 权重(%)

    两格式共同点：第0列日期、第1列股票代码、第2列名称、末列权重。
    差异：中证把名称放第5列、国证放第2列。故按表头智能判断。
    """
    try:
        import pandas as pd
    except Exception:
        return None

    # 先读表头文字判断格式
    df = None
    for eng in ("xlrd", "openpyxl"):
        try:
            df = pd.read_excel(path, header=0, engine=eng)
            break
        except Exception:
            continue
    if df is None:
        return None

    cols = [str(c) for c in df.columns]
    ncol = df.shape[1]
    if ncol < 4:
        return None

    # 判断格式：中证表头含 "成份券"，国证含 "样本"
    hdr = " ".join(cols)
    is_csi = ("成份券" in hdr) or ("Constituent" in hdr)
    is_cn = ("样本代码" in hdr) or ("样本简称" in hdr)

    if is_csi:
        code_i, name_i = 4, 5
        date_i, idxcode_i = 0, 1
    elif is_cn:
        code_i, name_i = 1, 2
        date_i, idxcode_i = 0, None
    else:
        # 无法识别表头，按列数兜底：10列按中证、6列按国证
        if ncol >= 10:
            code_i, name_i, date_i, idxcode_i = 4, 5, 0, 1
        else:
            code_i, name_i, date_i, idxcode_i = 1, 2, 0, None

    out = pd.DataFrame({
        "date": df.iloc[:, date_i].astype(str),
        "stock_code": (df.iloc[:, code_i].astype(str)
                       .str.replace(r"\.0$", "", regex=True).str.zfill(6)),
        "stock_name": df.iloc[:, name_i].astype(str),
    })
    if idxcode_i is not None:
        out["index_code"] = df.iloc[:, idxcode_i].astype(str).str.zfill(6)
    # 交易所：中证有，国证没有（用代码首位推断）
    ex_i = None
    for i, c in enumerate(cols):
        if "交易所" in c or "Exchange" in c:
            ex_i = i
            break
    if ex_i is not None:
        out["exchange"] = df.iloc[:, ex_i].astype(str)
    else:
        # 国证无交易所列：6开头=沪，0/3开头=深
        out["exchange"] = out["stock_code"].apply(
            lambda c: "上海证券交易所" if c.startswith("6")
            else ("深圳证券交易所" if c[:1] in ("0", "3") else ""))

    # 权重列：优先找表头含"权重"或"weight"的列，否则取最后一列
    w_i = None
    for i, c in enumerate(cols):
        if "权重" in c or "weight" in c.lower():
            w_i = i
            break
    if w_i is None:
        w_i = ncol - 1
    out["weight"] = pd.to_numeric(df.iloc[:, w_i], errors="coerce")

    return out.dropna(subset=["stock_code"])


def find_manual_file(code: str) -> Optional[Path]:
    """在 manual 目录里按多种命名找手动下载的文件。"""
    if not MANUAL_DIR.exists():
        return None
    for pat in MANUAL_NAME_PATTERNS:
        p = MANUAL_DIR / pat.format(code=code)
        if p.exists():
            return p
    # 兜底：目录下任何以该代码开头的文件
    for p in sorted(MANUAL_DIR.glob(f"{code}*")):
        if p.suffix.lower() in (".xls", ".xlsx"):
            return p
    return None


def diff_weights(prev, cur) -> dict:
    """比较两份权重表，返回调进/调出/权重变动。"""
    if prev is None or cur is None:
        return {}
    p = dict(zip(prev["stock_code"], prev["weight"]))
    c = dict(zip(cur["stock_code"], cur["weight"]))
    added = [(k, c[k]) for k in c if k not in p]
    removed = [(k, p[k]) for k in p if k not in c]
    changed = []
    for k in set(p) & set(c):
        d = (c[k] or 0) - (p[k] or 0)
        if abs(d) >= 0.05:          # 权重变动 ≥0.05 个百分点才记
            changed.append((k, p[k], c[k], d))
    return {"added": added, "removed": removed, "changed": sorted(
        changed, key=lambda x: -abs(x[3]))}


def _latest_snapshot(latest_dir: Path, code: str):
    """读取 latest 目录里该指数当前的权重表（.xls/.xlsx 两种后缀）。

    用于在覆盖前留一份旧表，供 diff_weights 对比。读不到返回 None。
    """
    for suf in (".xls", ".xlsx"):
        p = latest_dir / f"{code}{suf}"
        if p.exists():
            try:
                return parse_weights(p)
            except Exception:
                return None
    return None


def _write_index_events(records: list, stamp: str) -> Path:
    """把本次归档检测到的调样事件追加写入 index_events.md。

    records: [(code, name, diff_dict_or_None, note), ...]
    - diff 为 None：首次归档，无对比基线；
    - diff 三类均空：无调样事件；
    - 否则逐条列出调进/调出/权重变动（≥0.05pp）。
    只做记录，不参与任何信号判定。文件不存在时先写标题头。
    """
    out = OUT_DIR / "index_events.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    if not out.exists():
        lines += ["# 指数调样事件记录",
                  "",
                  "由 fetch_index_weights.py 在每次归档时自动追加；"
                  "仅供观测，不参与信号判定。",
                  ""]
    lines += [f"## {stamp}", ""]
    for code, name, d, note in records:
        lines.append(f"### {code} {name}")
        if note:
            lines.append(f"- {note}")
        elif d is None:
            lines.append("- 首次归档，无对比基线，未检测调样。")
        elif not (d["added"] or d["removed"] or d["changed"]):
            lines.append("- 与上一份权重相比无调样事件。")
        else:
            if d["added"]:
                items = "、".join(f"{k}({w:.2f}%)" for k, w in d["added"])
                lines.append(f"- 调进 {len(d['added'])} 只：{items}")
            if d["removed"]:
                items = "、".join(f"{k}({w:.2f}%)" for k, w in d["removed"])
                lines.append(f"- 调出 {len(d['removed'])} 只：{items}")
            if d["changed"]:
                lines.append(f"- 权重变动 ≥0.05pp 共 {len(d['changed'])} 只"
                             "（前 10，按变动幅度降序）：")
                for k, p, c, delta in d["changed"][:10]:
                    lines.append(f"  - {k}: {p:.2f}% → {c:.2f}%"
                                 f"（{delta:+.2f}pp）")
        lines.append("")
    with out.open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="抓取中证指数成分股权重")
    ap.add_argument("--dry-run", action="store_true", help="只报告不写盘")
    ap.add_argument("--codes", default="", help="逗号分隔的指数代码，默认全部")
    args = ap.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    codes = ([c.strip() for c in args.codes.split(",") if c.strip()]
             if args.codes else list(CSI_INDICES.keys()))

    print(f"[指数权重] 目标 {len(codes)} 个: {codes}")
    print(f"输出目录: {OUT_DIR}")
    print()

    results = []
    for code in codes:
        name = CSI_INDICES.get(code, code)
        tmp = OUT_DIR / f"{code}_closeweight_latest_tmp.xls"
        ok, msg = _download(code, tmp)
        print(f"  {code} {name:8s} {'OK ' if ok else 'FAIL'} {msg}")
        results.append((code, name, ok, msg))
        if not ok and tmp.exists():
            tmp.unlink()

    # 手动处理的指数：检查 manual 目录是否已有文件
    manual_found = {}
    for code, why in MANUAL_INDICES.items():
        if args.codes and code not in codes:
            continue
        f = find_manual_file(code)
        if f:
            manual_found[code] = f
            print(f"  {code} {why} —— 已找到手动文件: {f.name}")
        else:
            print(f"  {code} {why} —— **缺手动文件**（放入 {MANUAL_DIR}）")

    n_ok = sum(1 for _, _, ok, _ in results if ok)
    print()
    print(f"[自动抓取] 成功 {n_ok}/{len(results)}｜手动 {len(manual_found)} 个")

    if args.dry_run:
        for code, _, ok, _ in results:
            t = OUT_DIR / f"{code}_closeweight_latest_tmp.xls"
            if t.exists():
                t.unlink()
        print("[dry-run] 未写盘，结束")
        return 0

    # 归档 + 更新 latest
    latest_dir = OUT_DIR / "latest"
    latest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d")

    # 接线2（v0.1.1）：覆盖 latest 前先解析旧表留底，供调样事件对比
    prev_map = {}
    for code, name, ok, _ in results:
        if ok:
            prev_map[code] = _latest_snapshot(latest_dir, code)
    for code in manual_found:
        prev_map[code] = _latest_snapshot(latest_dir, code)

    event_records = []
    for code, name, ok, _ in results:
        tmp = OUT_DIR / f"{code}_closeweight_latest_tmp.xls"
        if not ok or not tmp.exists():
            continue
        archived = OUT_DIR / f"{code}_closeweight_{stamp}.xls"
        shutil.move(str(tmp), str(archived))
        shutil.copy2(archived, latest_dir / f"{code}.xls")
        print(f"  [归档] {archived.name}")
        cur = parse_weights(archived)
        prev = prev_map.get(code)
        d = diff_weights(prev, cur) if (prev is not None
                                       and cur is not None) else None
        note = None
        if prev is None:
            note = "首次归档，无对比基线，未检测调样。"
        elif cur is None:
            note = "新表解析失败，未检测调样。"
        event_records.append((code, name, d, note))

    # 手动文件：解析校验后复制到 latest 供统一读取
    for code, src in manual_found.items():
        df = parse_weights(src)
        if df is None or len(df) == 0:
            print(f"  [警告] {code} 手动文件解析失败: {src.name}")
            continue
        total = df["weight"].sum()
        ok_w = 99.0 <= total <= 101.0
        print(f"  [手动] {code} 解析 {len(df)} 只，权重合计 {total:.2f}%"
              + ("" if ok_w else " ⚠权重合计异常"))
        dst = latest_dir / f"{code}.xls"
        if src.suffix.lower() == ".xlsx":
            # 统一存成 .xlsx 后缀以免 openpyxl 误判，仍可被 parse_weights 读
            dst = latest_dir / f"{code}.xlsx"
            if (latest_dir / f"{code}.xls").exists():
                (latest_dir / f"{code}.xls").unlink()
        shutil.copy2(src, dst)
        print(f"  [归档] {dst.name}")
        prev = prev_map.get(code)
        d = diff_weights(prev, df) if prev is not None else None
        note = None if prev is not None else "首次归档，无对比基线，未检测调样。"
        event_records.append((code, MANUAL_INDICES.get(code, code), d, note))

    # 接线2（v0.1.1）：调样事件追加记录（只记录，不参与判定；失败不阻塞归档）
    if event_records:
        try:
            ev = _write_index_events(event_records, stamp)
            print(f"  [事件] 调样记录已追加: {ev}")
        except Exception as e:
            print(f"  [警告] 事件记录写入失败（不影响归档）: {e}")

    print()
    print("[提示] 解析与调样检测需 pandas+xlrd/openpyxl。")
    return 0


if __name__ == "__main__":
    sys.exit(main())