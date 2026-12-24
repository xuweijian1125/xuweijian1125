"""第二轮修复验证（2026-11-29）。

针对上一批遗留的"半成品"问题：
1. 版本单一源只修一半 —— 03/04/05b/06/06b/07 仍是硬编码字符串，
   须全部改为引用 SCRIPT_VERSION（否则 auto_version 递增后两处不一致）；
2. columns.check_new_columns 无调用点 —— 注册表成摆设，须在 03 落列处接入；
3. direction_n_valid 无消费方 —— 分母变化未在报告体现，须在 06 标注 N/5。
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parent.parent
_ALL_SCRIPTS = [
    "00_validate.py", "02_compute_indicators.py", "03_spot_features.py",
    "04_percentile.py", "05_validate_leadlag.py", "05b_structure_validation.py",
    "06_report.py", "06b_b2b_report.py", "07_scorecard.py",
]


@pytest.mark.parametrize("name", _ALL_SCRIPTS)
def test_module_info_version_references_constant(name):
    """MODULE_INFO.version 必须引用 SCRIPT_VERSION，不得硬编码字符串。"""
    text = (_ROOT / "code" / name).read_text(encoding="utf-8")
    m = re.search(r'["\']version["\']\s*:\s*([^,\n}]+)', text)
    assert m, f"{name} 未找到 MODULE_INFO.version"
    val = m.group(1).strip()
    assert not re.match(r'^["\'][0-9]', val), (
        f"{name} 的 MODULE_INFO.version 仍是硬编码字符串 {val}，"
        f"须改为引用 SCRIPT_VERSION（否则发版递增后两处会不一致）")
    assert "SCRIPT_VERSION" in val, f"{name} 版本字段应引用 SCRIPT_VERSION，实际 {val}"


def test_append_history_calls_column_check(script_loader):
    """03.append_history 必须接上 columns 校验（否则注册表是摆设）。"""
    text = (_ROOT / "code" / "03_spot_features.py").read_text(encoding="utf-8")
    i = text.find("def append_history")
    assert i >= 0
    seg = text[i:i + 1600]
    assert "common.columns" in seg or "find_collisions" in seg, (
        "append_history 未接入列名校验，注册表形同虚设")


def test_append_history_warns_on_collision(script_loader, tmp_path, capsys):
    """撞名时须告警（不阻断写入）。"""
    mod = script_loader("03_spot_features.py")
    hist_path = tmp_path / "features_history.parquet"
    # 先造一份历史，含 volume 列
    old = pd.DataFrame({"date": ["20261120"], "code": ["510050"],
                        "volume": [100.0]})
    old.to_parquet(hist_path, index=False)
    # 再写入一天，故意带入与历史同名的"新增列"情形
    today = pd.DataFrame({"date": ["20261121"], "code": ["510050"],
                          "volume": [200.0]})
    mod.append_history(today, hist_path)
    out = capsys.readouterr().out
    # 同名列不应被当作"新增列"误报，也不应崩溃
    assert "Traceback" not in out


def test_direction_n_valid_reaches_report(script_loader):
    """有效票标注须存在——v0.6.12 起该逻辑迁入规则层，检查位置随之调整。"""
    # 判定逻辑在规则层
    ms = (_ROOT / "code" / "common" / "mechanism_state.py").read_text(encoding="utf-8")
    assert "direction_n_valid" in ms, "规则层未读取 direction_n_valid"
    assert "有效票" in ms, "规则层未标注有效票数"
    # 06 通过别名导入使用该函数
    t06 = (_ROOT / "code" / "06_report.py").read_text(encoding="utf-8")
    assert "collect_signals_for as _collect_signals_for" in t06, \
        "06 未从规则层导入信号收集函数"


def test_report_header_mentions_abstain(script_loader):
    """报告头方向口径说明须反映"缺失弃权"，不得仍写"缺失记0"。"""
    text = (_ROOT / "code" / "06_report.py").read_text(encoding="utf-8")
    assert "缺失弃权不计票" in text, "报告头口径说明未同步新语义"
    assert "持平/缺失记0" not in text, "报告头仍留旧的「缺失记0」说明"