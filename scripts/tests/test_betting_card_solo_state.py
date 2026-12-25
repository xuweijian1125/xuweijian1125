"""06c 解读卡「无对照」(solo) 态守护测试（批7 · v0.1.1）。

背景：原先 `tri_state` 把「当日就缺」与「当日有值、只是对照日缺」合并为同一
`na` 态，`cell_bet` 随即连当日真实数值一起丢弃渲染成「—」。实测 20261223 是
到期日（近月合约当日全部到期，近月桶被 03 的剩余期限中位数 <0.005 年闸主动
跳过，五个 near_* 字段非空 0/23），而 20261224 非空 6/23、510050 认沽 IV ＝
0.13386666…——明明有值却整片空白，每月白丢两天信息。

修复：拆出第四态 `solo`（当日有值、对照日缺）→ 照常给出当日水平读数＋标注
「无对照」，且一律白字、不上涨跌色。本卡颜色语义编码的是「比昨日贵／便宜」，
无对照时该比较不成立，上色＝凭空造出一个方向，与「不伪造」原则冲突。

★本文件最关键的一条是 `test_state_sets_fully_covered`：`ARROW`、`cell_px`、
`_cls` 三处都用字典下标取状态，而 `run()` 是 fail-soft（任何异常只 print
「[跳过]」并 return 0）⇒ 将来再加状态却漏同步任一消费点，后果是**整张解读卡
静默不生成、日链照常绿**，属最难发现的一类回归。该测试用 AST 从源码提取状态
字面量集合与内联字典键集合做全覆盖比对，不依赖人工维护清单。

只调用纯函数、不跑 `run()`，故无需设置项目根环境变量、不触碰任何真实产物。
"""
from __future__ import annotations

import ast

import pytest

SCRIPT = "06c_betting_card.py"

# tri_state 的完整状态域（含批7 新增的 solo）
TRI_STATES = {"up", "down", "flat", "solo", "na"}
# 涨跌配色前缀：solo 态绝不允许出现其中任何一个
DIRECTION_COLORS = ("put-up", "put-down", "call-up", "call-down",
                    "px-up", "px-down")


# ------------------------------------------------------------------ AST 辅助

def _func_node(tree: ast.AST, name: str) -> ast.FunctionDef:
    """取模块顶层函数节点。"""
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"源码里找不到顶层函数 {name}（被改名或挪进类里了？）")


def _return_states(fn: ast.FunctionDef) -> set[str]:
    """提取形如 `return <表达式>, "状态"` 的状态字面量。

    tri_state／price_state 的每个 return 都是二元组且第二个元素是字符串常量，
    故可静态穷举其返回域——这正是「加了状态却漏同步消费者」能被抓住的前提。
    """
    out: set[str] = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.Return) or not isinstance(node.value, ast.Tuple):
            continue
        elts = node.value.elts
        if (len(elts) == 2 and isinstance(elts[1], ast.Constant)
                and isinstance(elts[1].value, str)):
            out.add(elts[1].value)
    return out


# ------------------------------------------------------------------ fixtures

@pytest.fixture
def mod(script_loader):
    """script_loader 内部已缓存，函数级 fixture 不会重复执行模块顶层。"""
    return script_loader(SCRIPT)


@pytest.fixture(scope="module")
def tree(code_dir) -> ast.AST:
    return ast.parse((code_dir / SCRIPT).read_text(encoding="utf-8"))


# ------------------------------------------------------- _as_float 归一缺值

def test_as_float_normalizes_every_kind_of_missing(mod):
    """缺值识别必须覆盖 None／NaN／字符串占位符，且 0 是真读数不得当缺。"""
    assert mod._as_float(None) is None
    assert mod._as_float(float("nan")) is None
    assert mod._as_float("--") is None
    assert mod._as_float("abc") is None
    assert mod._as_float(0) is not None          # ★0 是真读数
    assert mod._as_float(0) == 0
    assert mod._as_float(0.1339) == pytest.approx(0.1339)
    assert mod._as_float("0.1339") == pytest.approx(0.1339)


# ------------------------------------------------------------- tri_state 分流

