"""06c 解读卡保费估值展示守护测试（v0.1.4 折叠区 → v0.1.5 主表列）。

v0.1.4 新增展示（折叠区，仅有自身期权的组主行）：
1. 已实现波动率（年化）——特征表 hv 源列直显，不做反推；
2. 认沽/认购溢价＝虚值IV−平值IV，×100 成百分点（pp），缺值「—」不反推；
3. IV/RV 三档估值标签（RATIO_DEAD=0.02，含边界归「接近合理」），纯文本不上色；
4. 平值IV加日变化箭头——只取 tri_state 状态位（其文本固定 {:.4f}，
   IV 展示保持 {:.2%}），折叠区白字纪律不变，solo 标「无对照」。

v0.1.5 主表加「保费贵贱」列（cell_valuation）：比值读数（{:.2f}）＋日变化
箭头＋三档标签，仅有自身期权的组主评估；折叠区去除重复比值项。主表加列
必须同步 thead 与行内两分支（有/无自身期权各出一个 td），漏一个即整表列错位。

合规红线：标签是估值描述不构成买卖建议（脚注披露）；颜色只编码
「比昨日贵/便宜」，估值标签与溢价读数一律不得上 put-*/call-*/px-* 涨跌色。

只调用纯函数、不跑 run()，不触碰任何真实产物。
"""
from __future__ import annotations

import ast

import pandas as pd
import pytest

SCRIPT = "06c_betting_card.py"

DIRECTION_COLORS = ("put-up", "put-down", "call-up", "call-down",
                    "px-up", "px-down")


@pytest.fixture
def mod(script_loader):
    return script_loader(SCRIPT)


@pytest.fixture(scope="module")
def tree(code_dir) -> ast.AST:
    return ast.parse((code_dir / SCRIPT).read_text(encoding="utf-8"))


def _row(**kw) -> pd.Series:
    """构造折叠区测试行：默认全缺，按需给值。"""
    base = {f: None for f in (
        "near_skew", "near_pcr", "near_pcr_vol", "near_gex",
        "near_wall_state", "near_put_wall", "near_call_wall",
        "dist_put_pct", "dist_call_pct", "near_atm_iv", "iv_hv_ratio",
        "hv", "near_otm_put_iv", "near_otm_call_iv", "term_slope_iv",
        "divergence_pattern", "volratio", "amount")}
    base.update(kw)
    return pd.Series(base)


# ------------------------------------------------------- 三档标签（含边界）

@pytest.mark.parametrize("v,expected", [
    (0.73, "偏便宜"),
    (0.97, "偏便宜"),
    (0.98, "接近合理"),      # 下边界含界
    (1.00, "接近合理"),
    (1.02, "接近合理"),      # 上边界含界
    (1.03, "略贵"),
    (1.07, "略贵"),
    (0, "偏便宜"),           # 0 是真读数不得当缺
    (None, "—"),
    (float("nan"), "—"),
    ("--", "—"),
    ("abc", "—"),
])
def test_ratio_val_label_three_bands(mod, v, expected):
    assert mod.ratio_val_label(v) == expected


def test_ratio_dead_constant_locked(mod, code_dir):
    """死区常量锁：改阈值必须走发布流程并同步脚注披露与本测试。"""
    assert mod.RATIO_DEAD == 0.02
    src = (code_dir / SCRIPT).read_text(encoding="utf-8")
    assert "RATIO_DEAD = 0.02" in src


def test_ratio_label_is_plain_text_no_color(mod):
    """标签纯文本：不得携带任何 HTML 类名（颜色只编码比昨日贵/便宜）。"""
    for v in (0.73, 1.00, 1.07, None):
        out = mod.ratio_val_label(v)
        assert "<" not in out and "class" not in out


# ------------------------------------------- 主表「保费贵贱」列（v0.1.5）

def test_cell_valuation_na_shows_dash_only(mod):
    """当日缺→「—」灰字，绝不反推对照日、不出标签。"""
    out = mod.cell_valuation(None, 1.00)
    assert out == '<td class="num na">—</td>'


def test_cell_valuation_solo_white_no_arrow(mod):
    """solo：当日读数＋标签＋「无对照」，白字无箭头无涨跌色。"""
    out = mod.cell_valuation(1.07, None)
    assert 'class="num flat"' in out
    assert "1.07" in out and "略贵" in out and "无对照" in out
    assert "↑" not in out and "↓" not in out
    for bad in DIRECTION_COLORS:
        assert bad not in out


def test_cell_valuation_up_down_flat(mod):
    up = mod.cell_valuation(1.07, 1.00)
    assert 'class="num flat"' in up and "↑" in up and "略贵" in up
    dn = mod.cell_valuation(0.93, 1.00)
    assert 'class="num flat"' in dn and "↓" in dn and "偏便宜" in dn
    fl = mod.cell_valuation(1.00, 1.005)
    assert "↑" not in fl and "↓" not in fl and "接近合理" in fl


