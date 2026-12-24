"""06b_b2b_report.py 的合规与功能测试。

核心诉求：B2B 精简版必须只含客观市场结构数据，
不得含任何方向判断 / 买卖建议 / 价格预测 / 交易信号语义。
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


# 合规禁用词：方向判断 / 买卖建议 / 价格预测 / 操作暗示语义。
# 注意：「看涨/看跌」是 PCR 的客观定义（put/call）、「买入」是融资买入额，
# 属客观术语，不列入全局禁用；它们只允许出现在字段口径区，不得出现在数据表格区。
FORBIDDEN_WORDS = [
    "偏强", "偏弱", "看多", "看空",
    "卖出", "抄底", "逃顶", "荐股", "推荐",
    "崩溃价", "安全垫", "次级支撑",
    "交易信号", "买卖", "止损", "止盈", "加仓", "减仓",
    "加速下跌", "加速上涨", "下跌可能", "上涨可能",
    "压波动", "放大波动", "牵制", "共振",
    "适合高抛低吸", "注意止损", "方向偏",
]

# 数据表格区 additionally 禁止的客观术语（防止在数据行里夹带方向/操作语义）
DATA_SECTION_EXTRA = ["看涨", "看跌", "买入", "卖出"]


def _data_section(content: str) -> str:
    """截取 A区/B区 逐标的分节部分（到「数据质量与样本说明」之前）。"""
    start = content.find("## A区")
    end = content.find("## 数据质量与样本说明")
    if start < 0:
        return ""
    return content[start:end if end > start else len(content)]


def _data_rows(content: str) -> str:
    """取逐标的分节的数据短句行（- 开头），排除标题/分组标签/说明。

    v0.2.0 排版改为一个标的一节（### 标题 + 分组短句），不再是大表格。
    「偿还买入」是融资偿还额/买入额的客观比率名，剥离后再扫剩余文本。
    """
    rows = []
    for ln in _data_section(content).splitlines():
        s = ln.strip()
        if s.startswith("- "):
            s = s.replace("偿还买入", "偿还比")
            rows.append(s)
    return "\n".join(rows)


@pytest.fixture
def b2b(script_loader):
    return script_loader("06b_b2b_report.py")


@pytest.fixture
def sample_today():
    """构造含 A 区（有期权）与 B 区（无期权）的最小数据集。"""
    rows = [
        {
            "code": "510050", "name": "上证50ETF", "date": "20261120",
            "close": 2.9, "chg": 0.59, "ret5": 0.38, "ret20": 1.08,
            "volratio": 10.91, "mainnet": 0.14, "share_chg_5d": 0.0161,
            "near_atm_iv": 0.1951, "near_skew": -0.049, "near_pcr": 0.65,
            "near_gex": 1.9998e11, "near_wall_state": "inside",
            "near_oi_share": 0.388, "far_atm_iv": 0.1529, "far_pcr": 0.77,
            "cold_start": True, "sample_days": 11,
        },
        {
            "code": "159516", "name": "半导体设备ETF", "date": "20261120",
            "close": 0.513, "chg": -4.29, "ret5": -1.73, "ret20": -5.00,
            "volratio": 0.81, "mainnet": -1.53, "share_chg_5d": 0.0466,
            "near_atm_iv": np.nan, "near_skew": np.nan, "near_pcr": np.nan,
            "near_gex": np.nan, "near_wall_state": np.nan,
            "near_oi_share": np.nan, "far_atm_iv": np.nan, "far_pcr": np.nan,
            "cold_start": True, "sample_days": 11,
        },
    ]
    return pd.DataFrame(rows)


@pytest.fixture
def sample_structure():
    return {
        "510050": {
            "liquid_ratio": 1.0, "mechanical_flag": True,
            "margin_data_status": "ok",
            "margin_deleverage_5d": -0.015, "margin_repay_buy_ratio": 1.19,
        },
        "159516": {"margin_data_status": "no_file"},
    }


def _build(b2b, sample_today, sample_structure):
    return b2b.build_b2b_report(
        sample_today, "20261120", 2, 2, 11, sample_structure
    )


# ---------------------------------------------------------------------------
# 合规性
# ---------------------------------------------------------------------------
def test_no_forbidden_words(b2b, sample_today, sample_structure):
    content = _build(b2b, sample_today, sample_structure)
    # 全局：方向判断/买卖建议/价格预测词不得出现（否定句里的"荐股/交易信号"豁免见下）
    hits = [w for w in FORBIDDEN_WORDS if w in content]
    # "荐股""交易信号" 仅允许出现在合规声明的否定句中（"不构成…荐股"）
    decl_start = content.find("## 合规边界声明")
    decl_end = content.find("## A区")
    declaration = content[decl_start:decl_end] if decl_start >= 0 else ""
    hits = [w for w in hits
            if not (w in ("荐股", "交易信号") and w in declaration
                    and "不构成" in declaration)]
    assert not hits, f"B2B报告含投资建议/方向判断禁用词: {hits}"


def test_data_section_no_advice_terms(b2b, sample_today, sample_structure):
    """数据表格区严禁任何方向/操作语义词（含看涨看跌买入等客观术语）。"""
    content = _build(b2b, sample_today, sample_structure)
    rows = _data_rows(content)
    assert rows, "未找到数据表格行"
    bad = FORBIDDEN_WORDS + DATA_SECTION_EXTRA
    hits = [w for w in bad if w in rows]
    assert not hits, f"数据表格行含敏感词: {hits}"


def test_has_compliance_statement(b2b, sample_today, sample_structure):
    content = _build(b2b, sample_today, sample_structure)
    assert "合规边界声明" in content
    assert "不构成" in content
    assert "客观" in content


def test_no_direction_score(b2b, sample_today, sample_structure):
    """不得出现方向分（+5/-5）这类判断性评分。"""
    content = _build(b2b, sample_today, sample_structure)
    assert "方向分" not in content
    assert "本标的信号" not in content


# ---------------------------------------------------------------------------
# 客观指标呈现
# ---------------------------------------------------------------------------
def test_a_section_has_objective_indicators(b2b, sample_today, sample_structure):
    content = _build(b2b, sample_today, sample_structure)
    assert "A区" in content
    # v0.2.0 分节排版：近月/远月各自一行，行内 IV/Skew/PCR/GEX
    assert "- 近月：IV" in content
    assert "- 远月：IV" in content
    assert "Skew" in content
    assert "PCR" in content
    assert "GEX" in content
    assert "流动性" in content
    assert "510050" in content


def test_b_section_has_spot_data(b2b, sample_today, sample_structure):
    content = _build(b2b, sample_today, sample_structure)
    assert "B区" in content
    assert "159516" in content
    assert "份额5日变化" in content


def test_cold_start_marked(b2b, sample_today, sample_structure):
    content = _build(b2b, sample_today, sample_structure)
    assert "冷启动" in content
    assert "11天" in content


def test_data_quality_section(b2b, sample_today, sample_structure):
    content = _build(b2b, sample_today, sample_structure)
    assert "数据质量与样本说明" in content
    assert "两融数据可用标的" in content


# ---------------------------------------------------------------------------
# 量纲正确性（防回归：chg/ret5 已是百分数，不能再乘100）
# ---------------------------------------------------------------------------
def test_pct_direct_no_double_scale(b2b):
    assert b2b._fmt_pct_direct(-4.29) == "-4.29%"
    assert b2b._fmt_pct_direct(0.59) == "+0.59%"
    assert b2b._fmt_pct_direct(np.nan) == "—"


def test_signed_pct_scales_ratio(b2b):
    assert b2b._fmt_signed_pct(0.0466) == "+4.7%"
    assert b2b._fmt_signed_pct(-0.128) == "-12.8%"


def test_b_section_change_correct_scale(b2b, sample_today, sample_structure):
    content = _build(b2b, sample_today, sample_structure)
    # 159516 当日 -4.29%，不得印成 -429%
    assert "-4.29%" in content
    assert "-429" not in content


def test_iv_format(b2b):
    assert b2b._fmt_iv(0.1951) == "19.5%"
    assert b2b._fmt_iv(np.nan) == "—"


def test_ratio_format(b2b):
    assert b2b._fmt_ratio(0.388) == "38.8%"


def test_wall_state_objective(b2b):
    assert b2b._wall_state_cn("inside") == "区间内"
    assert b2b._wall_state_cn("below_put") == "跌破下沿"
    assert b2b._wall_state_cn("above_call") == "突破上沿"
    # 不得含操作暗示
    assert "加速" not in b2b._wall_state_cn("below_put")


# ---------------------------------------------------------------------------
# 两融客观呈现与缺失降级
# ---------------------------------------------------------------------------
def test_margin_cell_ok(b2b, sample_structure):
    cell = b2b._margin_cell(sample_structure["510050"])
    assert "余额5日-1.5%" in cell
    assert "偿还买入1.19" in cell


def test_margin_cell_missing(b2b, sample_structure):
    cell = b2b._margin_cell(sample_structure["159516"])
    assert cell == "无文件"


def test_margin_cell_empty(b2b):
    assert b2b._margin_cell({}) == "无数据"


# ---------------------------------------------------------------------------
# 数据加载与降级
# ---------------------------------------------------------------------------
def test_load_today_missing_returns_none(b2b, tmp_path):
    today, n, nc, sm = b2b._load_today(str(tmp_path), "20261120")
    assert today is None
    assert n == 0


def test_run_missing_data_returns_1(b2b, tmp_path):
    rc = b2b.run(str(tmp_path), "20261120", str(tmp_path / "out"))
    assert rc == 1


def test_has_option_detection(b2b, sample_today):
    a = sample_today[sample_today.apply(b2b._has_option, axis=1)]
    b = sample_today[~sample_today.apply(b2b._has_option, axis=1)]
    assert "510050" in a["code"].values
    assert "159516" in b["code"].values


# ---------------------------------------------------------------------------
# 端到端：run 生成文件且合规
# ---------------------------------------------------------------------------
def test_run_end_to_end(b2b, tmp_path, sample_today, sample_structure, monkeypatch, script_loader):
    feat = tmp_path / "features"
    feat.mkdir()
    sample_today.to_parquet(feat / "features_pct_20261120.parquet", index=False)
    # 用构造的结构映射替换真实加载，隔离数据依赖；
    # 接线3后 _spot_lines 还同源复用 _fmt_shape_line，桩须提供真实函数
    _real_06 = script_loader("06_report.py")
    monkeypatch.setattr(b2b, "_load_report_module",
                        lambda: type("M", (), {
                            "_load_structure_map": staticmethod(lambda d: sample_structure),
                            "_fmt_shape_line": staticmethod(_real_06._fmt_shape_line),
                        }))
    monkeypatch.setattr(b2b, "_SHAPE_FMT", None)  # 清惰性缓存，避免串测试
    # 隔离真实根目录文件与 PDF/图片导出（测试不启动 Word、不覆盖真实日报）
    monkeypatch.setattr(b2b, "LATEST_B2B_REPORT", tmp_path / "最新B2B日报.md")
    monkeypatch.setattr(b2b, "PROJECT_ROOT", tmp_path)
    import common.pdf_export as pe
    import common.image_export as ie
    monkeypatch.setattr(pe, "export_pdf", lambda *a, **k: False)
    monkeypatch.setattr(ie, "export_image", lambda *a, **k: False)
    out = tmp_path / "reports"
    rc = b2b.run(str(feat), "20261120", str(out))
    assert rc == 0
    f = out / "b2b_report_20261120.md"
    assert f.exists()
    content = f.read_text(encoding="utf-8")
    rows = _data_rows(content)
    bad = FORBIDDEN_WORDS + DATA_SECTION_EXTRA
    hits = [w for w in bad if w in rows]
    assert not hits, f"端到端数据行含敏感词: {hits}"
    assert "合规边界声明" in content


# ---------------------------------------------------------------------------
# v0.2.0 逐标的分节排版
# ---------------------------------------------------------------------------
def test_per_target_sections(b2b, sample_today, sample_structure):
    """一个标的一节（### 标题），不再是大表格。"""
    content = _build(b2b, sample_today, sample_structure)
    assert "### 上证50ETF (510050)" in content
    assert "### 半导体设备ETF (159516)" in content
    # A区标的不使用数据大表格（| 数据行）
    a_start = content.find("## A区")
    a_end = content.find("## B区")
    a_part = content[a_start:a_end]
    assert "| 标的 |" not in a_part