@pytest.mark.parametrize("cur,prev,expected", [
    # solo：当日有值、对照日缺（三种缺法都要认）
    (0.13386666666666666, None, "solo"),
    (0.13386666666666666, float("nan"), "solo"),
    (0.13386666666666666, "--", "solo"),
    # na：当日就缺（哪怕对照日有值，也绝不反推）
    (None, 0.13, "na"),
    (float("nan"), 0.13, "na"),
    ("--", 0.13, "na"),
    (None, None, "na"),
    # 正常三态：相对变化超 1% 死区才判涨跌
    (0.14, 0.13, "up"),          # +7.69%
    (0.12, 0.13, "down"),        # -7.69%
    (0.1338, 0.1339, "flat"),    # -0.07%，落在死区内
])
def test_tri_state_dispatch(mod, cur, prev, expected):
    _txt, st = mod.tri_state(cur, prev)
    assert st == expected


def test_tri_state_solo_returns_today_reading(mod):
    """solo 必须给出当日真实水平读数，四位小数与既有格式一致。"""
    txt, st = mod.tri_state(0.13386666666666666, None)
    assert st == "solo"
    assert txt == "0.1339"


def test_tri_state_na_returns_dash_only(mod):
    txt, st = mod.tri_state(None, 0.13)
    assert (txt, st) == ("—", "na")


def test_tri_state_zero_prev_is_flat_not_crash(mod):
    """对照日为 0 的除零保护：判 flat、给当日读数，不得抛异常。"""
    txt, st = mod.tri_state(0.1339, 0)
    assert st == "flat" and txt == "0.1339"


def test_tri_state_dead_zone_is_parameterized(mod):
    """死区必须仍是可传参数，写死会让脚注披露的口径与实现脱钩。"""
    assert mod.tri_state(0.1339, 0.1335, dead=0.10)[1] == "flat"
    assert mod.tri_state(0.1339, 0.1335, dead=0.001)[1] == "up"


def test_tri_state_returns_exactly_the_five_states(tree):
    """静态穷举：tri_state 的返回域就是这五个，多一个少一个都要复核消费点。"""
    assert _return_states(_func_node(tree, "tri_state")) == TRI_STATES


# ------------------------------------------------------ 当日缺绝不反推（铁律）

def test_missing_today_never_backfilled_from_prev(mod):
    """当日缺就只能是「—」，对照日的值一个字符都不许漏进格子。"""
    html = mod.cell_bet(None, 0.13, "put")
    assert 'class="num na"' in html
    assert "—" in html
    assert "0.13" not in html
    assert "无对照" not in html


# ------------------------------------------------------------ solo 不上涨跌色

def test_solo_cell_bet_gives_reading_without_direction_color(mod):
    html = mod.cell_bet(0.13386666666666666, None, "put")
    assert 'class="num flat"' in html      # 白字＝持平语义
    assert "0.1339" in html                # 当日读数在
    assert "无对照" in html                 # 小标在
    for bad in DIRECTION_COLORS:
        assert bad not in html, f"solo 态出现涨跌色 {bad}＝凭空造方向"
    assert "↑" not in html and "↓" not in html


def test_solo_cell_bet_ignores_side_prefix(mod):
    """认沽／认购两侧都不得因 side 前缀给 solo 上色。"""
    for side in ("put", "call"):
        html = mod.cell_bet(0.16215, None, side)
        assert 'class="num flat"' in html
        for bad in DIRECTION_COLORS:
            assert bad not in html


def test_cell_bet_all_five_branches(mod):
    """五分支逐一核验：na／solo 白字，up/down 上色带箭头，flat 白字无箭头。"""
    assert 'class="num na"' in mod.cell_bet(None, None, "put")
    assert 'class="num flat"' in mod.cell_bet(0.1339, None, "put")
    up = mod.cell_bet(0.14, 0.13, "put")
    assert 'class="num put-up"' in up and "↑" in up
    down = mod.cell_bet(0.12, 0.13, "call")
    assert 'class="num call-down"' in down and "↓" in down
    flat = mod.cell_bet(0.1338, 0.1339, "put")
    assert 'class="num flat"' in flat and "↑" not in flat and "↓" not in flat


def test_cell_px_solo_is_flat_without_arrow(mod):
    html = mod.cell_px(2.83, "solo", lambda v: f"{v:.2f}")
    assert "px-flat" in html
    assert "2.83" in html
    for bad in ("px-up", "px-down"):
        assert bad not in html
    assert "↑" not in html and "↓" not in html


