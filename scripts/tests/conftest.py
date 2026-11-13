"""pytest 共享 fixture。

此前本文件为 0 字节，导致 test_six_terms.py 的 script_loader fixture
无处定义，`python -m pytest` 必然 9 个 error。现补齐。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
CODE_DIR = SCRIPTS_DIR / "code"

# 让被测脚本能 import common.*（脚本与 common 同级）
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))


@pytest.fixture(scope="session")
def code_dir() -> Path:
    return CODE_DIR


@pytest.fixture
def script_loader():
    """按文件名加载 code/ 下的脚本为模块，供测试直接调用其函数。

    用法：mod = script_loader("06_report.py")

    刻意用 importlib 而非 exec：保留模块级常量与 __file__，
    使被测脚本内的 Path(__file__) 逻辑正常工作。
    同一文件在一次会话内缓存，避免重复执行顶层副作用。
    """
    cache: dict[str, object] = {}

    def _load(filename: str):
        if filename in cache:
            return cache[filename]
        path = CODE_DIR / filename
        if not path.exists():
            raise FileNotFoundError(f"被测脚本不存在: {path}")
        mod_name = f"_undertest_{path.stem}"
        spec = importlib.util.spec_from_file_location(mod_name, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"无法加载: {path}")
        mod = importlib.util.module_from_spec(spec)
        mod.__file__ = str(path)
        sys.modules[mod_name] = mod
        spec.loader.exec_module(mod)
        cache[filename] = mod
        return mod

    return _load


@pytest.fixture
def settings_file(tmp_path):
    """生成临时配置文件，返回写配置的函数（不触碰项目真实配置）。"""
    import json

    def _write(obj: dict) -> Path:
        p = tmp_path / "settings.json"
        p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        return p

    return _write
