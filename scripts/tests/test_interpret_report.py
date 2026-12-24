"""06r 数据解读报告测试（2026-11-29 第一步）。

定位约束（必须锁死）：
1. 06r 是**内部自用判断层**，不得对外发布；
2. 判定逻辑**零复制**——必须复用 06 的函数，不得另写一套；
3. 与 06 判定一致（同一批函数，差异应为 0）。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent


def _load_06r():
    p = _ROOT / "code" / "06r_interpret_report.py"
    spec = importlib.util.spec_from_file_location("_t_06r", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t_06r"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_declares_internal_only():
    """脚本必须声明仅内部自用，且输出含使用边界。"""
    text = (_ROOT / "code" / "06r_interpret_report.py").read_text(encoding="utf-8")
    assert "内部自用" in text
    assert "不得对外发布" in text or "禁止对外发布" in text


def test_no_duplicated_judgment_logic():
    """判定逻辑不得复制：应调用 06 的函数，不得自定义信号收集。"""
    text = (_ROOT / "code" / "06r_interpret_report.py").read_text(encoding="utf-8")
    # 必须复用 06 的 _collect_signals_for
    assert "_collect_signals_for" in text
    # 不得自己实现信号收集函数（防复制）
    assert "def _collect_signals_for" not in text
    assert "def interpret_row" not in text


def test_loads_06_module_by_path():
    """数字开头脚本须按路径加载。"""
    text = (_ROOT / "code" / "06r_interpret_report.py").read_text(encoding="utf-8")
    assert "importlib" in text and "06_report.py" in text


def test_appendix_states_usage_boundary():
    """附录须写明使用边界。"""
    mod = _load_06r()
    lines = mod.build_appendix(None, {}, 22, 22, 15)
    txt = "\n".join(lines)
    assert "内部自用" in txt
    assert "数据快照" in txt, "应指引对外使用数据快照"
    # v0.2.0：附录须含证据强度总表，标注未验证
    assert "未验证" in txt, "附录须如实标注规则未验证状态"


def test_a_section_renders_per_target():
    """A区须逐标的独立小节，格式对齐日报（### 名称 (代码)）。"""
    import pandas as pd
    mod = _load_06r()
    today = pd.DataFrame([
        {"code": "510050", "name": "上证50ETF", "close": 2.96, "chg": 3.42,
         "ret5": 2.14, "ret20": 3.49, "direction_tag": "偏强", "near_gex": 1e10,
         "near_wall_state": "破CallWall", "near_call_wall": 2.9, "near_put_wall": 2.9,
         "share_chg_5d": 0.527, "cold_start": True},
        {"code": "510300", "name": "沪深300ETF", "close": 4.16, "chg": 5.13,
         "ret5": 3.58, "ret20": 2.38, "direction_tag": "偏强", "near_gex": 9e9,
         "near_wall_state": "破CallWall", "near_call_wall": 4.1, "near_put_wall": 3.9,
         "share_chg_5d": 0.089, "cold_start": True},
    ])
    txt = "\n".join(mod.build_a_section(today, {}))
    assert "### 上证50ETF (510050)" in txt
    assert "### 沪深300ETF (510300)" in txt
    # v0.4.0：结构改为「期权方向（主）→ 确定性 → 波动确认（辅）→ 现货层参考」
    assert "期权方向（主）" in txt, "须以期权方向为主信号"
    assert "确定性等级" in txt, "须给出确定性等级"
    assert "波动确认（辅助）" in txt, "GEX 须作为辅助确认"
    assert "现货层参考" in txt, "现货须降为参考"
    assert "证据强度" in txt, "每条判断须标注证据强度"


def test_verdict_break_callwall_positive_gex():
    """破CallWall+正GEX 须陈述事实，并明确标注该因果未被证实。

    v0.3.0：不再给"不宜追高"这类建立在未验证因果上的操作建议，
    改为陈述位置事实 + 明示驱动力未被证实。
    """
    import pandas as pd
    mod = _load_06r()
    r = pd.Series({"code": "510300", "dist_call_pct": -1.49, "near_gex": 9e9,
                   "near_wall_state": "破CallWall"})
    verdict, ev = mod._verdict_a(r, {}, ([], []))
    assert "CallWall上方" in verdict
    assert "尚未被证实" in verdict, "须明示因果未被证实"
    # 不得出现操作建议与断言性因果
    for bad in ("不宜追高", "压制涨势", "正反馈", "建议", "可考虑"):
        assert bad not in verdict, f"不得出现未验证因果或操作建议：{bad}"
    assert "未验证" in ev


def test_verdict_break_putwall():
    """破PutWall 须如实写出实测方向与教科书相反。"""
    import pandas as pd
    mod = _load_06r()
    r = pd.Series({"code": "510300", "near_gex": 1e9,
                   "near_wall_state": "破PutWall"})
    verdict, ev = mod._verdict_a(r, {}, ([], []))
    assert "跌破" in verdict or "PutWall下方" in verdict
    assert "方向相反" in verdict, "须如实披露实测方向与常识相反"
    # 不得给减仓/抄底等操作建议
    for bad in ("考虑减仓", "不建议抄底", "不宜建仓"):
        assert bad not in verdict, f"不得给操作建议：{bad}"


def test_evidence_layer_separates_a_and_b():
    """证据密度层须明确 A/B 区分层，且声明独立信息量。"""
    import pandas as pd
    mod = _load_06r()
    today = pd.DataFrame([
        {"code": "510050", "name": "上证50", "proxy_weights": None},
        {"code": "159611", "name": "电力",
         "proxy_weights": "510300x0.60[破CallWall] 510050x0.30[破CallWall]"},
        {"code": "518880", "name": "黄金", "proxy_weights": "商品类无权益代理"},
    ])
    txt = "\n".join(mod.build_evidence_layer(today, {}))
    assert "A区" in txt and "B区" in txt
    assert "独立" in txt or "不能当作多标的共识" in txt


def test_report_excludes_index_from_a_section():
    """指数基准 999xxx 不进 A区（无自身期权）。"""
    import pandas as pd
    mod = _load_06r()
    today = pd.DataFrame([{
        "code": "999999", "name": "上证指数", "close": 3606.0, "chg": 3.7,
        "ret5": 2.06, "ret20": 0.21, "direction_tag": "偏强",
        "cold_start": True}])
    txt = "\n".join(mod.build_a_section(today, {}))
    assert "999999" not in txt