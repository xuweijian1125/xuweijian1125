"""test_card_status_ledger.py — 解读卡状态账本守护测试（批8-C 前置 · v0.1.2）

锁三件不可回退的事：

1. ★**链保护不可破**：run() 只允许 return 0。run_one_date 见非零退出即
   break，后果是整条日链断、主日报都出不来。任何后续改动想靠退出码传失败
   都会踩这颗雷，故用 AST 穷举 return 值集合锁死。
2. ★**build_groups 必须在 try 内**：v0.1.1 时这段组主摘要打印在所有 try
   之外，抛异常会穿透到 sys.exit 非零 → 断链。这是本批修掉的潜伏缺陷，
   锁死防复发。
3. ★**隔离模式不写账本**：--output-dir 验证跑若也写 data/card_status.json，
   生产状态会被验证态覆盖，体检读到假结果。

另锁体检脚本 verify_card_status.py 的报警路径：failed 必须 RC=1（这是整批
改造的唯一价值出口——账本写了没人读等于没写），skipped/缺账本必须 RC=0
（盘前、周末、fresh checkout 不得误报）。
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = "06c_betting_card.py"
VERIFY = "verify_card_status.py"

TESTS_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = TESTS_DIR.parent
CODE_DIR = SCRIPTS_DIR / "code"

LEDGER_FIELDS = (
    "status", "data_date", "stage", "reason", "exception_type",
    "targets", "bytes", "generated_at", "script_version",
)


# ------------------------------------------------------------------ fixtures

@pytest.fixture
def mod(script_loader):
    """加载 06c 为模块（直接调用其函数）。"""
    return script_loader(SCRIPT)


@pytest.fixture
def tree():
    return ast.parse((CODE_DIR / SCRIPT).read_text(encoding="utf-8"))


def _func_node(tree: ast.Module, name: str) -> ast.FunctionDef:
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"找不到顶层函数 `{name}`")


def _parent_map(tree: ast.AST) -> dict:
    pm: dict = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            pm[child] = parent
    return pm


def _fake_root(tmp_path: Path) -> Path:
    """造假树：只放 06c 源码（供体检脚本解析常量），根用 env 传。

    ★假树夹具铁律：exec_module / 子进程启动前必须 setenv 假树根，
    否则 OPTION_PROJECT_ROOT 泄漏会炸别的测试（136 号第二起教训）。
    """
    root = tmp_path / "fakeroot"
    (root / "code").mkdir(parents=True)
    shutil.copy2(CODE_DIR / SCRIPT, root / "code" / SCRIPT)
    shutil.copy2(TESTS_DIR / VERIFY, root / VERIFY)
    return root


def _write_ledger(root: Path, **over) -> Path:
    p = root / "data" / "card_status.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "status": "ok",
        "data_date": "",
        "stage": "done",
        "reason": "",
        "exception_type": "",
        "targets": [],
        "bytes": 0,
        "generated_at": "2026-12-25T00:00:00",
        "script_version": "0.1.2",
    }
    payload.update(over)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def _run_verify(root: Path) -> tuple[int, str]:
    env = os.environ.copy()
    env["OPTION_PROJECT_ROOT"] = str(root)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [sys.executable, str(root / VERIFY)],
        cwd=str(root), env=env,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


# ------------------------------------------------- 1. 链保护（AST，不可破）

def _walk_excluding_nested(node: ast.AST):
    """遍历 node 子树，但不进入嵌套函数体（嵌套函数的 return 不属于本函数）。

    ★2026-12-25 踩坑：直接用 ast.walk(run_node) 会抓到嵌套 _rec 里的裸 `return`
    （返回 None、无人使用、完全正确），把正确代码判成失败 —— 136 号教训
    「锁实现细节/抓错对象」重演。要守的不变量只是 run() 自身的返回码。
    """
    stack = list(ast.iter_child_nodes(node))
    while stack:
        cur = stack.pop()
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        yield cur
        stack.extend(ast.iter_child_nodes(cur))


def test_run_only_returns_zero(tree):
    """run() 的 return 值集合必须 ⊆ {0}。

    非零退出 → run_one_date break → 整条日链断、主日报都出不来。
    失败只能走状态账本，绝不能走退出码。
    """
    node = _func_node(tree, "run")
    vals = set()
    for r in _walk_excluding_nested(node):
        if isinstance(r, ast.Return):
            v = r.value
            assert isinstance(v, ast.Constant), (
                f"run() 出现非常量 return（无法静态确认是否为 0）: "
                f"{ast.unparse(r)}"
            )
            vals.add(v.value)
    assert vals <= {0}, (
        f"run() 出现非 0 返回 {sorted(vals)}：会让 run_one_date break、"
        f"整条日链断、主日报都出不来"
    )
    assert vals == {0}, "run() 竟无任何 return 0，链保护逻辑被改空了"


def test_build_groups_call_is_inside_try(tree):
    """run() 里对 build_groups 的调用必须在某个 try 块内。

    组主摘要只是日志装饰，绝不允许它有断链能力。v0.1.1 时它在所有 try
    之外，抛异常即穿透到 sys.exit 非零。
    """
    run_node = _func_node(tree, "run")
    pm = _parent_map(tree)

    calls = [
        n for n in ast.walk(run_node)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == "build_groups"
    ]
    assert calls, "run() 里找不到 build_groups 调用（组主摘要打印被删了？）"

    for c in calls:
        cur = c
        guarded = False
        while cur in pm:
            cur = pm[cur]
            if cur is run_node:
                break
            if isinstance(cur, ast.Try):
                guarded = True
                break
        assert guarded, (
            "build_groups 调用不在任何 try 内：异常会穿透 run() 导致非零退出、"
            "断整条日链（这正是 v0.1.2 修掉的潜伏缺陷，不得复发）"
        )


# ------------------------------------------- 2. 账本结构与容错（实调）

def test_ledger_constants_present(mod):
    """账本路径与非空下限必须是模块常量，且下限为正数。"""
    assert mod.CARD_STATUS_REL == ("data", "card_status.json")
    assert isinstance(mod.MIN_HTML_BYTES, int) and mod.MIN_HTML_BYTES > 0


@pytest.mark.parametrize("status,stage", [
    ("ok", "done"),
    ("skipped", "load"),
    ("failed", "render"),
])
def test_ledger_three_states_roundtrip(mod, tmp_path, status, stage):
    """三态各写一次：字段必须齐全、JSON 可解析、版本必须等于 SCRIPT_VERSION。"""
    fake = tmp_path / f"root_{status}"
    fake.mkdir()
    monkey_root = mod.PROJECT_ROOT
    try:
        mod.PROJECT_ROOT = fake
        p = mod._write_card_status(
            status, data_date="20261224", stage=stage,
            reason="r", exc_type="KeyError" if status == "failed" else "",
            targets=[fake / "x.html"], nbytes=1234,
        )
    finally:
        mod.PROJECT_ROOT = monkey_root

    assert p is not None and p.exists(), "账本没落盘"
    rec = json.loads(p.read_text(encoding="utf-8"))   # 防写坏
    for f in LEDGER_FIELDS:
        assert f in rec, f"账本缺字段 {f}"
    assert rec["status"] == status
    assert rec["stage"] == stage
    assert rec["script_version"] == mod.SCRIPT_VERSION, (
        "账本记的脚本版本与 SCRIPT_VERSION 不一致（体检会读到错版本）"
    )
    assert rec["bytes"] == 1234
    assert rec["targets"] == [str(fake / "x.html")]


def test_ledger_write_failure_never_raises(mod, tmp_path):
    """记账自身出错只 print 警告、返回 None，绝不抛。

    记账不该有能力弄坏产物：若它抛异常，会把一次成功的生成变成失败。
    """
    bad = tmp_path / "not_a_dir"
    bad.write_text("占位", encoding="utf-8")       # 文件冒充目录 → mkdir 必炸
    monkey_root = mod.PROJECT_ROOT
    try:
        mod.PROJECT_ROOT = bad
        out = mod._write_card_status("ok", data_date="20261224", stage="done")
    finally:
        mod.PROJECT_ROOT = monkey_root
    assert out is None, "记账失败时应返回 None 而非抛异常"


# ------------------------------------------- 3. run() 行为（隔离与空壳）

def _stub_sources(mod, monkeypatch, html: str):
    """把取数与渲染全部换成假实现，只考察 run() 自身的记账与落盘逻辑。"""
    monkeypatch.setattr(mod, "load_pair", lambda d=None: (
        object(), object(), "20261224", "20261223", 34))
    monkeypatch.setattr(mod, "load_overlap", lambda: {})
    monkeypatch.setattr(mod, "load_index_names", lambda: {})
    monkeypatch.setattr(mod, "render", lambda *a, **k: html)
    monkeypatch.setattr(mod, "build_groups", lambda *a, **k: [])


def test_isolated_run_does_not_write_ledger(mod, tmp_path, monkeypatch):
    """★--output-dir 验证跑不得写生产账本，且产物照常落盘、仍 return 0。"""
    prod_root = tmp_path / "prod_root"          # 假的生产根（若被写即污染）
    out_dir = tmp_path / "verify_out"
    out_dir.mkdir()
    big_html = "<html>" + "x" * (mod.MIN_HTML_BYTES + 100) + "</html>"
    _stub_sources(mod, monkeypatch, big_html)

    monkeypatch.setattr(mod, "PROJECT_ROOT", prod_root)
    rc = mod.run(output_dir=str(out_dir))

    assert rc == 0
    assert list(out_dir.glob("*.html")), "隔离模式下产物没落到指定目录"
    assert not (prod_root / "data" / "card_status.json").exists(), (
        "隔离模式写了生产账本：验证跑会把生产状态覆盖成验证态，体检读到假结果"
    )


def test_empty_product_records_failed(mod, tmp_path, monkeypatch):
    """产物是空壳（字节数不足）时必须记 failed/size_check，且仍 return 0。"""
    root = tmp_path / "empty_root"
    latest = root / "日报" / "最新"
    archive = root / "日报" / "归档"
    _stub_sources(mod, monkeypatch, "")        # 渲染出空串

    monkeypatch.setattr(mod, "PROJECT_ROOT", root)
    monkeypatch.setattr(mod, "get_latest_reports_dir", lambda r: latest)
    monkeypatch.setattr(mod, "get_reports_dir", lambda r: archive)

    rc = mod.run()
    assert rc == 0, "空壳产物也不得让日链断"

    led = root / "data" / "card_status.json"
    assert led.exists(), "空壳产物没被记账（静默失败又回来了）"
    rec = json.loads(led.read_text(encoding="utf-8"))
    assert rec["status"] == "failed", f"空壳产物应记 failed，实得 {rec['status']}"
    assert rec["stage"] == "size_check"
    assert rec["bytes"] == 0


def test_ok_run_records_ok_with_real_bytes(mod, tmp_path, monkeypatch):
    """正常路径：产物落两处、账本记 ok 且 bytes 与渲染内容一致。"""
    root = tmp_path / "ok_root"
    latest = root / "日报" / "最新"
    archive = root / "日报" / "归档"
    html = "<html>" + "y" * (mod.MIN_HTML_BYTES + 200) + "</html>"
    _stub_sources(mod, monkeypatch, html)

    monkeypatch.setattr(mod, "PROJECT_ROOT", root)
    monkeypatch.setattr(mod, "get_latest_reports_dir", lambda r: latest)
    monkeypatch.setattr(mod, "get_reports_dir", lambda r: archive)

    rc = mod.run()
    assert rc == 0

    rec = json.loads((root / "data" / "card_status.json").read_text(encoding="utf-8"))
    assert rec["status"] == "ok"
    assert rec["bytes"] == len(html.encode("utf-8"))
    assert len(rec["targets"]) == 2
    for t in rec["targets"]:
        assert Path(t).exists() and Path(t).stat().st_size == rec["bytes"]


def test_cardskip_records_skipped_not_failed(mod, tmp_path, monkeypatch):
    """设计内跳过（CardSkip）必须记 skipped，绝不能记成 failed 去报警。"""
    root = tmp_path / "skip_root"

    def _raise(_d=None):
        raise mod.CardSkip("历史不足 2 个交易日")

    monkeypatch.setattr(mod, "load_pair", _raise)
    monkeypatch.setattr(mod, "PROJECT_ROOT", root)

    rc = mod.run()
    assert rc == 0
    rec = json.loads((root / "data" / "card_status.json").read_text(encoding="utf-8"))
    assert rec["status"] == "skipped"
    assert "历史不足" in rec["reason"]


def test_render_exception_records_failed(mod, tmp_path, monkeypatch):
    """代码异常必须记 failed + exception_type，且措辞与 skipped 分开。"""
    root = tmp_path / "exc_root"

    def _boom(_d=None):
        raise KeyError("near_put_iv")

    monkeypatch.setattr(mod, "load_pair", _boom)
    monkeypatch.setattr(mod, "PROJECT_ROOT", root)

    rc = mod.run()
    assert rc == 0
    rec = json.loads((root / "data" / "card_status.json").read_text(encoding="utf-8"))
    assert rec["status"] == "failed"
    assert rec["exception_type"] == "KeyError"
    assert rec["stage"] == "render"


# ------------------------------------- 4. 体检脚本报警路径（价值出口）

def test_verify_fails_on_failed_ledger(tmp_path):
    """★核心：账本 status=failed 时体检必须 RC=1（否则整批改造白做）。"""
    root = _fake_root(tmp_path)
    _write_ledger(root, status="failed", stage="render",
                  exception_type="KeyError", reason="near_put_iv")
    rc, out = _run_verify(root)
    assert rc == 1, f"failed 账本没让体检报警：\n{out}"
    assert "总体:" in out and "失败" in out


def test_verify_passes_on_skipped_ledger(tmp_path):
    """设计内跳过不得报警（否则每月到期日、缺依赖时体检天天红）。"""
    root = _fake_root(tmp_path)
    _write_ledger(root, status="skipped", stage="load", reason="历史不足 2 个交易日")
    rc, out = _run_verify(root)
    assert rc == 0, f"skipped 被误判为失败：\n{out}"
    assert "总体:" in out


def test_verify_passes_when_ledger_absent(tmp_path):
    """账本不存在（fresh checkout / 早于 v0.1.2）必须降级通过，不得判死。"""
    root = _fake_root(tmp_path)
    rc, out = _run_verify(root)
    assert rc == 0, f"缺账本被判失败：\n{out}"
    assert "降级" in out


def test_verify_ok_ledger_checks_real_product(tmp_path):
    """ok 账本必须实核产物：盘上真有且非空才通过。"""
    root = _fake_root(tmp_path)
    html_dir = root / "日报" / "最新"
    html_dir.mkdir(parents=True)
    f = html_dir / "期权押注解读卡_20261224.html"
    f.write_text("<html>" + "z" * 2000 + "</html>", encoding="utf-8")
    _write_ledger(root, status="ok", stage="done", data_date="20261224",
                  bytes=f.stat().st_size, targets=[str(f)])
    rc, out = _run_verify(root)
    assert rc == 0, f"产物在场且非空却判失败：\n{out}"


def test_verify_rejects_hollow_ok_ledger(tmp_path):
    """账本自称 ok 但 bytes 低于下限 ⇒ 空壳产物，必须报警。"""
    root = _fake_root(tmp_path)
    _write_ledger(root, status="ok", stage="done", bytes=10, targets=[])
    rc, out = _run_verify(root)
    assert rc == 1, f"空壳产物被放行：\n{out}"


def test_verify_rejects_illegal_status(tmp_path):
    """status 取值非法（账本被写坏）必须报警，不能静默当成功。"""
    root = _fake_root(tmp_path)
    _write_ledger(root, status="maybe")
    rc, out = _run_verify(root)
    assert rc == 1, f"非法 status 被放行：\n{out}"


def test_verify_stale_ledger_only_hints(tmp_path):
    """账本日落后 features 最新日只提示、不判失败（盘前/周末跑体检不得炸）。

    ★136 号教训：两起体检失败均因断言写死历史事实。这里造假 features 表，
    日期口径全部动态。
    """
    root = _fake_root(tmp_path)
    fq = root / "data" / "features" / "features_history.parquet"
    fq.parent.mkdir(parents=True, exist_ok=True)
    pd = pytest.importorskip("pandas")
    pd.DataFrame({"date": ["20261223", "20261224"], "code": ["510050"] * 2}).to_parquet(fq)

    _write_ledger(root, status="ok", stage="done", data_date="20261201",
                  bytes=5000, targets=[])
    rc, out = _run_verify(root)
    assert rc == 0, f"账本日落后最新日被判失败（盘前跑体检会天天红）：\n{out}"
    assert "提示" in out


# ------------------------------------------------------- 5. MODULE_INFO 记录

def test_module_info_records_ledger(mod):
    """MODULE_INFO 必须把账本、非空下限、断链教训都记录在案。"""
    mi = mod.MODULE_INFO
    assert mi["version"] == mod.SCRIPT_VERSION       # 版本必须引用而非漂移
    assert "_write_card_status" in mi["key_functions"]
    outs = " ".join(mi["outputs"])
    assert "card_status.json" in outs
    feats = " ".join(mi["preserved_features"])
    assert "fail-soft" in feats and "card_status.json" in feats
    pits = " ".join(mi["known_pitfalls"])
    assert "v0.1.2" in pits
    assert "MIN_HTML_BYTES" in pits
    assert "_write_card_status" in pits
