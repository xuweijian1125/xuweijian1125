"""06c 解读卡保费估值展示守护测试（v0.1.4 折叠区 → v0.1.5 主表列 → v0.1.6 五指标列）。

v0.1.4 新增展示（折叠区，仅有自身期权的组主行）：
1. 已实现波动率（年化）——特征表 hv 源列直显，不做反推；
2. 认沽/认购溢价＝虚值IV−平值IV，×100 成百分点（pp），缺值「—」不反推；
3. IV/RV 三档估值标签（RATIO_DEAD=0.02，含边界归「接近合理」），纯文本不上色；
4. 平值IV加日变化箭头——只取 tri_state 状态位（其文本固定 {:.4f}，
   IV 展示保持 {:.2%}），折叠区白字纪律不变，solo 标「无对照」。

v0.1.5 主表加「保费贵贱」列（cell_valuation）：比值读数（{:.2f}）＋日变化
箭头＋三档标签，仅有自身期权的组主评估；折叠区去除重复比值项。主表加列
必须同步 thead 与行内两分支（有/无自身期权各出一个 td），漏一个即整表列错位。

v0.1.6 五指标估值列（11 列）：「保费贵贱」改名「整体保费贵贱」并移至全表
首列（口径不变＝平值IV÷RV）；新增下跌/上涨方向保费（dir_premium_ratio，
虚值IV÷RV，复用 cell_valuation）与下跌/上涨方向溢价率（dir_prem_rate，
(虚值−平值)÷RV，cell_prem_rate：占RV百分比一位小数、状态三档
±PREM_LABEL_DEAD=0.02 含边界、日变化用绝对差死区 PREM_DEAD=0.01）。
溢价率可正可负可过零：禁套相对变化、禁套 0.98/1.02 贵贱标签。

合规红线：标签是估值描述不构成买卖建议（脚注披露）；颜色只编码
「比昨日贵/便宜」，估值标签与溢价读数一律不得上 put-*/call-*/px-* 涨跌色。

只调用纯函数、不跑 run()，不触碰任何真实产物。
"""
from __future__ import annotations

import ast
import re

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
    """排版同步锁（v0.1.9）：主表 2 列、折叠区组头条与原读数表各恰 5 个 td。

    ★v0.1.7 的「主表 7 列」已被 v0.1.9 取代：默认视图只留「标的＋预判标签串」，
    原数据（含五项估值）全部折叠进「证据详情」。本用例随之改锁新结构；
    列数与 td 数必须成对锁死——移列/删列漏改任一分支即整表错位。
    """
    cur = pd.concat([_mk_frame("510050", 1, 1.07),
                     _mk_frame("512880", 0, None)])
    prev = cur.iloc[0:0]
    html = mod.render(cur, prev, "20261229", "20261228", {}, {}, 37)
    assert html.count("<th>整体保费贵贱") == 1  # 估值五项只在折叠区组头条出现一次
    # 夹具会形成两个分组（组主组＋兜底组）⇒ 折叠区原读数表随分组各出一个。
    assert html.count("<th>主力净比") == 2
    # ★按表头筛表：v0.1.9 页面里有主表（2 列）、折叠区组头条（5 列）、折叠区
    #   原读数表（5 列）与历史路径背景表（6 列）四类，按位置取 tbody 会串行，
    #   只能认表头。用 <table 前缀切分以兼容带 class 的表标签。
    import re
    tables = re.split(r"<table\b", html)[1:]
    band = [t for t in tables if "<th>整体保费贵贱" in t][0]
    assert band.count("<td") == 5, "折叠区组头条不是五项"
    assert "1.07" in band and "略贵" in band   # 组主估值读数已移入折叠区
    assert [t for t in tables if "<th>标的（组内）" in t], "缺历史路径背景表"
    main_rows = [seg for t in tables if "预判标签串" in t
                 for seg in t.split("<tbody>")[1].split("<tr")[1:]]
    assert main_rows, "主表没有数据行"
    for seg in main_rows:
        assert seg.count("<td") == 2, "主表行内 td 数与 2 列表头不齐"
    assert '<td class="num na">—</td>' in html   # 缺值不反推（折叠区内）


