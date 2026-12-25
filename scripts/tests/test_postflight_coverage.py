"""批次3（批8-C 主体）守护测试：验证扩围到全部报告脚本 ＋ 产物非空硬判。

锁五条不变量，不锁实现细节：

  A. **覆盖清单动态**：待验证脚本从基线挑（名字以 06 开头 ∧ 副本在场）。
     「校验/测试写死链集合」在本项目已踩坑 5 次；写死四个文件名，将来新增
     06d 就又是假绿灯。同理，基线里一个 06 都没有必须**报失败**，
     绝不能退化成「无脚本可验 ⇒ 通过」。
  B. **产物名单一真相源**：从各脚本 MODULE_INFO.outputs 抽取，校验器不复制
     文件名；抽不到恰好一种就抛错。返回空串会让产物路径退化成目录本身、
     exists() 恒真 —— 等于把「产物为空也判通过」重新合法化。
  C. **字节下限取自被验脚本自身**：06c 的 MIN_HTML_BYTES 从它源码 AST 读，
     不在此写死副本；且读取过程绝不执行目标模块（导入期副作用）。
  D. **三态判定不偏向通过**：skipped 是放行态，任何与 [失败] 的组合都必须
     判失败；产物已写盘但字节不足时必须报 failed 而非 empty（丢真因）。
     ★06c 的 run() 恒 return 0（非零会让 run_one_date break 整条日链），
     所以它的失败**根本无法靠返回码传递**，stdout 标记与账本 status 的
     对应关系就是唯一证据链 —— 必须用 AST 锁死，防文案漂移导致永久误判。
  E. **隔离三变量缺一不可**：06b/06r 即使给了 --output-dir 仍会写「最新XXX」
     （06b `_write_latest_with_guard`、06r `LATEST_FILE.write_text`），只靠
     env 兜住。漏设任何一个都会写穿真实日报目录，而验证失败时坏报告已经
     覆盖了好报告 —— 不可逆。变量名必须与 common.paths 实际读取的一致。
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
CODE_DIR = SCRIPTS_DIR / "code"

if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from common import paths as paths_mod  # noqa: E402

# 四个报告脚本（基线现收录的全部 06 前缀脚本）。★这份清单只用于「逐个核对
# 真实脚本的声明形状」，被测的覆盖清单本身由 _report_scripts 动态产生。
_REPORT_SCRIPTS = (
    "06_report.py",
    "06b_b2b_report.py",
    "06c_betting_card.py",
    "06r_interpret_report.py",
)

# 隔离三变量（与 common.paths 读取的名字一致，另有用例锁这层对应关系）
_ISOLATION_VARS = (
    "OPTION_PROJECT_ROOT",
    "OPTION_LATEST_REPORTS_DIR",
    "OPTION_REPORTS_DIR",
)


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _read_source(path: Path) -> str:
    """★必须 utf-8-sig：本仓库存在带 BOM 的 .py（capture_baseline.py、
    export_structure.py），用 utf-8 读会让 ast.parse 抛
    「invalid non-printable character U+FEFF」。
    """
    return path.read_text(encoding="utf-8-sig")


def _func(tree: ast.AST, name: str) -> ast.FunctionDef:
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"源码里没有顶层函数 {name}")


def _parent_map(tree: ast.AST) -> dict:
    pm: dict = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            pm[child] = node
    return pm


def _enclosing_body(pm: dict, node) -> tuple[list, int]:
    """node 所在的**最近**语句序列及其下标（用于取同级 window）。

    ★不能从祖先 body 直接 ast.walk 认领嵌套调用：那样 `_rec("failed")` 会被
    模块级 body（stmt=run 这个 FunctionDef）认领，window 取成模块级语句，
    断言就找错了对照 print。必须沿父指针上溯到最近的那层语句序列。
    """
    cur = node
    while cur in pm:
        parent = pm[cur]
        for attr in ("body", "orelse", "finalbody"):
            lst = getattr(parent, attr, None)
            if isinstance(lst, list) and cur in lst:
                return lst, lst.index(cur)
        for h in getattr(parent, "handlers", []) or []:
            if isinstance(h.body, list) and cur in h.body:
                return h.body, h.body.index(cur)
        cur = parent
    raise AssertionError("定位不到语句序列")


def _str_parts(node: ast.AST) -> str:
    """把一个语句里所有字符串字面量（含 f-string 片段）拼起来。"""
    return " ".join(
        n.value for n in ast.walk(node)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    )


def _is_print(stmt: ast.AST) -> bool:
    return (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Name)
            and stmt.value.func.id == "print")


def _bodies(tree: ast.AST):
    """所有语句序列：模块级 ＋ 函数／分支／异常处理器体内。"""
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.stmt):
            yield node, body
        for attr in ("orelse", "finalbody"):
            extra = getattr(node, attr, None)
            if isinstance(extra, list) and extra and isinstance(extra[0], ast.stmt):
                yield node, extra
        for h in getattr(node, "handlers", []) or []:
            if h.body:
                yield h, h.body


def _walk_stop_nested(node):
    """遍历后代，但**不进入**嵌套的函数／类定义。

    ★必须停边界：06c 的 `_rec` 是 run() 的嵌套函数，里面有个 bare `return`
    （isolated 时直接返回）。用 ast.walk 从 run 出发会抓到它，于是「run 恒
    return 0」被误判成「返回非零」——批次1-P0 踩过同一坑。
    """
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        yield child
        yield from _walk_stop_nested(child)


def _rec_status_in(stmts, status: str) -> bool:
    """语句片段里是否有 `_rec("<status>", ...)` 调用（不跨嵌套函数）。"""
    for s in stmts:
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue          # 由它自己那一层覆盖，跨层会取错 window
        for n in _walk_stop_nested(s):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                    and n.func.id == "_rec" and n.args
                    and isinstance(n.args[0], ast.Constant)
                    and n.args[0].value == status):
                return True
    return False


def _print_marks_in(stmts, mark: str) -> bool:
    for s in stmts:
        if _is_print(s) and mark in _str_parts(s.value):
            return True
    return False


def _mentions_output_dir(node: ast.AST) -> bool:
    return any(isinstance(n, ast.Name) and n.id == "output_dir" for n in ast.walk(node))


def _is_write_text(node: ast.AST, names: set[str]) -> bool:
    call = node.value if isinstance(node, ast.Expr) else node
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
        return False
    f = call.func
    return (f.attr == "write_text" and isinstance(f.value, ast.Name)
            and f.value.id in names)


def _is_call_to(node: ast.AST, names: set[str]) -> bool:
    call = node.value if isinstance(node, ast.Expr) else node
    if not isinstance(call, ast.Call):
        return False
    f = call.func
    return ((isinstance(f, ast.Name) and f.id in names)
            or (isinstance(f, ast.Attribute) and f.attr in names))


def _unguarded_hits(func_node: ast.FunctionDef, predicate) -> list[int]:
    """func_node 内命中 predicate 且**不被 `if output_dir` 保护**的行号。

    guarded 沿 AST 向下继承：一旦某个 If 的条件提到 output_dir，其后代全部
    视为受该参数控制（无论真分支还是 else 分支）。
    """
    hits: list[int] = []

    def scan(node, guarded: bool) -> None:
        for child in ast.iter_child_nodes(node):
            g = guarded or (isinstance(child, ast.If) and _mentions_output_dir(child.test))
            if not g and predicate(child):
                hits.append(getattr(child, "lineno", -1))
            scan(child, g)

    scan(func_node, False)
    return hits


@pytest.fixture
def pf(script_loader):
    """加载 code/postflight_check.py（顶层只算路径，无写盘副作用）。"""
    return script_loader("postflight_check.py")


def _mk(tmp_path: Path, name: str, nbytes: int) -> Path:
    p = tmp_path / name
    p.write_bytes(b"x" * nbytes)
    return p


# ---------------------------------------------------------------------------
# A 组：覆盖清单动态
# ---------------------------------------------------------------------------

def test_report_scripts_picks_up_new_script_automatically(pf, tmp_path):
    """★新增 06d 报告脚本必须自动纳入验证，无需改本校验器。"""
    (tmp_path / "06_report.py").write_text("X=1", encoding="utf-8")
    (tmp_path / "06d_新报告.py").write_text("X=1", encoding="utf-8")
    baseline = {"scripts": {"06_report.py": {}, "06d_新报告.py": {}, "02_x.py": {}}}
    assert pf._report_scripts(baseline, tmp_path) == ["06_report.py", "06d_新报告.py"]


def test_report_scripts_excludes_non_prefix_and_absent(pf, tmp_path):
    (tmp_path / "06_report.py").write_text("X=1", encoding="utf-8")
    baseline = {"scripts": {
        "06_report.py": {},          # 在场 ⇒ 纳入
        "06b_b2b_report.py": {},     # 基线收录但副本缺文件 ⇒ 排除（交给调用方判失败）
        "02_download.py": {},        # 非 06 前缀 ⇒ 排除
    }}
    assert pf._report_scripts(baseline, tmp_path) == ["06_report.py"]


def test_report_scripts_on_real_baseline_covers_all_four(pf):
    """真实基线：现收录的四个报告脚本必须全被挑出（少一个就是覆盖漏洞）。"""
    baseline = pf._load_baseline()
    assert baseline, "基线快照读不到，无法判定覆盖面"
    picked = pf._report_scripts(baseline, CODE_DIR)
    expected = sorted(n for n in baseline.get("scripts", {}) if n.startswith("06"))
    assert picked == expected, f"动态清单与基线 06 前缀脚本不一致：{picked} vs {expected}"
    assert set(_REPORT_SCRIPTS) <= set(picked), f"真实报告脚本未被全覆盖：{picked}"


def test_report_prefix_matches_every_real_report_script(pf):
    """判据前缀必须覆盖全部在役报告脚本（前缀写错＝整批脚本静默不验）。"""
    for name in _REPORT_SCRIPTS:
        assert name.startswith(pf._REPORT_PREFIX), f"{name} 不匹配前缀 {pf._REPORT_PREFIX}"


def test_main_fails_when_baseline_has_no_report_script(pf, tmp_path, monkeypatch, capsys):
    """★基线里一个 06 都没有 ⇒ 必须报失败，不得退化成「无脚本可验，通过」。"""
    code_dir = tmp_path / "releases" / "v9.0.1" / "code"
    code_dir.mkdir(parents=True)
    (code_dir / "02_download.py").write_text("X=1", encoding="utf-8")
    monkeypatch.setattr(pf, "RELEASES_DIR", tmp_path / "releases")
    monkeypatch.setattr(pf, "_load_baseline",
                        lambda: {"version": "v9.0.0", "report_anchors": [],
                                 "scripts": {"02_download.py": {}}})
    monkeypatch.setattr(pf, "_find_target_version", lambda: "v9.0.1")
    monkeypatch.setattr(pf, "_latest_data_date", lambda: "20261225")
    assert pf.main() == 2
    out = capsys.readouterr().out
    assert "[错误]" in out and "[通过]" not in out


def test_main_skips_with_nonzero_when_no_pending_release(pf, tmp_path, monkeypatch, capsys):
    """current 已是最高版 ⇒ 返回 2（「无需验证」不等于「验证通过」）。"""
    monkeypatch.setattr(pf, "_load_baseline",
                        lambda: {"version": "v9.0.0", "report_anchors": [],
                                 "scripts": {"06_report.py": {}}})
    monkeypatch.setattr(pf, "_find_target_version", lambda: "")
    monkeypatch.setattr(pf, "_read_current", lambda: "v9.0.0")
    assert pf.main() == 2
    out = capsys.readouterr().out
    assert "[跳过]" in out and "[通过]" not in out


def test_no_hardcoded_report_script_list(pf):
    """校验器源码不得写死报告脚本文件名清单（写死＝新增脚本永久不被验证）。"""
    src = _read_source(CODE_DIR / "postflight_check.py")
    code_part = src.split("# ------", 1)[0]      # 只看 docstring 与常量区
    for name in _REPORT_SCRIPTS:
        assert f'"{name}"' not in code_part and f"'{name}'" not in code_part, \
            f"{name} 被写死在校验器常量区，覆盖清单必须动态从基线挑"


# ---------------------------------------------------------------------------
# B 组：产物名单一真相源
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name,expected", [
    ("06_report.py", "daily_report_{date}.md"),
    ("06b_b2b_report.py", "b2b_report_{date}.md"),
    ("06c_betting_card.py", "期权押注解读卡_{date}.html"),
    ("06r_interpret_report.py", "interpret_{date}.md"),
])
def test_artifact_template_from_real_declarations(pf, name, expected):
    """四个在役脚本的归档产物名必须能从各自 MODULE_INFO.outputs 抽出来。

    这一条同时锁住「声明与实现一致」：产物名改了而声明没改，这里就会红。
    """
    from auto_version import load_module_info_static
    info, _keys = load_module_info_static(CODE_DIR / name)
    assert pf._artifact_template(info.get("outputs")) == expected


def test_artifact_template_strips_comments_and_dedups(pf):
    outs = [
        "日报/期权观测系统/最新/卡_{date}.html（阅读件，每次覆盖）",
        "日报/期权观测系统/归档/卡_{date}.html(按日留存)",
        "data/card_status.json（运行状态账本）",
    ]
    assert pf._artifact_template(outs) == "卡_{date}.html"


def test_artifact_template_raises_instead_of_returning_empty(pf):
    """★抽不到就抛错。返回空串会让产物路径退化成目录本身、exists() 恒真。"""
    for bad in ([], None, "不是列表", ["最新日报.md（无 date 占位）"],
                ["a_{date}.md", "b_{date}.md"]):
        with pytest.raises(ValueError):
            pf._artifact_template(bad)


def test_run_one_converges_missing_declaration_to_failure(pf, tmp_path):
    """声明缺失 ⇒ tri=missing ＋ error，不抛异常也**不真跑脚本**。"""
    (tmp_path / "06x.py").write_text("X = 1\n", encoding="utf-8")
    rec = pf._run_one("06x.py", tmp_path, "20261225", tmp_path, pf._isolated_env(tmp_path))
    assert rec["tri"] == "missing"
    assert rec["error"], "必须写清为什么无法确定产物名"
    assert rec["seconds"] == 0.0, "声明都取不到就不该试跑（试跑也无从判定）"


# ---------------------------------------------------------------------------
# C 组：字节下限取自被验脚本自身，且不执行目标模块
# ---------------------------------------------------------------------------

def test_source_min_bytes_reads_from_validated_script(pf):
    """06c 的下限必须等于它自己源码里的 MIN_HTML_BYTES（不在此写死副本）。"""
    src_tree = ast.parse(_read_source(CODE_DIR / "06c_betting_card.py"))
    declared = None
    for node in src_tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "MIN_HTML_BYTES":
                    declared = node.value.value
    assert isinstance(declared, int) and declared > 0, "06c 未声明 MIN_HTML_BYTES"
    assert pf._source_min_bytes(CODE_DIR / "06c_betting_card.py") == declared


def test_source_min_bytes_falls_back_for_md_scripts(pf):
    """md 类脚本源码无对应常量 ⇒ 回落 _MIN_MD_BYTES（写盘成功不等于有内容）。"""
    for name in ("06_report.py", "06b_b2b_report.py", "06r_interpret_report.py"):
        assert pf._source_min_bytes(CODE_DIR / name) == pf._MIN_MD_BYTES
    assert pf._MIN_MD_BYTES > 0, "下限为 0 等于取消非空校验"


def test_source_min_bytes_never_executes_target(pf, tmp_path):
    marker = tmp_path / "副作用标记.txt"
    probe = tmp_path / "06p.py"
    probe.write_text(
        f'from pathlib import Path\n'
        f'MIN_HTML_BYTES = 777\n'
        f'Path({str(marker)!r}).write_text("跑了", encoding="utf-8")\n',
        encoding="utf-8",
    )
    assert pf._source_min_bytes(probe) == 777
    assert not marker.exists(), "解析下限竟执行了目标模块的顶层代码"


def test_source_min_bytes_survives_bom_and_broken_source(pf, tmp_path):
    """带 BOM 或语法坏掉都不能抛（读不到就回落 md 下限）。"""
    bom = tmp_path / "06bom.py"
    bom.write_bytes(b"\xef\xbb\xbfMIN_HTML_BYTES = 555\n")
    assert pf._source_min_bytes(bom) == 555, "utf-8-sig 缺失会让 BOM 文件读不到常量"
    broken = tmp_path / "06bad.py"
    broken.write_text("def (:\n", encoding="utf-8")
    assert pf._source_min_bytes(broken) == pf._MIN_MD_BYTES


# ---------------------------------------------------------------------------
# D 组：三态判定
# ---------------------------------------------------------------------------

def test_classify_matrix(pf, tmp_path):
    """七态全覆盖 ＋ 两条顺序敏感用例。"""
    ok = _mk(tmp_path, "达标.md", 2048)
    thin = _mk(tmp_path, "空壳.md", 10)
    absent = tmp_path / "不在场.md"
    cases = [
        # (rc, timed_out, stdout, artifact, min_bytes, 期望 tri, 期望字节)
        (0, True, "", ok, 1024, "timeout", 0),
        (1, False, "", ok, 1024, "crash", 0),
        (0, False, "[OK] 产物 -> x", ok, 1024, "ok", 2048),
        (0, False, "[失败] 产物不完整", thin, 1024, "failed", 10),
        (0, False, "[失败] 生成失败", absent, 1024, "failed", 0),
        (0, False, "[跳过] 设计内未生成", absent, 1024, "skipped", 0),
        (0, False, "", absent, 1024, "missing", 0),
        (0, False, "", thin, 1024, "empty", 10),
    ]
    for rc, to, out, art, mb, want_tri, want_n in cases:
        tri, n = pf._classify(rc, to, out, art, mb)
        assert (tri, n) == (want_tri, want_n), f"{(rc, to, out, art.name, mb)} ⇒ {(tri, n)}"


def test_classify_failed_beats_skipped(pf, tmp_path):
    """★放行态不得吃掉失败：两个标记同时出现必须判 failed。

    skipped 是放行集合成员，若组合态判 skipped，等于把「脚本报了失败」洗成
    通过 —— 校验器的默认值不得偏向通过。
    """
    absent = tmp_path / "不在场.md"
    tri, _ = pf._classify(0, False, "[跳过] 无对照日\n[失败] 写盘失败", absent, 1024)
    assert tri == "failed"
    assert "skipped" in pf._TRI_PASS and "failed" not in pf._TRI_PASS


def test_classify_ok_beats_stdout_noise(pf, tmp_path):
    """产物已达标时 stdout 里的个别提示不算失败（否则天天假红灯）。"""
    ok = _mk(tmp_path, "达标.md", 4096)
    tri, n = pf._classify(0, False, "[跳过] 最新报告已是更新日期，不倒退写", ok, 1024)
    assert (tri, n) == ("ok", 4096)


def test_tri_pass_set_is_minimal(pf):
    """放行集合只能是 ok／skipped，六种失败态一个都不能漏进放行。"""
    assert pf._TRI_PASS == {"ok", "skipped"}
    assert set(pf._TRI_CN) == {"ok", "skipped", "failed", "empty", "missing",
                               "timeout", "crash"}
    assert set(pf._TRI_CN) - pf._TRI_PASS == {"failed", "empty", "missing",
                                              "timeout", "crash"}


def test_skip_and_fail_marks_match_card_script_words(pf):
    """★AST 锁：06c 打印的 [跳过]/[失败] 必须与账本 status 一一对应。

    06c 在隔离态刻意不写账本，验证期只能认 stdout；文案一旦漂移（例如把
    「失败」也打成 [跳过]），postflight 就会把真失败判成设计内跳过＝放行。
    """
    tree = ast.parse(_read_source(CODE_DIR / "06c_betting_card.py"))
    pm = _parent_map(tree)
    pairs = {"skipped": pf._SKIP_MARK, "failed": pf._FAIL_MARK}
    seen = {k: 0 for k in pairs}
    for stmt in ast.walk(tree):
        if not _is_print(stmt):
            continue
        text = _str_parts(stmt.value)
        for status, mark in pairs.items():
            if mark not in text:
                continue
            body, i = _enclosing_body(pm, stmt)
            assert _rec_status_in(body[i + 1:i + 4], status), (
                f"06c 第 {stmt.lineno} 行打印 {mark} 但邻近没有 "
                f'_rec("{status}")，stdout 与账本三态已脱钩'
            )
            seen[status] += 1
    assert seen["skipped"] >= 1 and seen["failed"] >= 1, \
        f"06c 的三态打印文案没找到，标记可能已改名：{seen}"


def test_card_ledger_status_always_announced_on_stdout(pf):
    """反向锁：06c 每次 _rec(status) 邻近都必须有对应文案的 print。

    否则该次运行在 stdout 上「无声」，postflight 只能看到产物缺失而报
    missing（把设计内跳过误判成真失败）。
    """
    tree = ast.parse(_read_source(CODE_DIR / "06c_betting_card.py"))
    pm = _parent_map(tree)
    pairs = {"skipped": pf._SKIP_MARK, "failed": pf._FAIL_MARK}
    seen = {k: 0 for k in pairs}
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "_rec" and n.args
                and isinstance(n.args[0], ast.Constant)):
            continue
        status = n.args[0].value
        if status not in pairs:
            continue            # "ok" 走 [OK] 文案，且产物在场即判 ok
        body, i = _enclosing_body(pm, n)
        assert _print_marks_in(body[max(0, i - 2):i + 1], pairs[status]), (
            f'06c 第 {n.lineno} 行 _rec("{status}") 邻近没有 '
            f"{pairs[status]} 打印，该次运行在 stdout 上无声"
        )
        seen[status] += 1
    assert seen["skipped"] >= 1 and seen["failed"] >= 1, f"未找到 _rec 调用：{seen}"


def test_card_run_always_returns_zero(pf):
    """★锁住「06c 的失败无法靠返回码传递」这一前提。

    它的 run() 恒 return 0 是**有意设计**（非零会让 run_one_date break 整条
    日链、主日报都出不来）。正因如此，postflight 才必须量产物与 stdout，
    不能只看退出码。将来若有人改成 return 1，本用例会提醒同步重估判定口径。
    """
    tree = ast.parse(_read_source(CODE_DIR / "06c_betting_card.py"))
    run = _func(tree, "run")
    # ★必须用 _walk_stop_nested：run() 内嵌套了 _rec()，它有一句 bare
    # `return`（isolated 时直接返回）。ast.walk 会抓到那句，把「run 恒 return 0」
    # 误判成「返回非零」。只看 run 自己这一层的 return。
    returns = [n for n in _walk_stop_nested(run) if isinstance(n, ast.Return)]
    assert returns, "06c.run() 没有 return"
    for r in returns:
        assert isinstance(r.value, ast.Constant) and r.value.value == 0, \
            f"06c.run() 第 {r.lineno} 行返回非零，会 break 整条日链"


# ---------------------------------------------------------------------------
# E 组：隔离
# ---------------------------------------------------------------------------

def test_isolated_env_sets_all_three_vars(pf, tmp_path, monkeypatch):
    monkeypatch.setattr(pf, "PROJECT_ROOT", tmp_path / "proj")
    env = pf._isolated_env(tmp_path / "vt")
    assert env["OPTION_PROJECT_ROOT"] == str(tmp_path / "proj")
    assert env["OPTION_LATEST_REPORTS_DIR"] == str(tmp_path / "vt" / "latest")
    assert env["OPTION_REPORTS_DIR"] == str(tmp_path / "vt")
    assert env.get("PYTHONIOENCODING") == "utf-8", "子进程输出编码不设会读不到中文标记"


def test_isolation_var_names_match_paths_module(pf):
    """★变量名必须与 common.paths 实际读取的一致（改名即隔离失效写穿）。"""
    names_read = set(re.findall(r'os\.environ\.get\(\s*"(OPTION_[A-Z_]+)"',
                                _read_source(CODE_DIR / "common" / "paths.py")))
    names_set = set(re.findall(r'env\[\s*"(OPTION_[A-Z_]+)"\s*\]\s*=',
                               _read_source(CODE_DIR / "postflight_check.py")))
    missing = set(_ISOLATION_VARS) - names_read
    assert not missing, f"common.paths 已不读这些变量，隔离前提失效：{missing}"
    missing2 = set(_ISOLATION_VARS) - names_set
    assert not missing2, f"postflight 未设置这些隔离变量：{missing2}"


def test_report_dirs_env_overrides_real_report_root(pf, tmp_path, monkeypatch):
    """★端到端：给了 env，即使项目根祖先里真有「日报」目录也不会写进去。"""
    fake_root = tmp_path / "proj"
    (fake_root / "code").mkdir(parents=True)
    (tmp_path / "日报" / "期权观测系统" / "最新").mkdir(parents=True)
    (tmp_path / "日报" / "期权观测系统" / "归档").mkdir(parents=True)
    monkeypatch.setenv("OPTION_LATEST_REPORTS_DIR", str(tmp_path / "vt" / "latest"))
    monkeypatch.setenv("OPTION_REPORTS_DIR", str(tmp_path / "vt"))
    assert paths_mod.get_latest_reports_dir(fake_root) == tmp_path / "vt" / "latest"
    assert paths_mod.get_reports_dir(fake_root) == tmp_path / "vt"
    real_latest = tmp_path / "日报" / "期权观测系统" / "最新"
    assert not list(real_latest.iterdir()), "env 隔离没兜住，写进了真实「最新」目录"


def test_without_env_report_root_would_be_written(pf, tmp_path, monkeypatch):
    """反向证：不设 env 就会落到「日报」目录 ⇒ env 是唯一防线，缺一不可。"""
    fake_root = tmp_path / "proj"
    (fake_root / "code").mkdir(parents=True)
    (tmp_path / "日报" / "期权观测系统" / "最新").mkdir(parents=True)
    monkeypatch.delenv("OPTION_LATEST_REPORTS_DIR", raising=False)
    got = paths_mod.get_latest_reports_dir(fake_root)
    assert got == tmp_path / "日报" / "期权观测系统" / "最新", \
        "探测口径变了：这会让「三变量缺一不可」的结论失效，须重估隔离方案"


@pytest.mark.parametrize("name,latest_names,helper_names", [
    # 06b：run() 无条件调 _write_latest_with_guard，后者写 LATEST_B2B_REPORT
    ("06b_b2b_report.py", {"LATEST_B2B_REPORT"}, {"_write_latest_with_guard"}),
    # 06r：run() 直接写 LATEST_FILE
    ("06r_interpret_report.py", {"LATEST_FILE"}, set()),
])
def test_latest_writes_are_not_guarded_by_output_dir(name, latest_names, helper_names):
    """★锁住实测事实：这两个脚本给了 --output-dir **仍会**写「最新XXX」。

    这是「隔离三变量缺一不可」的依据。若将来给它们加上 output_dir 保护，
    本用例会失败提醒 —— 那时才可以考虑放宽 env 隔离，而不是反过来。
    """
    tree = ast.parse(_read_source(CODE_DIR / name))
    run = _func(tree, "run")
    if helper_names:
        hits = _unguarded_hits(run, lambda n: _is_call_to(n, helper_names))
        assert hits, f"{name}: run() 里对 {sorted(helper_names)} 的调用已被 output_dir 保护"
        for helper in helper_names:
            inner = _func(tree, helper)
            assert _unguarded_hits(inner, lambda n: _is_write_text(n, latest_names)), \
                f"{name}.{helper} 不再写 {sorted(latest_names)}，实测结论已过期"
    else:
        hits = _unguarded_hits(run, lambda n: _is_write_text(n, latest_names))
        assert hits, f"{name}: run() 里对 {sorted(latest_names)} 的写入已被 output_dir 保护"


def test_verify_tmp_is_never_the_real_report_dir(pf):
    """隔离目录必须在项目内，绝不能等于真实日报目录。"""
    assert "verify_tmp" in pf.VERIFY_TMP.parts
    assert pf.REPORT_FILE.parent.name == "工作区"
    assert "日报" not in pf.VERIFY_TMP.parts


# ---------------------------------------------------------------------------
# F 组：项目根委托（批次3 顺带收口的同源缺陷）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", [
    "preflight_check.py", "capture_baseline.py", "run_checks.py", "postflight_check.py",
])
def test_evidence_scripts_delegate_project_root(script_loader, name):
    """★产出证据／基线／体检报告的脚本不得用 SCRIPT_DIR.parent 当项目根。

    从 releases/<版本>/code/ 运行会在版本副本里另写一份报告与基线 JSON，
    于是「预检拿副本基线比副本代码」自洽跑绿，而真实基线永不更新；
    分叉那份永远不会被体检发现（双目录一致性只比 .py，不比 .md/.json）。
    """
    src = _read_source(CODE_DIR / name)
    assert not re.search(r"^PROJECT_ROOT\s*=\s*SCRIPT_DIR\.parent\s*$", src, re.M), \
        f"{name} 又用 SCRIPT_DIR.parent 当项目根"
    assert "get_project_root" in src, f"{name} 未委托 common.paths.get_project_root"
    mod = script_loader(name)
    assert mod.PROJECT_ROOT == SCRIPTS_DIR, f"{name} 的项目根算错：{mod.PROJECT_ROOT}"
    assert "releases" not in mod.PROJECT_ROOT.parts


def test_postflight_reads_baseline_from_real_root(pf):
    """基线与验证报告的路径都必须锚在真实根，不锚在版本副本。"""
    assert pf.SNAPSHOTS_DIR == SCRIPTS_DIR / "snapshots"
    assert pf.REPORT_FILE == SCRIPTS_DIR / "工作区" / "08_验证报告.md"
    assert pf.RELEASES_DIR == SCRIPTS_DIR / "releases"