def test_cell_valuation_two_decimal_format(mod):
    """比值保持 {:.2f}：不得直接用 tri_state 文本（固定 {:.4f}）。"""
    out = mod.cell_valuation(1.07, 1.00)
    assert "1.07" in out and "1.0700" not in out


def test_cell_valuation_boundary_bands(mod):
    assert "接近合理" in mod.cell_valuation(0.98, 0.98)
    assert "接近合理" in mod.cell_valuation(1.02, 1.02)
    assert "偏便宜" in mod.cell_valuation(0.97, 0.97)
    assert "略贵" in mod.cell_valuation(1.03, 1.03)


def test_cell_valuation_all_states_no_crash_no_direction_color(mod):
    """cell_valuation 是 tri_state 的又一消费者：任何状态都不得抛异常
    （run 是 fail-soft，抛异常＝整张卡静默不生成），配色类只许 na/flat。"""
    for prev in (0.90, 1.10, 1.001, None, 0, float("nan"), "--"):
        out = mod.cell_valuation(1.00, prev)
        assert out.startswith('<td class="num ')
        cls = out.split('class="num ')[1].split('"')[0]
        assert cls in ("na", "flat"), f"估值列出现未知配色类 {cls}"
        for bad in DIRECTION_COLORS:
            assert bad not in out
    # 当日缺的各形态
    for cur in (None, float("nan"), "--"):
        assert mod.cell_valuation(cur, 1.00) == '<td class="num na">—</td>'


def _mk_frame(code, has_opt, ratio):
    data = {"name": "测试基金", "has_option": has_opt, "close": 3.0,
            "chg": 0.5, "share": 100.0, "near_otm_put_iv": 0.14,
            "near_otm_call_iv": 0.16, "near_atm_iv": 0.113,
            "iv_hv_ratio": ratio, "hv": 0.1056}
    return pd.DataFrame([data], index=[code])


def test_render_adds_valuation_column_without_misalignment(mod):
    """主表加列同步锁：thead 与行内两分支各出一个 td，每表 7 列、
    每行恰 7 个 td；组主行有读数＋标签，无期权行「—」。"""
    cur = pd.concat([_mk_frame("510050", 1, 1.07),
                     _mk_frame("512880", 0, None)])
    prev = cur.iloc[0:0]
    html = mod.render(cur, prev, "20261229", "20261228", {}, {}, 37)
    assert html.count("<th>保费贵贱") == 2      # 两个分组各一个表头
    assert html.count("<th>") == 14             # 每表 7 列
    bodies = html.split("<tbody>")[1:]
    for b in bodies:
        assert b.split("</tbody>")[0].count("<td") == 7, "行内 td 数与表头不齐"
    assert "1.07" in bodies[0] and "略贵" in bodies[0]
    assert '<td class="num na">—</td>' in bodies[1]


# ------------------------------------------------------- 折叠区估值段展示

def test_other_info_shows_hv_source_column(mod):
    r = _row(near_atm_iv=0.1130, iv_hv_ratio=1.07, hv=0.1056)
    html = mod._other_info(r, None, True)
    assert "已实现波动率（年化）" in html
    assert "10.56%" in html


def test_other_info_premium_in_percentage_points(mod):
    """溢价＝(虚值−平值)×100：源列是小数，漏乘 100 会显示 +0.03pp 假读数。"""
    r = _row(near_atm_iv=0.1130, near_otm_put_iv=0.1433,
             near_otm_call_iv=0.1683, iv_hv_ratio=1.07, hv=0.1056)
    html = mod._other_info(r, None, True)
    assert "+3.03pp" in html
    assert "+5.53pp" in html
    assert "认沽溢价" in html and "认购溢价" in html


def test_other_info_premium_missing_never_backfilled(mod):
    """任一端缺值→「—」，绝不用另一端或对照日反推。"""
    r = _row(near_atm_iv=None, near_otm_put_iv=0.1433,
             near_otm_call_iv=0.1683)
    html = mod._other_info(r, _row(near_atm_iv=0.1130), True)
    assert "pp" not in html          # 两个溢价都必须是「—」
    r2 = _row(near_atm_iv=0.1130, near_otm_put_iv=None,
              near_otm_call_iv=0.1683)
    html2 = mod._other_info(r2, None, True)
    assert "+5.53pp" in html2        # 认购端正常
    assert html2.count("—") >= 1     # 认沽端缺值显示破折号