def test_render_column_order_valuation_first(mod):
    """v0.1.9 列序锁：主表＝标的＋预判标签串；折叠区原读数表列序沿用旧口径。"""
    cur = pd.concat([_mk_frame("510050", 1, 1.07),
                     _mk_frame("512880", 0, None)])
    prev = cur.iloc[0:0]
    html = mod.render(cur, prev, "20261229", "20261228", {}, {}, 37)
    import re
    tables = re.split(r"<table\b", html)[1:]
    main = [t for t in tables if "预判标签串" in t][0]
    assert re.findall(r"<th[^>]*>([^<]+)", main.split("</thead>")[0]) == [
        "标的（组内）", "预判标签串（点击行内「证据详情」看原数据）"]
    ev = [t for t in tables if "<th>主力净比" in t][0]
    assert re.findall(r"<th[^>]*>([^<]+)", ev.split("</thead>")[0]) == [
        "现货现价", "份额变化", "主力净比", "下跌恐慌押注", "上涨押注"]


def test_render_five_metric_values(mod):
    """五指标端到端读数锁：DPR/UPR 两位小数＋三档标签，溢价率占RV百分比
    一位小数＋状态标签；无对照（前日缺）不上箭头。

    ★v0.1.9：五项估值已从组头移入「证据详情」折叠区（折叠≠删除，读数与档位
    全部保留），故断言区块取组头条本体而非默认视图正文。
    """
    cur = pd.concat([_mk_frame("510050", 1, 1.07),
                     _mk_frame("512880", 0, None)])
    prev = cur.iloc[0:0]
    html = mod.render(cur, prev, "20261229", "20261228", {}, {}, 37)
    seg = html.split('<div class="band">')[1].split("</table>")[0]
    # hv=0.1056、put=0.14、call=0.16、atm=0.113
    assert "1.33" in seg and "1.52" in seg          # DPR/UPR
    assert "+25.6% RV" in seg and "+44.5% RV" in seg  # DPrem/UPrem
    assert "正溢价" in seg
    # 无箭头断言只限估值五列（组头条行内五个 td）：现货列 chg=0.5 本该有↑，
    # 整行断言会把现货列的合法箭头误判成估值列缺陷。
    import re
    val_cells = "".join(re.findall(r"<td.*?</td>", seg, re.S)[:5])
    assert val_cells.count("无对照") == 5              # 五列前日均缺
    assert "↑" not in val_cells and "↓" not in val_cells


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
    # v0.1.7 五项估值曾移入组顶汇总条；v0.1.9 再随「证据详情」折叠，披露须跟随
    # 改口径（旧文案「主表「整体保费贵贱」列」已随改版删除，此处锁定新位置表述）。
    assert "随证据详情折叠" in html
    assert "v0.1.7" in html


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
    assert "v0.1.6" in pits          # 五指标估值列坑记录在案
    for fn in ("dir_premium_ratio", "dir_prem_rate", "prem_state_label",
               "prem_change_state", "cell_prem_rate"):
        assert fn in mi["key_functions"]
    assert "整体保费贵贱" in feats
    assert "PREM_DEAD" in feats


# ------------------------------------- 五指标估值列守护（v0.1.6）

@pytest.mark.parametrize("iv,rv,expected", [
    (0.14, 0.1056, 0.14 / 0.1056),
    (0.16, 0.1056, 0.16 / 0.1056),
    (None, 0.1056, None),
    (0.14, None, None),
    (0.14, 0, None),
    (0.14, -0.1, None),
    ("--", 0.1056, None),
    (float("nan"), 0.1056, None),
    (0.14, float("nan"), None),
])
def test_dir_premium_ratio_missing_and_zero_denominator(mod, iv, rv, expected):
    """方向保费：任一端缺值或分母≤0→None，绝不除零、绝不反推。"""
    got = mod.dir_premium_ratio(iv, rv)
    if expected is None:
        assert got is None
    else:
        assert got == pytest.approx(expected)