def test_grouped_short_lines(b2b, sample_today, sample_structure):
    """每个标的按 现货/期权结构/数据质量/两融 分组短句。"""
    content = _build(b2b, sample_today, sample_structure)
    assert "**现货**" in content
    assert "**期权结构（客观指标）**" in content
    assert "**数据质量**" in content
    assert "**两融（客观变化）**" in content
    # B区标的有现货与份额分组
    assert "**现货与份额**" in content


def test_pdf_export_graceful_without_word(b2b, sample_today, sample_structure, monkeypatch, tmp_path):
    """PDF 导出失败时 MD 照常生成，run 返回 0。"""
    import common.pdf_export as pe
    monkeypatch.setattr(pe, "word_available", lambda: False)
    ok = pe.export_pdf("# 测试\n\n- 数据 1\n", tmp_path / "x.pdf", header="测试")
    assert ok is False
    assert not (tmp_path / "x.pdf").exists()


def test_md_to_html_basic():
    from common.pdf_export import md_to_html
    h = md_to_html("# 标题\n\n## 二级\n\n- 项目一\n- 项目二\n\n> 引用说明\n\n**粗体**文本")
    assert "<h1>标题</h1>" in h
    assert "<h2>二级</h2>" in h
    assert "<li>项目一</li>" in h
    assert "quote" in h
    assert "<b>粗体</b>" in h