def test_other_info_atm_keeps_percent_format_with_arrow(mod):
    """平值IV保持 {:.2%} 格式＋日变化箭头（只取状态位，不用 tri_state 文本）。"""
    r = _row(near_atm_iv=0.14, iv_hv_ratio=1.07, hv=0.1056)
    p = _row(near_atm_iv=0.13, iv_hv_ratio=1.00)
    html = mod._other_info(r, p, True)
    assert "14.00%" in html          # 不是 0.1400
    assert "↑" in html               # atm +7.7% 超死区


def test_other_info_ratio_moved_to_main_column(mod):
    """v0.1.5：比值＋标签＋箭头已升主表「保费贵贱」列，折叠区不得重复。"""
    r = _row(near_atm_iv=0.1130, iv_hv_ratio=0.93, hv=0.1581)
    p = _row(iv_hv_ratio=1.00)
    html = mod._other_info(r, p, True)
    assert "隐含与已实现波动率之比" not in html
    assert "偏便宜" not in html and "略贵" not in html
    # 主表列承接同一读数
    cell = mod.cell_valuation(0.93, 1.00)
    assert "0.93" in cell and "↓" in cell and "偏便宜" in cell


def test_other_info_solo_white_no_arrow_no_direction_color(mod):
    """solo：给当日读数＋「无对照」，无箭头、无任何涨跌色。"""
    r = _row(near_atm_iv=0.1130, iv_hv_ratio=1.07, hv=0.1056,
             near_otm_put_iv=0.1433, near_otm_call_iv=0.1683)
    html = mod._other_info(r, None, True)
    assert "无对照" in html
    assert "11.30%" in html
    assert "↑" not in html and "↓" not in html
    for bad in DIRECTION_COLORS:
        assert bad not in html, f"折叠区出现涨跌色 {bad}＝凭空造方向"


def test_other_info_na_shows_dash(mod):
    r = _row()                       # 全缺
    html = mod._other_info(r, None, True)
    assert "—" in html
    assert "pp" not in html
    assert "略贵" not in html and "偏便宜" not in html


def test_other_info_no_option_row_unchanged(mod):
    """无自身期权行不展示估值段（沿用原语义）。"""
    html = mod._other_info(_row(), None, False)
    assert "无自身期权" in html
    assert "已实现波动率" not in html
    assert "认沽溢价" not in html


def test_other_info_all_states_no_direction_color(mod):
    """up/down/flat/solo/na 五态逐一实调：折叠区任何状态都不得上涨跌色、
    不得抛异常（run 是 fail-soft，抛异常＝整张卡静默不生成）。"""
    for prev_atm in (0.13, 0.15, 0.1399, None):
        r = _row(near_atm_iv=0.14, iv_hv_ratio=1.07, hv=0.1056,
                 near_otm_put_iv=0.1433, near_otm_call_iv=0.1683)
        p = None if prev_atm is None else _row(near_atm_iv=prev_atm,
                                               iv_hv_ratio=1.07)
        html = mod._other_info(r, p, True)
        for bad in DIRECTION_COLORS:
            assert bad not in html


# ------------------------------------------------------------- 脚注披露

def test_footnote_discloses_valuation_bands(mod):
    html = mod._footnote({}, [], {}, 37)
    assert "估值标签口径" in html
    assert "0.98" in html and "1.02" in html      # 阈值由 RATIO_DEAD 推导
    assert "含边界" in html
    assert "不构成买卖建议" in html
    assert "已实现波动率（年化）" in html
    assert "不做反推" in html
    assert "百分点" in html
    assert "主表「保费贵贱」列" in html            # v0.1.5 升主表披露


def test_footnote_keeps_locked_legacy_paragraphs(mod):
    """既有段落逐字保留（test_betting_card_solo_state 源码锁的运行时对账）。"""
    html = mod._footnote({}, [], {}, 37)
    for s in ("「无对照」与「—」的区别", "当日读数真实存在",
              "当日就没有该读数", "到期日", "0.005",
              "不判「比昨日贵／便宜」", "分位判据全线冷启动"):
        assert s in html, f"脚注丢失既有锁定文案：{s}"


# --------------------------------------------------------- MODULE_INFO 记录

def test_module_info_records_valuation(mod):
    mi = mod.MODULE_INFO
    assert mi["version"] == mod.SCRIPT_VERSION
    assert "ratio_val_label" in mi["key_functions"]
    assert "cell_valuation" in mi["key_functions"]
    feats = " ".join(mi["preserved_features"])
    assert "估值" in feats and "RATIO_DEAD" in feats
    assert "保费贵贱" in feats
    pits = " ".join(mi["known_pitfalls"])
    assert "v0.1.4" in pits
    assert "×100" in pits            # 溢价单位坑记录在案
    assert "v0.1.5" in pits          # 主表加列同步坑记录在案