@pytest.mark.parametrize("otm,atm,rv,expected", [
    (0.1433, 0.1130, 0.1056, (0.1433 - 0.1130) / 0.1056),
    (0.10, 0.1130, 0.1056, (0.10 - 0.1130) / 0.1056),   # 负溢价可算
    (None, 0.1130, 0.1056, None),
    (0.1433, None, 0.1056, None),
    (0.1433, 0.1130, None, None),
    (0.1433, 0.1130, 0, None),
    (0.1433, 0.1130, -0.1, None),
])
def test_dir_prem_rate_three_inputs(mod, otm, atm, rv, expected):
    """方向溢价率：三端任一缺值或分母≤0→None；负值照常计算。"""
    got = mod.dir_prem_rate(otm, atm, rv)
    if expected is None:
        assert got is None
    else:
        assert got == pytest.approx(expected)


@pytest.mark.parametrize("v,expected", [
    (0.286, "正溢价"),
    (0.02, "近零"),          # 上边界含界
    (0.0, "近零"),
    (-0.02, "近零"),         # 下边界含界
    (-0.029, "负溢价"),
    (None, "—"),
    (float("nan"), "—"),
    ("--", "—"),
])
def test_prem_state_label_bands_with_boundary(mod, v, expected):
    assert mod.prem_state_label(v) == expected


def test_prem_dead_constants_locked(mod, code_dir):
    """新口径常量锁：改阈值必须走发布流程并同步脚注披露与本测试。"""
    assert mod.PREM_LABEL_DEAD == 0.02
    assert mod.PREM_DEAD == 0.01
    src = (code_dir / SCRIPT).read_text(encoding="utf-8")
    assert "PREM_LABEL_DEAD = 0.02" in src
    assert "PREM_DEAD = 0.01" in src


@pytest.mark.parametrize("cur,prev,expected", [
    (0.30, 0.28, "up"),        # Δ=+0.02 > 0.01
    (0.28, 0.30, "down"),
    (0.30, 0.295, "flat"),     # |Δ|≤0.01
    (0.05, -0.05, "up"),       # ★过零：绝对差仍判贵（相对变化会失效）
    (-0.05, 0.05, "down"),
    (0.30, 0, "up"),           # ★对照日为0：绝对差判据不依赖分母
    (0.30, None, "solo"),
    (None, 0.30, "na"),
    (None, None, "na"),
    ("--", 0.30, "na"),
    (0.30, float("nan"), "solo"),
])
def test_prem_change_state_absolute_delta(mod, cur, prev, expected):
    assert mod.prem_change_state(cur, prev) == expected


def test_prem_change_state_vocabulary_subset_of_arrow(mod):
    """状态词汇必须全部在 ARROW 内（漏即 KeyError 而 fail-soft 静默丢卡）。"""
    for cur, prev in ((0.3, 0.28), (0.28, 0.3), (0.3, 0.295),
                      (0.3, None), (None, 0.3)):
        assert mod.prem_change_state(cur, prev) in mod.ARROW


def test_cell_prem_rate_na_dash_only(mod):
    assert mod.cell_prem_rate(None, 0.28) == '<td class="num na">—</td>'
    assert mod.cell_prem_rate(float("nan"), 0.28) == '<td class="num na">—</td>'


def test_cell_prem_rate_solo_white_no_arrow(mod):
    out = mod.cell_prem_rate(0.286, None)
    assert 'class="num flat"' in out
    assert "+28.6% RV" in out and "正溢价" in out and "无对照" in out
    assert "↑" not in out and "↓" not in out
    for bad in DIRECTION_COLORS:
        assert bad not in out


def test_cell_prem_rate_absolute_delta_arrows(mod):
    up = mod.cell_prem_rate(0.30, 0.28)
    assert "↑" in up and "+30.0% RV" in up and "正溢价" in up
    dn = mod.cell_prem_rate(-0.03, -0.01)
    assert "↓" in dn and "-3.0% RV" in dn and "负溢价" in dn
    fl = mod.cell_prem_rate(0.015, 0.01)
    assert "↑" not in fl and "↓" not in fl and "近零" in fl
    # 过零日照常判方向（绝对差口径的核心价值）
    cross = mod.cell_prem_rate(0.05, -0.05)
    assert "↑" in cross


