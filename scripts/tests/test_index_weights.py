"""指数成分股权重抓取的回归测试（2026-11-29 用户提供数据源）。

锁住三件事：
1. 官方下载地址与校验逻辑（OLE2 文件头、最小字节、重试）
2. 权重解析正确（300/50/500/50 只、权重合计≈100%）
3. 创业板指不在中证体系，必须显式提示"需手动"而不是静默跳过
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]


def _load():
    p = _ROOT / "code" / "fetch_index_weights.py"
    if str(_ROOT / "code") not in sys.path:
        sys.path.insert(0, str(_ROOT / "code"))
    spec = importlib.util.spec_from_file_location("_t_fiw", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t_fiw"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_target_indices_cover_a_region_etfs():
    """抓取清单须覆盖 A 区 5 个标的对应的主要指数（除创业板指）。"""
    m = _load()
    codes = set(m.CSI_INDICES.keys())
    for need in ("000300", "000016", "000905", "000688"):
        assert need in codes, f"缺指数 {need}"


def test_chinext_declared_manual_not_silently_skipped():
    """创业板指须显式声明为需手动，不能静默跳过。"""
    m = _load()
    assert "399006" in m.MANUAL_INDICES
    why = m.MANUAL_INDICES["399006"]
    assert "深证" in why, "须说明创业板指由深证信息发布"


def test_url_template_uses_correct_host():
    """下载域名必须是实测可用的 oss-ch.csindex.com.cn。

    踩过的坑：csi-web-dev.oss-cn-shanghai-finance-1-pub 全 403，
    真实域名是 oss-ch.csindex.com.cn。
    """
    m = _load()
    assert "oss-ch.csindex.com.cn" in m.URL_TMPL
    assert "csi-web-dev" not in m.URL_TMPL


def test_ole2_magic_defined():
    """OLE2 文件头须正确定义，用于识别真假 xls。"""
    m = _load()
    assert m.OLE2_MAGIC == bytes([0xD0, 0xCF, 0x11, 0xE0,
                                 0xA1, 0xB1, 0x1A, 0xE1])


def test_parse_weights_structure(tmp_path):
    """解析须产出 date/index_code/stock_code/stock_name/weight 五列。"""
    m = _load()
    latest = _ROOT / "data" / "index_weights" / "latest" / "000300.xls"
    if not latest.exists():
        pytest.skip("未下载指数权重文件，跳过")
    df = m.parse_weights(latest)
    assert df is not None, "解析失败"
    for col in ("date", "index_code", "stock_code", "stock_name", "weight"):
        assert col in df.columns, f"缺列 {col}"
    assert len(df) > 100, f"行数异常: {len(df)}"


def test_parse_weights_total_is_100pct():
    """权重合计须接近 100%（数据完整性校验）。"""
    m = _load()
    for code in ("000300", "000016", "000905", "000688"):
        p = _ROOT / "data" / "index_weights" / "latest" / f"{code}.xls"
        if not p.exists():
            continue
        df = m.parse_weights(p)
        assert df is not None
        total = df["weight"].sum()
        assert 99.0 <= total <= 101.0, f"{code} 权重合计 {total:.2f}% 异常"


def test_parse_weights_expected_counts():
    """成分股数量须与指数规则一致。"""
    m = _load()
    expect = {"000300": 300, "000016": 50, "000905": 500, "000688": 50}
    for code, n in expect.items():
        p = _ROOT / "data" / "index_weights" / "latest" / f"{code}.xls"
        if not p.exists():
            continue
        df = m.parse_weights(p)
        assert df is not None
        assert len(df) == n, f"{code} 应为 {n} 只，实得 {len(df)}"


def test_diff_detects_added_and_removed():
    """diff 须识别调进与调出。"""
    m = _load()
    import pandas as pd
    prev = pd.DataFrame({
        "stock_code": ["000001", "000002", "000003"],
        "weight": [1.0, 2.0, 3.0],
    })
    cur = pd.DataFrame({
        "stock_code": ["000001", "000003", "000004"],
        "weight": [1.0, 3.0, 2.5],
    })
    d = m.diff_weights(prev, cur)
    assert [x[0] for x in d["added"]] == ["000004"]
    assert [x[0] for x in d["removed"]] == ["000002"]
    assert d["changed"] == []


def test_diff_detects_weight_changes():
    """diff 须识别权重变动（≥0.05 百分点）。"""
    m = _load()
    import pandas as pd
    prev = pd.DataFrame({"stock_code": ["A"], "weight": [1.00]})
    cur = pd.DataFrame({"stock_code": ["A"], "weight": [1.20]})
    d = m.diff_weights(prev, cur)
    assert len(d["changed"]) == 1
    assert abs(d["changed"][0][3] - 0.2) < 1e-9


def test_download_has_retry():
    """下载须带重试（实测单次超时率约 50%）。"""
    src = (_ROOT / "code" / "fetch_index_weights.py").read_text(encoding="utf-8")
    assert "for attempt in range(3)" in src
    assert "重试3次" in src


def test_bat_entry_exists():
    """须提供 BAT 入口，与两融脚本并列。"""
    bats = list(_ROOT.glob("*.bat"))
    names = [b.name for b in bats]
    assert any("指数权重" in n for n in names), f"缺 BAT 入口，现有: {names}"


# ---------- 国证格式（创业板指）----------

def test_parse_cnindex_format(tmp_path):
    """须支持国证 6 列格式（创业板指）。

    国证格式列：日期/样本代码/样本简称/所属行业/总市值/权重
    中证格式列：日期/指数代码/指数名称/.../成份券代码/成份券名称/.../权重
    两者名称与代码所在列位置不同，必须按表头智能识别。
    """
    import pandas as pd
    m = _load()
    # 构造国证格式
    df = pd.DataFrame({
        "日期": ["2026-10-30"] * 3,
        "样本代码": ["300750", "300308", "300502"],
        "样本简称": ["宁德时代", "中际旭创", "新易盛"],
        "所属行业": ["工业", "信息技术", "信息技术"],
        "总市值(亿元)": [1000.0, 800.0, 400.0],
        "权重（%）": [14.46, 11.39, 5.81],
    })
    p = tmp_path / "399006_cons.xlsx"
    df.to_excel(p, index=False)
    r = m.parse_weights(p)
    assert r is not None, "国证格式解析失败"
    assert list(r["stock_code"]) == ["300750", "300308", "300502"]
    assert list(r["stock_name"]) == ["宁德时代", "中际旭创", "新易盛"]
    assert abs(r["weight"].sum() - 31.66) < 0.01


def test_parse_csi_format_still_works(tmp_path):
    """中证 10 列格式不能被国证分支破坏。"""
    import pandas as pd
    m = _load()
    cols = ["日期Date", "指数代码 Index Code", "指数名称 Index Name",
            "指数英文名称Index Name(Eng)", "成份券代码Constituent Code",
            "成份券名称Constituent Name", "成份券英文名称Constituent Name(Eng)",
            "交易所Exchange", "交易所英文名称Exchange(Eng)", "权重(%)weight"]
    df = pd.DataFrame([
        ["20261030", "000300", "沪深300", "CSI 300", "000001",
         "平安银行", "Ping An", "深圳证券交易所", "SZSE", 0.498],
        ["20261030", "000300", "沪深300", "CSI 300", "000002",
         "万科A", "Vanke", "深圳证券交易所", "SZSE", 0.096],
    ], columns=cols)
    p = tmp_path / "000300closeweight.xls"
    df.to_excel(p, index=False)
    r = m.parse_weights(p)
    assert r is not None
    assert list(r["stock_code"]) == ["000001", "000002"]
    assert list(r["stock_name"]) == ["平安银行", "万科A"]


def test_manual_dir_declared():
    """须声明手动目录，供无法自动抓取的指数使用。"""
    m = _load()
    assert m.MANUAL_DIR.name == "manual"
    assert "399006" in m.MANUAL_INDICES


def test_find_manual_file_multiple_names(tmp_path, monkeypatch):
    """手动文件须支持多种命名（国证默认名带空格和序号）。"""
    m = _load()
    monkeypatch.setattr(m, "MANUAL_DIR", tmp_path)
    # 国证实际下载默认名形如 "399006_cons (4).xlsx"
    (tmp_path / "399006_cons (4).xlsx").write_bytes(b"PK\x03\x04")
    f = m.find_manual_file("399006")
    assert f is not None, "未能识别国证默认文件名"
    assert "399006" in f.name


def test_all_five_indices_parse_if_present():
    """5 个指数（含创业板指）若已下载，须都能解析且权重合计≈100%。"""
    m = _load()
    latest = _ROOT / "data" / "index_weights" / "latest"
    expect = {"000300": 300, "000016": 50, "000905": 500,
              "000688": 50, "399006": 100}
    checked = 0
    for code, n in expect.items():
        p = None
        for suf in (".xls", ".xlsx"):
            c = latest / f"{code}{suf}"
            if c.exists():
                p = c
                break
        if p is None:
            continue
        df = m.parse_weights(p)
        assert df is not None, f"{code} 解析失败"
        assert len(df) == n, f"{code} 应 {n} 只，实得 {len(df)}"
        total = df["weight"].sum()
        assert 99.0 <= total <= 101.0, f"{code} 权重合计 {total:.2f}% 异常"
        checked += 1
    if checked == 0:
        pytest.skip("未下载指数权重文件")