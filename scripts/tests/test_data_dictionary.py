# -*- coding: utf-8 -*-
"""v0.6.17（字典内置化）：06_report 机读数据字典测试。

字典是系统内部资源：报告展示时自动对照释义，用户不再人工查 md。
纪律锁：
- 形态编码官方对照（用户提供 SHAPE_SHORT 官方说明，2026-12-01）逐字锁定；
- 字典与形态行文案避开 06b 禁用词（06b 经 importlib 复用形态行函数）；
- 字典只供展示，不参与判定（文案不得含判定词）。
"""
from __future__ import annotations

import re
from pathlib import Path

# 与 tests/test_b2b_report.py 的 FORBIDDEN_WORDS + DATA_SECTION_EXTRA 同源
BANNED = [
    "偏强", "偏弱", "看多", "看空",
    "卖出", "抄底", "逃顶", "荐股", "推荐",
    "崩溃价", "安全垫", "次级支撑",
    "交易信号", "买卖", "止损", "止盈", "加仓", "减仓",
    "加速下跌", "加速上涨", "下跌可能", "上涨可能",
    "压波动", "放大波动", "牵制", "共振",
    "适合高抛低吸", "注意止损", "方向偏",
    "看涨", "看跌", "买入",
]

# 官方对照（用户提供 SHAPE_SHORT 官方说明，2026-12-01），逐字锁
OFFICIAL_NAMES = {
    1: "倒V型反转", 2: "V型反转", 3: "W底", 4: "M顶",
    5: "盘整", 6: "盘整后上行", 7: "盘整后下跌", 8: "上升通道",
    9: "下降通道", 10: "拐头下跌", 11: "拐头上升", 12: "上行盘整",
    13: "下跌盘整", 14: "其它形态",
}


def test_dictionary_structure(script_loader):
    mod = script_loader("06_report.py")
    d = mod._data_dictionary()
    assert set(d) == {"spot_fields", "shape_codes", "computed"}
    for group in ("spot_fields", "computed"):
        for k, v in d[group].items():
            assert {"释义", "说明", "来源"} <= set(v), f"{group}/{k} 缺字段"
            assert v["释义"] and v["来源"]


def test_shape_codes_official_confirmed(script_loader):
    mod = script_loader("06_report.py")
    sc = mod._data_dictionary()["shape_codes"]
    assert sc["status"] == "confirmed"
    assert sc["value_range"] == [1, 14]
    assert sc["names"] == OFFICIAL_NAMES
    assert sc["periods"] == {"短": "最近60根K线", "中": "最近120根K线",
                             "长": "最近240~500根K线"}
    assert sc["source_func"] == {"短": "SHAPE_SHORT", "中": "SHAPE_MID",
                                 "长": "SHAPE_LONG"}


def test_lookup_hit_and_miss(script_loader):
    mod = script_loader("06_report.py")
    hit = mod._dict_lookup("量比")
    # v0.6.18 官方口径核实后来源标注升级为"通达信官方文档"（红宝书13）
    assert hit is not None and hit["来源"].startswith("通达信")
    assert "每分钟" in hit["释义"], "量比须为官方每分钟均量口径，不得回退旧'÷5日均量'简化"
    mn = mod._dict_lookup("主力净比")
    assert "自由流通市值" in mn["释义"], "主力净比官方口径=净额÷自由流通市值×100"
    assert "主力占比" in mn["说明"], "须提示与主力占比区分，防旧口径混淆回潮"
    hit2 = mod._dict_lookup("PCR_vol")
    assert hit2 is not None and "成交量" in hit2["释义"]
    assert mod._dict_lookup("不存在的字段") is None
    assert mod._dict_lookup("") is None


def test_dictionary_no_banned_words(script_loader):
    """字典全部文案 + 形态行函数源码避开 06b 禁用词锁。"""
    mod = script_loader("06_report.py")
    d = mod._data_dictionary()
    texts = []
    for group in ("spot_fields", "computed"):
        for v in d[group].values():
            texts.extend([v["释义"], v["说明"], v["来源"]])
    sc = d["shape_codes"]
    texts.extend(sc["names"].values())
    texts.append(sc["note"])
    src = Path(mod.__file__).read_text(encoding="utf-8")
    m = re.search(r"def _fmt_shape_line.*?(?=\ndef )", src, re.S)
    assert m, "找不到 _fmt_shape_line"
    texts.append(m.group(0))
    for w in BANNED:
        for t in texts:
            assert w not in t, f"字典/形态文案含禁用词: {w}"


def test_glossary_shape_rows_from_dictionary(script_loader):
    """术语表形态两条由字典生成：confirmed 时出官方对照行。"""
    mod = script_loader("06_report.py")
    src = Path(mod.__file__).read_text(encoding="utf-8")
    assert "_sc = _data_dictionary()[\"shape_codes\"]" in src
    assert "形态编码官方对照" in src
    # 官方名称不得再被第三方冲突版本污染（7=盘整后下跌，非"上涨途中整理"）
    assert "上涨途中" not in src
    assert "上升楔形" not in src
    assert "下降楔形" not in src


def test_module_info_declares_dictionary(script_loader):
    mod = script_loader("06_report.py")
    kf = mod.MODULE_INFO["key_functions"]
    assert "_data_dictionary" in kf and "_dict_lookup" in kf
    pitfalls = " ".join(mod.MODULE_INFO["known_pitfalls"])
    assert "字典内置化" in pitfalls