def test_cell_prem_rate_all_states_no_crash_no_direction_color(mod):
    for prev in (0.28, 0.30, 0.295, None, 0, -0.05, float("nan"), "--"):
        out = mod.cell_prem_rate(0.30, prev)
        assert out.startswith('<td class="num ')
        cls = out.split('class="num ')[1].split('"')[0]
        assert cls in ("na", "flat"), f"溢价率列出现未知配色类 {cls}"
        for bad in DIRECTION_COLORS:
            assert bad not in out


def test_footnote_discloses_five_metrics(mod):
    html = mod._footnote({}, [], {}, 37)
    # ★v0.1.9 合规改版：卡面禁用「确认」字样，旧词「已确认上线」已按方案删除，
    #   本用例不再锁该词；改为锁合规侧的新表述。
    for s in ("整体保费贵贱", "下跌方向保费", "上涨方向保费",
              "下跌方向溢价率", "上涨方向溢价率",
              "正溢价", "负溢价", "近零", "绝对差",
              "口径不同不可互替"):
        assert s in html, f"脚注缺五指标披露：{s}"
    assert "不作确认" in html      # 合规禁用词以否定式声明形式落地
    assert "2%" in html and "0.01" in html      # 新口径阈值披露


# ============================ v0.1.7 组头条＋主力净比＋底部统计模块守护

def _band_row(**kw) -> dict:
    """组头条/统计模块测试用记录：默认全缺，按需给值。"""
    base = {f: None for f in ("iv_hv_ratio", "hv", "near_otm_put_iv",
                              "near_otm_call_iv", "near_atm_iv", "chg",
                              "name", "mainnet")}
    base.update(kw)
    return base


# ---------------------------------------------------- 组头保费汇总条

def test_premium_band_emits_exactly_five_white_cells(mod):
    """组头条恰五项、一律白字（na/flat）、不上任何涨跌配色。"""
    r = _band_row(iv_hv_ratio=1.07, hv=0.1056, near_otm_put_iv=0.14,
                  near_otm_call_iv=0.16, near_atm_iv=0.113)
    html = mod.premium_band(r, None)
    assert html.count("<td") == 5
    assert 'class="band"' in html or '<div class="band">' in html
    for s in ("整体保费贵贱", "下跌方向保费", "上涨方向保费",
              "下跌方向溢价率", "上涨方向溢价率"):
        assert s in html
    import re
    for cls in re.findall(r'class="num ([a-z]+)"', html):
        assert cls in ("na", "flat"), f"组头条出现涨跌配色类 {cls}"
    for bad in DIRECTION_COLORS:
        assert bad not in html


def test_premium_band_reuses_main_table_cells(mod):
    """复用主表同口径函数：读数与 cell_valuation/cell_prem_rate 逐字一致。"""
    r = _band_row(iv_hv_ratio=1.07, hv=0.1056, near_otm_put_iv=0.14,
                  near_otm_call_iv=0.16, near_atm_iv=0.113)
    html = mod.premium_band(r, None)
    assert mod.cell_valuation(1.07, None) in html
    assert mod.cell_prem_rate(
        mod.dir_prem_rate(0.14, 0.113, 0.1056), None) in html


def test_premium_band_all_missing_never_fabricated(mod):
    """全缺→五格全「—」，不得出现读数、标签或「无对照」。"""
    html = mod.premium_band(_band_row(), _band_row())
    assert html.count("—") == 5
    assert "无对照" not in html
    assert "略贵" not in html and "偏便宜" not in html


# ---------------------------------------------------- 主力净比列

@pytest.mark.parametrize("v,cls", [
    (2.5, "px-up"),      # 净流入＝红（A股红涨语义）
    (-3.2, "px-down"),    # 净流出＝绿
    (0.0, "px-flat"),     # 零＝白
])
def test_cell_mainnet_color_semantics_and_format(mod, v, cls):
    out = mod.cell_mainnet(v)
    assert f'class="num {cls}"' in out
    assert f"{v:+.2f}%" in out


def test_cell_mainnet_missing_shows_dash_never_zero(mod):
    """缺值必须是「—」，不得填 0（0 是真实读数，会被读成资金持平）。"""
    for bad in (None, float("nan"), "--", ""):
        assert mod.cell_mainnet(bad) == '<td class="num na">—</td>'


