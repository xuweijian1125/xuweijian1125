"""空占位模块守护测试（技术债 #3，2026-11-29）。

背景：common/ 下 8 个模块长期为空文件，读代码的人容易误判"这里有实现"。
用户决定**保留不删**（它们是未来拆分 06/05b 大文件的自然落点，
删除会带来不可知的重构风险），改为补 doc 说明状态。

本测试锁死：
1. 每个占位模块必须有 docstring，且明确写"空占位/尚未实现"；
2. 必须写清预期职责与启用条件（防止只写空话）；
3. 保持无功能代码——import 后除 docstring 外无任何定义，
   避免有人往占位文件里偷偷加实现而不迁移调用方。
"""
from __future__ import annotations

import importlib

import pytest

PLACEHOLDER_MODULES = [
    "common.buckets",
    "common.codes",
    # columns.py 已于 2026-11-29 升级为可用模块（列名防撞名校验），移出本清单
    "common.dates",
    # io_utils.py 已于 2026-11-30 升级为可用模块（通达信导出唯一解析入口，
    # 00_validate/raw_integrity 均已迁移调用），移出本清单（2026-12-01 同步）
    "common.iv",
    "common.locate",
    "common.logging_utils",
]


@pytest.mark.parametrize("name", PLACEHOLDER_MODULES)
def test_placeholder_has_docstring(name):
    mod = importlib.import_module(name)
    doc = (mod.__doc__ or "").strip()
    assert doc, f"{name} 缺少 docstring"
    assert "空占位" in doc, f"{name} doc 未声明空占位状态"
    assert "尚未实现" in doc, f"{name} doc 未声明尚未实现"


@pytest.mark.parametrize("name", PLACEHOLDER_MODULES)
def test_placeholder_documents_duty_and_trigger(name):
    mod = importlib.import_module(name)
    doc = mod.__doc__ or ""
    assert "预期职责" in doc, f"{name} 未写预期职责"
    assert "启用条件" in doc, f"{name} 未写启用条件"


@pytest.mark.parametrize("name", PLACEHOLDER_MODULES)
def test_placeholder_stays_empty(name):
    """占位模块不得含功能定义（import 不应得到任何可用符号）。"""
    mod = importlib.import_module(name)
    funcs = [k for k, v in vars(mod).items()
             if callable(v) and not k.startswith("__")]
    assert not funcs, f"{name} 出现了函数定义 {funcs}，请先迁移调用方或改名"


def test_init_is_intentionally_empty():
    mod = importlib.import_module("common")
    assert not (mod.__doc__ or "").strip() or "包" in (mod.__doc__ or ""), \
        "common/__init__.py 应保持包标记语义（空或仅包说明）"