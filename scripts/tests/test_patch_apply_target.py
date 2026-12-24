"""patch_apply 目标校验的回归测试（2026-12-01 用户批准的最小修正）。

背景：apply_staging._apply_incremental 明确声明支持 common/config.py
这类子目录 target，但 patch_apply.apply_changes_file 原校验用
`target != source_path.name` 全路径比对文件名，子目录模块永远被拦
（实测 common/option_direction.py 发布失败）。

修正后语义（安全校验不放松）：
1. 子目录前缀 + 同名文件 → 放行（common/x.py 对 x.py）
2. 反斜杠子目录前缀同样放行
3. 文件名不一致 → 仍必须报错（防声明与源文件张冠李戴）
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]


def _load():
    p = _ROOT / "code" / "patch_apply.py"
    spec = importlib.util.spec_from_file_location("_t_pa", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_t_pa"] = mod
    spec.loader.exec_module(mod)
    return mod


def _mk(tmp_path: Path, target: str):
    src = tmp_path / "option_direction.py"
    src.write_text('SCRIPT_VERSION = "0.1.0"\n', encoding="utf-8")
    chg = tmp_path / "changes.json"
    # 空 operations 会被合并器拒绝，须带一个真实操作（改版本号常量）
    chg.write_text(json.dumps(
        {"target": target, "mode": "incremental", "operations": [
            {"op": "update_constant", "name": "SCRIPT_VERSION",
             "expected_old": '"0.1.0"', "value": '"0.1.1"'},
        ]},
        ensure_ascii=False), encoding="utf-8")
    return src, chg


def test_subdir_target_accepted(tmp_path):
    """common/xxx.py 形式的 target 必须能发布（本次修正的核心）。"""
    m = _load()
    src, chg = _mk(tmp_path, "common/option_direction.py")
    out = m.apply_changes_file(src, chg)
    assert out == src


def test_backslash_subdir_target_accepted(tmp_path):
    m = _load()
    src, chg = _mk(tmp_path, "common\\option_direction.py")
    m.apply_changes_file(src, chg)


def test_plain_filename_target_still_accepted(tmp_path):
    """不带目录的老式声明不受影响。"""
    m = _load()
    src, chg = _mk(tmp_path, "option_direction.py")
    m.apply_changes_file(src, chg)


def test_mismatched_target_still_rejected(tmp_path):
    """安全校验不放松：文件名不同必须报错。"""
    m = _load()
    src, chg = _mk(tmp_path, "common/other_module.py")
    with pytest.raises(ValueError, match="不一致"):
        m.apply_changes_file(src, chg)


def test_mismatched_plain_target_still_rejected(tmp_path):
    m = _load()
    src, chg = _mk(tmp_path, "other_module.py")
    with pytest.raises(ValueError, match="不一致"):
        m.apply_changes_file(src, chg)