def test_cell_mainnet_is_snapshot_no_arrow(mod):
    """当日快照无对照概念：任何取值都不得出现箭头。"""
    for v in (2.5, -3.2, 0.0, None):
        assert "↑" not in mod.cell_mainnet(v)
        assert "↓" not in mod.cell_mainnet(v)


# ---------------------------------------------------- 底部统计模块

def _write_hist(root, codes_days: dict) -> None:
    """在假项目根下造 features_history.parquet。"""
    import pandas as pd
    rows = []
    for code, days in codes_days.items():
        for date, (ratio, chg) in days.items():
            rows.append({"date": date, "code": code, "name": f"{code}基金",
                         "chg": chg, "iv_hv_ratio": ratio, "hv": 0.1056,
                         "near_otm_put_iv": 0.14, "near_otm_call_iv": 0.16,
                         "near_atm_iv": 0.113})
    (root / "data" / "features").mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(root / "data" / "features" / "features_history.parquet")


_RATIO = [1.00, 1.02, 1.01, 1.05, 1.03, 1.08, 1.06, 1.10]
_CHG = [0.1, 0.2, 0.15, 0.30, 0.25, 0.40, 0.35, 0.50]


@pytest.fixture
def follow_root(tmp_path, monkeypatch, mod):
    """组主 510050 ＋无自身期权成员 512880 各造 8 个交易日，项目根指向假根。

    成员行的价格端取它**自身**涨跌幅，故无期权的成员同样有事件——这正是用户要求
    的「不受有没有期权对应影响」。★换项目根必须清空模块级历史缓存，否则会读到
    上一个用例项目根的历史，形成假通过或假失败。
    """
    days = {f"2026120{i + 1}": (_RATIO[i], _CHG[i]) for i in range(8)}
    _write_hist(tmp_path, {"510050": days, "512880": days})
    monkeypatch.setattr(mod, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(mod, "_follow_history_cache", {})
    return tmp_path


def _gft(mod, data_date, owner="510050", codes=("510050", "512880")):
    """按 v0.1.8 真实调用路径渲染一张组内跟随度表。"""
    names = {"510050": "上证50ETF华夏", "512880": "证券ETF"}
    return mod.group_follow_table(mod._follow_history(data_date), owner,
                                  list(codes), names, data_date)


def _mk_hist(tmp_path, monkeypatch, mod, codes_days):
    _write_hist(tmp_path, codes_days)
    monkeypatch.setattr(mod, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(mod, "_follow_history_cache", {})
    return tmp_path


def test_follow_events_only_counts_real_changes(tmp_path, monkeypatch, mod):
    """事件＝组主保费「变贵／变便宜」；持平（死区内）不算一次变化、不计入。"""
    _mk_hist(tmp_path, monkeypatch, mod,
             {"510050": {f"2026120{i + 1}": (1.00 + 0.001 * i, 0.10)
                         for i in range(8)},            # 日变化 0.1% < 1% 死区
              "512880": {f"2026120{i + 1}": (1.0, 0.10) for i in range(8)}})
    evs = mod._follow_events(mod._follow_history("20261208"), "510050", "512880")
    assert all(len(e) == 0 for e in evs), "死区内抖动被当成了贵贱变化"
    html = _gft(mod, "20261208")
    assert "不足" in html and "<table" not in html, "无变化事件仍硬出表格＝伪读数"


def test_follow_rate_direction_semantics(tmp_path, monkeypatch, mod):
    """★跟随定义：保费变贵当日标的下跌或持平＝跟随；上涨＝未跟随。"""
    up_prem = {f"2026120{i + 1}": (0.90 + 0.02 * i, 0.10) for i in range(8)}
    follow = {f"2026120{i + 1}": (1.0, -0.30) for i in range(8)}     # 全跌→全跟随
    against = {f"2026120{i + 1}": (1.0, 0.30) for i in range(8)}    # 全涨→零跟随
    _mk_hist(tmp_path, monkeypatch, mod,
             {"510050": up_prem, "512880": follow, "510300": against})
    hist = mod._follow_history("20261208")
    yes = mod._follow_rate(mod._follow_events(hist, "510050", "512880")[0])
    no = mod._follow_rate(mod._follow_events(hist, "510050", "510300")[0])
    assert yes[0] == 100 and yes[1] == yes[2] >= 5, yes
    assert no[0] == 0 and no[1] == 0 and no[2] >= 5, no


def test_follow_rate_flat_counts_as_no_trend_rising(tmp_path, monkeypatch, mod):
    """「趋势没有起来」＝持平也算跟随；变便宜当日上涨同样算跟随。"""
    down_prem = {f"2026120{i + 1}": (1.20 - 0.02 * i, 0.10) for i in range(8)}
    flat = {f"2026120{i + 1}": (1.0, 0.0) for i in range(8)}
    up = {f"2026120{i + 1}": (1.0, 0.20) for i in range(8)}
    _mk_hist(tmp_path, monkeypatch, mod,
             {"510050": down_prem, "512880": flat, "510300": up})
    hist = mod._follow_history("20261208")
    assert mod._follow_rate(mod._follow_events(hist, "510050", "512880")[0])[0] == 100
    assert mod._follow_rate(mod._follow_events(hist, "510050", "510300")[0])[0] == 100


def test_group_follow_table_member_without_option(mod, follow_root):
    """★核心需求：无自身期权的成员照样入表出数（保费端组主、价格端自身涨跌）。"""
    html = _gft(mod, "20261208")
    assert "证券ETF" in html and "512880" in html
    assert "%·" in html, "格内未给出跟随率与分数"
    rows = [seg for seg in html.split("<tbody>")[1].split("<tr")[1:] if seg.strip()]
    assert len(rows) == 2, "组内每只标的都要成行"
    for seg in rows:
        assert seg.count("<td") == 6, f"行内 td 数与表头不齐：{seg[:80]}"


def test_group_follow_table_header_is_owner_premium_reading(mod, follow_root):
    """表头＝组主五项保费当日读数＋档位，格式与主表／组头条一致。"""
    html = _gft(mod, "20261208")
    head = html.split("<thead>")[1]
    assert "<th>标的（组内）</th>" in head
    assert html.count("<th>") == 6, "表头须恰为「标的＋五项保费」共 6 列"
    assert "1.10" in head, "表头未显示组主整体保费当日读数"
    assert "略贵" in head, "表头未显示档位（贵一点还是贵了很多）"
    assert "数据截至 20261208" in html


def test_group_follow_table_compliance_words(mod, follow_root):
    """合规与口径披露不得缺；「变贵算看跌」必须标为登记约定而非方向判断。

    ★v0.1.9：表改名「历史路径背景」并改为折叠，声明句按方案第四节写作
    「不作确认、不作因果、不作警报主依据」，故锁新句；买卖建议声明在脚注里。
    """
    html = _gft(mod, "20261208")
    for s in ("不作确认、不作因果、不作警报主依据", "登记约定", "持平不算变化",
              "事实统计", "不反推、不伪造"):
        assert s in html, f"历史路径背景表缺口径/合规披露：{s}"
    assert "不构成买卖建议" in mod._footnote({}, [], {}, 37)


def test_group_follow_table_tier_breakdown(mod, tmp_path, monkeypatch):
    """格内小字档位分布：按固定档序输出变化当天的档位计数，能区分贵一点/贵很多。"""
    owner = {f"2026120{i + 1}": (0.92 + 0.03 * i, 0.10) for i in range(8)}
    member = {f"2026120{i + 1}": (1.0, -0.10) for i in range(8)}
    _mk_hist(tmp_path, monkeypatch, mod, {"510050": owner, "512880": member})
    html = _gft(mod, "20261208")
    cells = re.findall(r"<td class='num flat'>(.*?)</td>", html)
    assert cells, html[:200]
    assert re.search(r"便宜\d+·合理\d+·略贵\d+", cells[0]), cells[0]


def test_group_follow_table_sorted_and_marks_top3(mod, tmp_path, monkeypatch):
    """行按「整体保费」列跟随率降序、无率者沉底，并标出前三位。"""
    owner = {f"2026120{i + 1}": (0.90 + 0.02 * i, 0.10) for i in range(8)}
    follow = {f"2026120{i + 1}": (1.0, -0.20) for i in range(8)}
    against = {f"2026120{i + 1}": (1.0, 0.20) for i in range(8)}
    _mk_hist(tmp_path, monkeypatch, mod,
             {"510050": owner, "512880": follow, "510300": against})
    html = _gft(mod, "20261208", codes=("510300", "512880"))
    assert html.index("512880") < html.index("510300"), "未按整体保费列降序"
    assert "整体保费列第1位" in html and "整体保费列第2位" in html
    assert "整体保费列第3位" not in html, "只有两只标的却标了第三位"


def test_group_follow_table_is_white_only(mod, follow_root):
    """跟随率只数方向不表好坏：一律白字，禁上任何涨跌色。"""
    html = _gft(mod, "20261208")
    for bad in DIRECTION_COLORS:
        assert bad not in html, f"跟随度表出现涨跌配色类 {bad}"
    assert "num flat" in html
    assert mod.FOLLOW_MIN_N == 5


def test_group_follow_table_truncates_at_data_date(mod, follow_root):
    """★防未来数据泄漏：截至 20261205 只剩 4 个相邻日 <5 ⇒ 整表不出跟随率。"""
    html = _gft(mod, "20261205")
    assert "不足" in html and "<table" not in html
    assert "%·" not in html


def test_group_follow_table_missing_price_never_backfilled(
        tmp_path, monkeypatch, mod):
    """标的价格缺值的那天不配对、不计入分母，绝不反推。"""
    owner = {f"2026120{i + 1}": (0.90 + 0.02 * i, 0.10) for i in range(8)}
    hole = {f"2026120{i + 1}": (1.0, (None if i in (2, 3) else -0.2))
            for i in range(8)}
    _mk_hist(tmp_path, monkeypatch, mod, {"510050": owner, "512880": hole})
    evs = mod._follow_events(mod._follow_history("20261208"), "510050", "512880")[0]
    assert len(evs) == 5, f"缺价日未剔除，事件数 {len(evs)}"


def test_group_follow_table_failure_discloses_instead_of_fabricating(mod):
    """表内异常→如实披露未能生成，不得留空区块或填占位数值。"""
    html = mod.group_follow_table(None, "510050", ["510050"], {}, "20261208")
    assert "未能生成" in html and "不以估算或占位数值填充" in html
    assert "<table" not in html


def test_group_follow_table_header_needs_same_day_row(mod, follow_root):
    """表头读数必须来自本卡数据日：组主当日无行就如实报错，不拿更早一天冒充当日。"""
    html = _gft(mod, "20261231")     # 表内最新只到 20261208
    assert "未能生成" in html and "<table" not in html


def test_render_inlines_follow_table_and_drops_bottom_module(mod, follow_root):
    """v0.1.8 落位：表内嵌每组主表之后，底部大表整体删除。

    ★v0.1.9：表改名「历史路径背景」，格内口径改叫「同向天数÷变化天数」，
    旧词「跟随天数÷变化天数」按方案第五节禁用词登记要求不再出现。
    """
    cur = pd.concat([_mk_frame("510050", 1, 1.07),
                     _mk_frame("512880", 0, None)])
    html = mod.render(cur, cur.iloc[0:0], "20261208", "20261207", {}, {}, 37)
    assert html.count("<th>标的（组内）</th>") == 1
    assert "保费变动与价格涨跌的跟随关系" not in html, "底部旧统计模块未删除"
    assert "同向天数÷变化天数" in mod._footnote({}, [], {}, 37)
    assert "跟随天数÷变化天数" not in mod._footnote({}, [], {}, 37)
    assert "底部统计模块口径" not in mod._footnote({}, [], {}, 37)


def test_render_no_follow_table_for_fallback_group(mod, follow_root):
    """兜底组无组主保费序列＝无统计对象，不渲染跟随表，也不得报异常。"""
    html = mod.render(_mk_frame("512880", 0, None),
                      _mk_frame("512880", 0, None).iloc[0:0],
                      "20261208", "20261207", {}, {}, 37)
    assert "<th>标的（组内）</th>" not in html
    assert "未能生成" not in html, "无统计对象不是异常，不得报异常"


def test_render_discloses_when_history_unreadable(mod, follow_root, monkeypatch):
    """历史读不到＝异常：必须如实披露，不得静默消失被当成无异常。"""
    def boom(_d):
        raise RuntimeError("no parquet")
    monkeypatch.setattr(mod, "_follow_history", boom)
    cur = _mk_frame("510050", 1, 1.07)
    html = mod.render(cur, cur.iloc[0:0], "20261208", "20261207", {}, {}, 37)
    assert "全历史特征表读取失败" in html


def test_follow_history_cache_reuses_one_read(mod, follow_root, monkeypatch):
    """多组复用同一次读取：逐组重读＝白烧 IO。"""
    calls = {"n": 0}
    real = pd.read_parquet

    def spy(*a, **kw):
        calls["n"] += 1
        return real(*a, **kw)

    monkeypatch.setattr(pd, "read_parquet", spy)
    for _ in range(3):
        mod._follow_history("20261208")
    assert calls["n"] == 1, f"历史表被重复读取 {calls['n']} 次"


def test_follow_events_reuse_main_table_thresholds(mod, follow_root):
    """★同一张卡不得有两套阈值：贵贱变化判据必须来自主表的 tri_state／
    prem_change_state，比值三项用相对变化、溢价率两项用绝对差。"""
    import inspect
    body = inspect.getsource(mod._follow_events)
    assert "tri_state(" in body and "prem_change_state(" in body
    assert "price_state(" in body
    for banned in ("0.98", "1.02", "abs(", "> 0.01", "< -0.01"):
        assert banned not in body, f"跟随判定自造了阈值 {banned}"


# ------------------------------------------- sticky 前提与模块信息记录

def test_extra_css_unlocks_sticky(mod):
    """组顶锁定的前提：祖先 overflow 必须放开，否则 sticky 静默失效。"""
    assert "overflow:visible" in mod.EXTRA_CSS
    assert ".gtop{position:sticky" in mod.EXTRA_CSS


def test_render_concatenates_extra_css(mod):
    cur = _mk_frame("510050", 1, 1.07)
    html = mod.render(cur, cur.iloc[0:0], "20261229", "20261228", {}, {}, 37)
    assert mod.CSS + mod.EXTRA_CSS in html, "EXTRA_CSS 未随 render 拼接生效"


def test_render_drops_band_for_fallback_group(mod):
    """兜底组无组主 ⇒ 不出组头条（不得拿成员冒充组主算估值）。"""
    cur = _mk_frame("512880", 0, None)
    html = mod.render(cur, cur.iloc[0:0], "20261229", "20261228", {}, {}, 37)
    assert '<div class="band">' not in html
    assert html.count("<th>主力净比") == 1


def test_module_info_records_v017(mod):
    mi = mod.MODULE_INFO
    assert mi["version"] == mod.SCRIPT_VERSION
    for fn in ("premium_band", "cell_mainnet"):
        assert fn in mi["key_functions"], f"新函数未登记声明：{fn}"
    feats = " ".join(mi["preserved_features"])
    assert "主力净比" in feats and "组头" in feats
    pits = " ".join(mi["known_pitfalls"])
    assert "v0.1.7" in pits
    assert "overflow" in pits
    assert "未来数据泄漏" in pits


def test_module_info_records_v018(mod):
    mi = mod.MODULE_INFO
    for fn in ("_owner_metrics", "_owner_tiers", "_owner_reading",
               "_follow_history", "_follow_events", "_follow_rate",
               "_tier_text", "group_follow_table"):
        assert fn in mi["key_functions"], f"v0.1.8 新函数未登记声明：{fn}"
    assert "follow_stats_table" not in mi["key_functions"], "已删函数仍挂在清单上"
    feats = " ".join(mi["preserved_features"])
    assert "事实计数统计" in feats and "不受有没有期权" in feats
    pits = " ".join(mi["known_pitfalls"])
    assert "登记约定" in pits and "净倾斜" in pits