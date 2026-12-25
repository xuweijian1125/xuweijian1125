"""多文件改动声明（批8-A）的守护测试。

背景：发布流的改动声明原为单文件 schema（顶层 target + operations），
跨文件的大型修改只能拆成 N 次发布、每次吃一个版本号。批8-A 把声明
升级为 files 数组，一次声明可跨多个文件、整批只吃一个版本号。

本文件锁住四条不变量：
1. 旧版单文件声明必须仍能消费（向后兼容是硬约束）
2. 新版多文件声明逐项独立应用，互不干扰
3. 新旧两版混用必须报错，不得静默取其一
4. 声明格式非法必须明确报错（返回 []），不得与「无改动」（None）混淆
   —— 否则写错声明会被当成「没改动」直接跳过，改动静默丢失
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest


# ---------- _normalize_changes：格式归一 ----------

def test_legacy_single_file_upgraded(script_loader):
    """旧版 {target, operations} 自动升级为单元素 files 列表。"""
    mod = script_loader("apply_staging.py")
    legacy = {
        "target": "06_report.py",
        "mode": "incremental",
        "operations": [{"op": "delete_function", "name": "foo"}],
    }
    files = mod._normalize_changes(legacy)
    assert files == [{
        "target": "06_report.py",
        "operations": [{"op": "delete_function", "name": "foo"}],
    }]


def test_legacy_only_target_still_upgraded(script_loader):
    """只写 target、operations 留空也算旧版格式，不报混用错。"""
    mod = script_loader("apply_staging.py")
    files = mod._normalize_changes({"target": "06_report.py", "operations": []})
    assert len(files) == 1
    assert files[0]["target"] == "06_report.py"


def test_new_multi_file_format_passthrough(script_loader):
    """新版 files 数组原样返回，保持条目顺序。"""
    mod = script_loader("apply_staging.py")
    data = {
        "mode": "incremental",
        "files": [
            {"target": "03_spot_features.py", "operations": [{"op": "delete_function", "name": "a"}]},
            {"target": "06c_betting_card.py", "operations": [{"op": "delete_function", "name": "b"}]},
        ],
    }
    files = mod._normalize_changes(data)
    assert [f["target"] for f in files] == ["03_spot_features.py", "06c_betting_card.py"]


def test_mixed_legacy_and_new_rejected(script_loader):
    """★核心：顶层 target 与 files 共存必须报错，不得静默取其一。"""
    mod = script_loader("apply_staging.py")
    bad = {
        "target": "06_report.py",
        "operations": [{"op": "delete_function", "name": "x"}],
        "files": [{"target": "03_spot_features.py", "operations": []}],
    }
    with pytest.raises(ValueError, match="不允许混用"):
        mod._normalize_changes(bad)


def test_files_not_list_rejected(script_loader):
    mod = script_loader("apply_staging.py")
    with pytest.raises(ValueError, match="数组"):
        mod._normalize_changes({"files": {"target": "06_report.py"}})


def test_top_level_not_dict_rejected(script_loader):
    mod = script_loader("apply_staging.py")
    with pytest.raises(ValueError, match="顶层应为对象"):
        mod._normalize_changes(["not", "a", "dict"])


def test_empty_declaration_returns_empty_list(script_loader):
    """空模板（无 target 无 files）归一为空列表，不抛异常。"""
    mod = script_loader("apply_staging.py")
    assert mod._normalize_changes({"mode": "incremental", "files": []}) == []
    assert mod._normalize_changes({}) == []


# ---------- _read_changes：文件读取的三态语义 ----------

def test_read_changes_missing_file_is_none(tmp_path, script_loader, monkeypatch):
    """声明文件不存在 → None（无改动）。"""
    mod = script_loader("apply_staging.py")
    monkeypatch.setattr(mod, "CHANGES_FILE", tmp_path / "不存在.json")
    assert mod._read_changes() is None


def test_read_changes_empty_template_is_none(tmp_path, script_loader, monkeypatch):
    """空模板 → None（无改动），不得被当成格式非法。"""
    mod = script_loader("apply_staging.py")
    p = tmp_path / "06_改动声明.json"
    p.write_text(json.dumps({"mode": "incremental", "files": []}), encoding="utf-8")
    monkeypatch.setattr(mod, "CHANGES_FILE", p)
    assert mod._read_changes() is None


def test_read_changes_no_operations_anywhere_is_none(tmp_path, script_loader, monkeypatch):
    """files 有目标但全都没写 operations → None（无实质改动）。"""
    mod = script_loader("apply_staging.py")
    p = tmp_path / "06_改动声明.json"
    p.write_text(json.dumps({
        "files": [{"target": "06_report.py", "operations": []}],
    }), encoding="utf-8")
    monkeypatch.setattr(mod, "CHANGES_FILE", p)
    assert mod._read_changes() is None


def test_read_changes_bad_json_is_none(tmp_path, script_loader, monkeypatch):
    """JSON 解析失败 → None（读不到改动），只警告不崩。"""
    mod = script_loader("apply_staging.py")
    p = tmp_path / "06_改动声明.json"
    p.write_text("{ 这不是合法 JSON", encoding="utf-8")
    monkeypatch.setattr(mod, "CHANGES_FILE", p)
    assert mod._read_changes() is None


def test_read_changes_illegal_schema_is_empty_list(tmp_path, script_loader, monkeypatch):
    """★核心：格式非法 → [] 而非 None，让主流程能区分「写错了」与「没改动」。"""
    mod = script_loader("apply_staging.py")
    p = tmp_path / "06_改动声明.json"
    p.write_text(json.dumps({
        "target": "06_report.py",
        "operations": [{"op": "delete_function", "name": "x"}],
        "files": [{"target": "03_spot_features.py", "operations": []}],
    }), encoding="utf-8")
    monkeypatch.setattr(mod, "CHANGES_FILE", p)
    assert mod._read_changes() == []


def test_read_changes_legacy_file_parsed(tmp_path, script_loader, monkeypatch):
    mod = script_loader("apply_staging.py")
    p = tmp_path / "06_改动声明.json"
    p.write_text(json.dumps({
        "target": "06_report.py",
        "operations": [{"op": "delete_function", "name": "x"}],
    }), encoding="utf-8")
    monkeypatch.setattr(mod, "CHANGES_FILE", p)
    assert mod._read_changes() == [{
        "target": "06_report.py",
        "operations": [{"op": "delete_function", "name": "x"}],
    }]


# ---------- _apply_incremental：多文件实际落地 ----------

def _mk_fake_release(root: Path, names: list[str]) -> Path:
    """造一个假的发布副本目录 root/code/<name>.py。"""
    code = root / "code"
    code.mkdir(parents=True, exist_ok=True)
    for n in names:
        p = code / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            f'SCRIPT_VERSION = "0.1.0"\n'
            f'# 目标函数\n'
            f'def target_func_{n.split("_")[0].replace(".", "")}():\n'
            f'    return "old"\n',
            encoding="utf-8",
        )
    return root


def test_multi_file_apply_both_files_patched(tmp_path, script_loader):
    """★核心：一次声明改两个文件，两个都必须被真实 patch。"""
    mod = script_loader("apply_staging.py")
    names = ["03_spot_features.py", "06_report.py"]
    new_dir = _mk_fake_release(tmp_path / "v0.9.9", names)

    mod._apply_incremental(None, new_dir, [
        {"target": "03_spot_features.py", "operations": [
            {"op": "update_constant", "name": "SCRIPT_VERSION",
             "expected_old": '"0.1.0"', "value": '"0.2.0"'},
        ]},
        {"target": "06_report.py", "operations": [
            {"op": "update_constant", "name": "SCRIPT_VERSION",
             "expected_old": '"0.1.0"', "value": '"0.3.0"'},
        ]},
    ])

    t3 = (new_dir / "code" / "03_spot_features.py").read_text(encoding="utf-8")
    t6 = (new_dir / "code" / "06_report.py").read_text(encoding="utf-8")
    assert 'SCRIPT_VERSION = "0.2.0"' in t3
    assert 'SCRIPT_VERSION = "0.3.0"' in t6
    # 互不串改
    assert 'SCRIPT_VERSION = "0.3.0"' not in t3
    assert 'SCRIPT_VERSION = "0.2.0"' not in t6


def test_subdir_target_in_multi_file(tmp_path, script_loader):
    """files 内也支持 common/xxx.py 子目录 target（沿用批前修正语义）。"""
    mod = script_loader("apply_staging.py")
    new_dir = tmp_path / "v0.9.9"
    code = new_dir / "code" / "common"
    code.mkdir(parents=True)
    (code / "config.py").write_text('SCRIPT_VERSION = "0.1.0"\n', encoding="utf-8")

    mod._apply_incremental(None, new_dir, [
        {"target": "common/config.py", "operations": [
            {"op": "update_constant", "name": "SCRIPT_VERSION",
             "expected_old": '"0.1.0"', "value": '"0.2.0"'},
        ]},
    ])
    assert 'SCRIPT_VERSION = "0.2.0"' in (code / "config.py").read_text(encoding="utf-8")


def test_entry_without_target_raises(tmp_path, script_loader):
    mod = script_loader("apply_staging.py")
    new_dir = _mk_fake_release(tmp_path / "v0.9.9", ["06_report.py"])
    with pytest.raises(ValueError, match="缺 target"):
        mod._apply_incremental(None, new_dir, [{"operations": [{"op": "delete_function", "name": "x"}]}])


def test_missing_target_file_raises(tmp_path, script_loader):
    """声明指向不存在的文件必须报错，不得静默跳过。"""
    mod = script_loader("apply_staging.py")
    new_dir = _mk_fake_release(tmp_path / "v0.9.9", ["06_report.py"])
    with pytest.raises(ValueError, match="目标文件不存在"):
        mod._apply_incremental(None, new_dir, [
            {"target": "99_不存在的脚本.py", "operations": [{"op": "delete_function", "name": "x"}]},
        ])


def test_entry_with_empty_operations_skipped(tmp_path, script_loader):
    """operations 为空的条目跳过，不影响同批其他文件。"""
    mod = script_loader("apply_staging.py")
    names = ["03_spot_features.py", "06_report.py"]
    new_dir = _mk_fake_release(tmp_path / "v0.9.9", names)

    mod._apply_incremental(None, new_dir, [
        {"target": "03_spot_features.py", "operations": []},
        {"target": "06_report.py", "operations": [
            {"op": "update_constant", "name": "SCRIPT_VERSION",
             "expected_old": '"0.1.0"', "value": '"0.3.0"'},
        ]},
    ])
    assert 'SCRIPT_VERSION = "0.1.0"' in (new_dir / "code" / "03_spot_features.py").read_text(encoding="utf-8")
    assert 'SCRIPT_VERSION = "0.3.0"' in (new_dir / "code" / "06_report.py").read_text(encoding="utf-8")


def test_non_dict_entry_raises(tmp_path, script_loader):
    mod = script_loader("apply_staging.py")
    new_dir = _mk_fake_release(tmp_path / "v0.9.9", ["06_report.py"])
    with pytest.raises(ValueError, match="每一项都应是对象"):
        mod._apply_incremental(None, new_dir, ["06_report.py"])


def test_no_temp_file_left_behind(tmp_path, script_loader):
    """逐文件写的临时声明必须在每次调用后清理，不得残留在发布副本里。"""
    mod = script_loader("apply_staging.py")
    names = ["03_spot_features.py", "06_report.py"]
    new_dir = _mk_fake_release(tmp_path / "v0.9.9", names)
    mod._apply_incremental(None, new_dir, [
        {"target": n, "operations": [
            {"op": "update_constant", "name": "SCRIPT_VERSION",
             "expected_old": '"0.1.0"', "value": '"0.2.0"'},
        ]} for n in names
    ])
    assert not (new_dir / ".changes_tmp.json").exists()


# ---------- 模板与生成方一致 ----------

def test_reset_template_writes_new_schema(tmp_path, script_loader, monkeypatch):
    """重置后的模板必须是新版 files 格式，且能被自己再次消费为「无改动」。"""
    mod = script_loader("apply_staging.py")
    p = tmp_path / "06_改动声明.json"
    monkeypatch.setattr(mod, "CHANGES_FILE", p)
    mod._reset_changes_template()

    data = json.loads(p.read_text(encoding="utf-8"))
    assert data == {"mode": "incremental", "files": []}
    assert "target" not in data, "重置模板不得再带旧版顶层 target"
    assert mod._read_changes() is None


def test_export_structure_template_matches_new_schema(script_loader):
    """★4_开始改动 导出的模板必须与 apply_staging 消费的新 schema 一致，
    否则每次导出都会把声明打回旧格式。"""
    mod = script_loader("export_structure.py")
    data = json.loads(mod._render_template())
    assert "files" in data and isinstance(data["files"], list)
    assert "target" not in data, "模板不得再带旧版顶层 target"
    assert data["files"][0]["target"]
    assert data["files"][0]["operations"]
