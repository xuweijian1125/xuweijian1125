# -*- coding: utf-8 -*-
"""两融杠杆资金人话节守护测试（06c v0.1.12，P1 纯展示）。

锁四件事：
A. 判据沿用 06 日报 _margin_suffix（P0 拍板）：d5<=-0.10 快速去杠杆、
   <0 去杠杆、>=0 加杠杆或未去杠杆，无持平死区；rb>=1.005 标（净偿还）；
B. 缺值不反推（全缺/部分缺/d5 缺）、异常只输出「本节暂不可用」不抛出、
   常量开关翻转生效（monkeypatch，不永久污染共享模块）；
C. 集成：两融节挂在「接下来看」段后、</div></details> 前；五段式仍在；
   新节无裸方向词、无术语、禁词只允许否定句白名单；数字全动态；
D. 判定层零触碰：除 plain_interpret 与新增函数外，全部函数源码与
   v0.3.56 发布副本逐字一致；MODULE_INFO inputs 不变（无新数据加载）。
"""
from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
OLD_RELEASE = SCRIPTS_DIR / "releases" / "v0.3.56" / "code" / "06c_betting_card.py"
NEW_CODE = SCRIPTS_DIR / "code" / "06c_betting_card.py"

MARGIN_KEY = "两融杠杆资金"