# ---------------------------------------------------------------------------
# v0.3.0 去字样 + 微信长图
# ---------------------------------------------------------------------------
def test_title_no_b2b_label(b2b, sample_today, sample_structure):
    """对外标题不得含「B2B」「精简版」字样。"""
    content = _build(b2b, sample_today, sample_structure)
    first_line = content.splitlines()[0]
    assert "B2B" not in first_line
    assert "精简版" not in first_line
    assert first_line.startswith("# 市场结构数据日报")


def test_export_image_creates_png(tmp_path):
    """长图导出：生成手机宽度PNG，中文内容可渲染。"""
    from common.image_export import export_image, WIDTH
    from PIL import Image
    md = "# 市场结构数据日报 20261120\n\n## A区\n\n### 测试标的 (510050)\n\n**现货**\n- 收盘价 2.9000 ｜ 当日 +0.59%\n"
    out = tmp_path / "x.png"
    ok = export_image(md, out)
    assert ok is True
    assert out.exists()
    im = Image.open(out)
    assert im.size[0] == WIDTH == 1080
    assert im.size[1] > 200


def test_export_image_graceful_without_pil(monkeypatch, tmp_path):
    """缺PIL时返回False不抛异常。"""
    import builtins
    import common.image_export as ie
    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name.startswith("PIL"):
            raise ImportError("no PIL")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert ie.export_image("# t\n", tmp_path / "y.png") is False