def test_cls_solo_is_flat(mod):
    """折叠区一律白字（持平语义），无数据用灰色；solo 归白字。"""
    assert mod._cls("solo") == "flat"
    assert mod._cls("na") == "na"
    for st in ("up", "down", "flat"):
        assert mod._cls(st) == "flat"


def test_arrow_gives_no_arrow_for_solo_and_na(mod):
    """箭头暗示「相对昨日的变化」，solo／na／flat 三态都必须是空串。"""
    assert mod.ARROW["solo"] == ""
    assert mod.ARROW["na"] == ""
    assert mod.ARROW["flat"] == ""
    assert mod.ARROW["up"] == "↑" and mod.ARROW["down"] == "↓"


# ------------------------------------------- ★状态集合全覆盖（防将来漏同步）

def test_state_sets_fully_covered(mod, tree):
    """ARROW／cell_px／_cls 对 tri_state 与 price_state 的**每一个**状态都
    必须可用。漏一个即 KeyError，而 run() 是 fail-soft ⇒ 整张卡静默不生成。

    ★用实调而非静态比对字典键：`cell_px` 对 na 走的是提前 return、字典里
    并没有 na，但行为完全正确——真正的不变量是「任何状态都不得抛异常」，
    锁实现细节（字典必须含哪些键）会把正确代码判成失败。
    """
    tri = _return_states(_func_node(tree, "tri_state"))
    px = _return_states(_func_node(tree, "price_state"))
    assert "solo" in tri, "solo 态从 tri_state 里消失了"
    assert "na" in px, "price_state 的 na 态消失了"
    union = sorted(tri | px)

    hint = ("抛异常，而 06c 的 run() 是 fail-soft（异常只 print「[跳过]」并 "
            "return 0），后果是整张解读卡静默不生成、日链照常绿")

    for st in union:
        assert st in mod.ARROW, f"ARROW 缺状态 {st}：{hint}"

        # cell_px：实调，任何状态都不得抛异常，且必须产出一个 td
        out = mod.cell_px(1.2345, st, lambda v: f"{v:.4f}")
        assert out.startswith("<td class=\"num "), f"cell_px({st}) 输出异常：{out}"

        # _cls：实调
        assert mod._cls(st) in ("flat", "na"), f"_cls({st}) 返回了未知配色"

        # cell_bet：实调，且产出的配色类必须在白名单内——防止将来加状态时
        # 走进 `f"{side}-{st}"` 兜底、静默产出一个 CSS 里不存在的类名
        for side in ("put", "call"):
            bet = mod.cell_bet(0.1339, None if st in ("solo",) else 0.13, side)
            cls = bet.split('class="num ')[1].split('"')[0]
            assert cls in ("na", "flat", "put-up", "put-down",
                           "call-up", "call-down"), \
                f"cell_bet 在状态 {st}/{side} 下产出了未知配色类 {cls}"


# ------------------------------------------------------------ MODULE_INFO 记录

def test_module_info_records_solo_state(mod):
    mi = mod.MODULE_INFO
    assert mi["version"] == mod.SCRIPT_VERSION       # 版本必须引用而非常量漂移
    assert "_as_float" in mi["key_functions"]
    feats = " ".join(mi["preserved_features"])
    assert "无对照" in feats
    assert "当日缺数据一律显示破折号" in feats          # 措辞已限定为「当日」
    assert "不判涨跌也不上色" in feats
    pits = " ".join(mi["known_pitfalls"])
    assert "v0.1.1" in pits                          # 批7 记录在案


def test_footnote_explains_solo_vs_na(code_dir):
    """脚注必须向读者讲清「无对照」与「—」的区别及其到期日成因。

    用源码文本锁而非调用 _footnote：该函数参数会随卡片演进而变，
    锁文案存在性比锁签名更耐用。
    """
    src = (code_dir / SCRIPT).read_text(encoding="utf-8")
    assert "「无对照」与「—」的区别" in src
    assert "当日读数真实存在" in src
    assert "当日就没有该读数" in src
    assert "到期日" in src and "0.005" in src     # 写明最常见成因与闸值
    assert "不判「比昨日贵／便宜」" in src