def _strip_tags(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", html))


def _margin_row(bal=1387638057.0, d5=-0.02537, rb=1.1476) -> dict:
    return {"margin_balance": bal, "margin_deleverage_5d": d5,
            "margin_repay_buy_ratio": rb}


@pytest.fixture
def mod(script_loader):
    return script_loader("06c_betting_card.py")


# ── A 组：判据边界（06 口径，无持平死区）─────────────────────────────

@pytest.mark.parametrize("d5,word", [
    (-0.10, "快速去杠杆"),      # 边界含等号
    (-0.25, "快速去杠杆"),
    (-0.099, "去杠杆"),
    (-0.0001, "去杠杆"),
    (0.0, "加杠杆或未去杠杆"),   # 0 归入未去杠杆，不造持平态
    (0.01708, "加杠杆或未去杠杆"),
])
def test_d5_thresholds(mod, d5, word):
    html = mod.build_06c_margin_narrative(_margin_row(d5=d5))
    assert f"杠杆资金在{word}" in html
    assert "基本持平" not in html


@pytest.mark.parametrize("rb,tag", [
    (1.005, True),    # 边界含等号（06 口径：显示 .2f 防 1.00 自相矛盾）
    (1.2455, True),
    (1.004, False),
    (1.0, False),
    (0.98, False),
])
def test_repay_ratio_tag(mod, rb, tag):
    html = mod.build_06c_margin_narrative(_margin_row(rb=rb))
    assert ("（净偿还）" in html) == tag


def test_balance_unit_yuan_to_yi(mod):
    html = mod.build_06c_margin_narrative(_margin_row(bal=1387638057.0))
    assert "两融余额13.88亿元" in html   # 元 /1e8，禁直接当亿元


def test_wording_redlines(mod):
    html = mod.build_06c_margin_narrative(_margin_row())
    assert "按06日报口径" in html
    assert "不能说明会压制价格" in html
    assert "也不能说明方向" in html
    assert "只是推测" in html
    assert "可能是获利了结、风险偏好变化或被动调整" in html


# ── B 组：缺值 / 异常 / 开关 ─────────────────────────────────────────

def test_all_missing_no_backfill(mod):
    for r in ({}, _margin_row(bal=None, d5=None, rb=None),
              _margin_row(bal=float("nan"), d5=float("nan"),
                          rb=float("nan"))):
        html = mod.build_06c_margin_narrative(r)
        assert html == f"<p><b>{MARGIN_KEY}</b>：今天没有读到两融，不推断。</p>"


def test_partial_missing_no_backfill(mod):
    html = mod.build_06c_margin_narrative(_margin_row(bal=None, rb=None))
    assert "两融余额无读数" in html
    assert "偿还买入比" not in html          # 缺项省略，不反推
    assert "杠杆资金在去杠杆" in html        # d5 有值仍可判
    html2 = mod.build_06c_margin_narrative(_margin_row(rb=None))
    assert "偿还买入比" not in html2


def test_d5_missing_no_state(mod):
    html = mod.build_06c_margin_narrative(_margin_row(d5=None))
    assert "5日变化无读数" in html
    assert "杠杆资金在" not in html          # d5 缺不判三态
    assert "不推断" in html
    assert "两融余额13.88亿元" in html       # 有值项照常展示


def test_exception_fail_soft(mod):
    for bad in (object(), None, 42, "x"):
        html = mod.build_06c_margin_narrative(bad)   # 不抛异常即合格
        assert "本节暂不可用" in html
        assert MARGIN_KEY in html


def test_exception_inside_does_not_kill_plain(mod):
    """新节内部异常（_as_float 未捕获的异常类型）只降级本节，
    plain_interpret 主体五段式照常生成，不走「未能生成」兜底。"""
    class Evil:
        def __float__(self):
            raise RuntimeError("boom")

    r = _margin_row(bal=Evil())
    r.update({"chg": 1.4, "share": 686.86, "mainnet": 0.17,
              "has_option": 1})
    html = mod.plain_interpret(
        "20261231", "上证50ETF华夏", "510050", {}, None, "缺值",
        ("样本不足", "样本不足", [], "观察", ""), r, None)
    assert "本节暂不可用" in html
    assert "未能生成" not in html
    assert "今天发生了什么" in html and "接下来看" in html


def test_enable_constant_default_true(mod):
    assert mod.ENABLE_06C_MARGIN_NARRATIVE is True


def test_switch_off_hides_section(mod, monkeypatch):
    monkeypatch.setattr(mod, "ENABLE_06C_MARGIN_NARRATIVE", False)
    html = mod.plain_interpret(
        "20261231", "上证50ETF华夏", "510050", {}, None, "缺值",
        ("样本不足", "样本不足", [], "观察", ""), _margin_row(), None)
    assert MARGIN_KEY not in html
    assert "接下来看" in html               # 主体不受开关影响


# ── C 组：集成挂接 / 文案红线 / 数字动态 ─────────────────────────────

def _plain(mod, r):
    return mod.plain_interpret(
        "20261231", "上证50ETF华夏", "510050", {}, None, "缺值",
        ("样本不足", "样本不足", [], "观察", ""), r, None)


def test_section_position_and_five_sections(mod):
    html = _plain(mod, _margin_row())
    assert MARGIN_KEY in html
    i_obs = html.index("接下来看")
    i_margin = html.index(MARGIN_KEY)
    i_close = html.index("</div></details>")
    assert i_obs < i_margin < i_close
    text = _strip_tags(html)
    for label in ("今天发生了什么", "这代表", "可能动机", "不能误读成", "接下来看"):
        assert label in text, f"五段式缺段：{label}"


def test_missing_owner_path(mod):
    html = _plain(mod, {})
    assert "今天没有读到两融，不推断" in html
    assert "未能生成" not in html


def test_no_bare_direction_or_jargon(mod):
    for r in (_margin_row(), {}, _margin_row(d5=-0.2),
              _margin_row(d5=0.05, rb=0.9)):
        sec = mod.build_06c_margin_narrative(r)
        assert "看跌" not in sec and "看涨" not in sec
        for term in ("分位", "IV", "PCR", "GEX", "偏度", "虚值", "平值"):
            assert term not in sec, f"术语泄漏：{term}"


def test_banned_words_only_negation_whitelist(mod):
    joined = "".join(mod.build_06c_margin_narrative(r) for r in (
        _margin_row(), _margin_row(d5=-0.2), _margin_row(d5=0.05), {}))
    for w in ("博反弹", "抄底", "风险低", "下跌概率低", "震荡确认",
              "大资金进场", "恐慌确认"):
        assert w not in joined, f"禁用词：{w}"
    # 「压制价格」只允许出现在否定句白名单里
    for mt in re.finditer("压制价格", joined):
        assert "不能说明会" in joined[max(0, mt.start() - 10):mt.start()]


def test_numbers_dynamic(mod):
    h1 = mod.build_06c_margin_narrative(_margin_row())
    h2 = mod.build_06c_margin_narrative(
        _margin_row(bal=5177157511.0, d5=-0.00567, rb=1.2455))
    assert "13.88亿元" in h1 and "-2.5%" in h1 and "1.15" in h1
    assert "51.77亿元" in h2 and "-0.6%" in h2 and "1.25" in h2
    assert "13.88亿元" not in h2            # 禁写死示例数字


def test_interpret_does_not_recompute(mod):
    src = inspect.getsource(mod.plain_interpret)
    for forbidden in ("owner_alert_profile(", "build_group_data(",
                      "apply_cooldown(", "group_alert_card("):
        assert forbidden not in src, f"解读层重算判定：{forbidden}"
    assert "build_06c_margin_narrative(r)" in src
    assert "ENABLE_06C_MARGIN_NARRATIVE" in src


# ── D 组：判定层零触碰（全函数源码锁，基线 v0.3.56）──────────────────

def _func_sources(path: Path) -> dict[str, str]:
    src = path.read_text(encoding="utf-8-sig")
    tree = ast.parse(src)
    out = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            seg = ast.get_source_segment(src, node)
            if seg is not None:
                out[node.name] = seg
    return out


def test_only_plain_and_new_func_changed_vs_v0356():
    if not OLD_RELEASE.exists():
        pytest.skip("v0.3.56 发布副本不在场（回滚场景），跳过源码对账")
    old = _func_sources(OLD_RELEASE)
    new = _func_sources(NEW_CODE)
    added = set(new) - set(old)
    removed = set(old) - set(new)
    changed = {k for k in set(old) & set(new) if old[k] != new[k]}
    assert added == {"build_06c_margin_narrative"}, f"意外新增函数：{added}"
    assert not removed, f"函数消失：{removed}"
    assert changed == {"plain_interpret"}, f"判定层被改动：{changed}"


def test_module_info_inputs_unchanged():
    import auto_version
    if not OLD_RELEASE.exists():
        pytest.skip("v0.3.56 发布副本不在场，跳过 MODULE_INFO 对账")
    old_info, _ = auto_version.load_module_info_static(OLD_RELEASE)
    new_info, _ = auto_version.load_module_info_static(NEW_CODE)
    assert new_info.get("inputs") == old_info.get("inputs"), \
        "P1 不得新增数据加载（inputs 变了）"
    assert "build_06c_margin_narrative" in new_info.get("key_functions", [])
    assert any("v0.1.12" in s for s in new_info.get("preserved_features", []))