"""verify_b_proxy_pipeline.py — B区验证链路可运行性检查（体检项）

为什么需要这一项（2026-11-29 用户要求）：
    05_validate_leadlag.py 的 B区代理假设检验（H1-H4）与提前量扫描，
    原先只用合成数据的单元测试覆盖。若它在真实数据上崩溃
    （列缺失、类型异常、分组为空导致除零等），
    单元测试仍会全绿，体检也只会显示「测试通过」——
    而用户最关心的这条验证链路其实已经断了却无人知晓。

本检查做的事：
    用当天真实 features_history 跑一次 B区 H1-H4 + 提前量扫描，
    确认：
      1. run_b_proxy_tests 能返回 4 行结果（H1/H2/H3/H4）
      2. 每个假设都有合法 status 与 note（不是空字符串）
      3. strict_lag_verdict 能正常计算出判定表
      4. 不得抛异常

不做什么：
    - 不判断假设是否成立（那由 60 天样本后自动决定）
    - 不写任何文件（纯只读检查）
    - 样本不足属正常状态，不算失败；只有「跑不起来」才算失败

输出格式与其它 verify_*.py 一致：末行 `总体: ...`，退出码 0=通过。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT_VERSION = "0.1.0"

SCRIPT_DIR = Path(__file__).resolve().parent
# 本文件在 tests/ 下，业务脚本在 code/ 下，故 code 目录是 SCRIPT_DIR.parent/"code"
CODE_DIR = SCRIPT_DIR.parent / "code"
import os as _os
_ROOT_ENV = _os.environ.get("OPTION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = Path(_ROOT_ENV) if _ROOT_ENV else SCRIPT_DIR.parent
FEATURES = PROJECT_ROOT / "data" / "features" / "features_history.parquet"

VALID_STATUS = {
    "通过", "未通过", "样本不足", "不可检验", "待数据",
    "前置未通过", "待实现", "待验证（样本未达60日）",
}


def _load_05():
    p = CODE_DIR / "05_validate_leadlag.py"
    # 05 内部有 `from common...` 的导入，需把 code 目录加入 sys.path
    if str(CODE_DIR) not in sys.path:
        sys.path.insert(0, str(CODE_DIR))
    spec = importlib.util.spec_from_file_location("_v05", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_v05"] = mod
    spec.loader.exec_module(mod)
    return mod


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    fails = []

    if not FEATURES.exists():
        print(f"[失败] 找不到历史特征: {FEATURES}")
        print("总体: 失败（缺数据，无法验证链路）")
        return 1

    try:
        import pandas as pd
        df = pd.read_parquet(FEATURES)
    except Exception as e:
        print(f"[失败] 读取历史特征出错: {e}")
        print("总体: 失败")
        return 1

    if "date" in df.columns:
        df["date"] = df["date"].astype(str)

    try:
        m = _load_05()
    except Exception as e:
        print(f"[失败] 05 无法导入: {e}")
        print("总体: 失败")
        return 1

    # 关键：必须先 build_targets 造出 fwd_ret_5d / fwd_vol_5d。
    # features_history 本身不含这两列（它们是验证期临时算的未来量），
    # 05 的 run() 也是先 build_targets 再调 run_b_proxy_tests。
    # 漏这一步会让 H1-H4 全部误报「缺列」——实测踩过。
    try:
        df_built = m.build_targets(df.copy())
    except Exception as e:
        print(f"[失败] build_targets 出错: {e}")
        print("总体: 失败")
        return 1

    # ---- 1. B区 H1-H4 ----
    print("[1/3] B区代理假设 H1-H4 ...")
    b_res = None
    try:
        b_res = m.run_b_proxy_tests(df_built.copy())
    except Exception as e:
        fails.append(f"run_b_proxy_tests 抛异常: {type(e).__name__}: {e}")

    if b_res is not None:
        if b_res.empty:
            # B区标的缺失时为空是合理的，但要说明
            n_b = int((df.get("has_option") == 0).sum()) if "has_option" in df.columns else 0
            if n_b > 0:
                fails.append(f"存在 {n_b} 行 B区数据，但 H1-H4 结果为空")
            else:
                print("      [提示] 无 B区数据（has_option 全为1或缺失），跳过")
        else:
            got = set(b_res["hypothesis"].astype(str))
            want = {"H1", "H2", "H3", "H4"}
            if not want.issubset(got):
                fails.append(f"H1-H4 不全，实得 {sorted(got)}")
            for _, r in b_res.iterrows():
                h = str(r["hypothesis"])
                st = str(r.get("status", ""))
                note = str(r.get("note", ""))
                if not st:
                    fails.append(f"{h} status 为空")
                elif st not in VALID_STATUS:
                    fails.append(f"{h} status 非法值: {st}")
                if not note.strip():
                    fails.append(f"{h} note 为空（无法追溯原因）")
            print(f"      得到 {len(b_res)} 行: "
                  + ", ".join(f"{r['hypothesis']}={r['status']}"
                              for _, r in b_res.iterrows()))

    # ---- 2. 提前量扫描 ----
    print("[2/3] 提前量 lag scan ...")
    lag_detail = lag_verdict = None
    try:
        out = m.run_lag_scan(df.copy())
        if isinstance(out, tuple) and len(out) == 2:
            lag_detail, lag_verdict = out
        else:
            fails.append("run_lag_scan 返回格式异常（应为二元组）")
    except Exception as e:
        fails.append(f"run_lag_scan 抛异常: {type(e).__name__}: {e}")

    if lag_verdict is not None and not lag_verdict.empty:
        need = {"feature", "target", "peak_lag", "peak_rho", "status", "pass"}
        miss = need - set(lag_verdict.columns)
        if miss:
            fails.append(f"lag_verdict 缺列: {sorted(miss)}")
        else:
            print(f"      得到 {len(lag_verdict)} 个组合，"
                  f"通过 {int(lag_verdict['pass'].sum())} 个")
    elif lag_verdict is not None:
        # A区样本不足时可能为空，只要不抛异常即可
        n_a = int((df.get("has_option") == 1).sum()) if "has_option" in df.columns else 0
        print(f"      [提示] 无扫描结果（A区行数={n_a}，可能收益序列不足）")

    # ---- 3. 严格判据能独立工作 ----
    print("[3/3] 严格判据 strict_lag_verdict ...")
    try:
        import numpy as np
        import pandas as pd
        rows = []
        for code in ("A", "B", "C", "D", "E"):
            for lag in range(3):
                rows.append({"feature": "f", "target": "t", "lag": lag,
                             "code": code, "rho": 0.9 if lag == 1 else 0.05,
                             "p": 0.01, "n": 60})
        det = pd.DataFrame(rows)
        agg = det.groupby("lag").agg(
            n_codes=("rho", "count"), rho_median=("rho", "median"),
            rho_mean=("rho", "mean"), p_median=("p", "median"),
            pairs=("n", "sum")).reset_index()
        agg["feature"] = "f"
        agg["target"] = "t"
        v = m.strict_lag_verdict(agg, n_days=100, det_raw=det)
        if v.empty:
            fails.append("strict_lag_verdict 在构造样本上返回空")
        elif not bool(v.iloc[0]["pass"]):
            fails.append("strict_lag_verdict 未能识别出明显领先的构造样本")
        else:
            print(f"      构造样本判定: {v.iloc[0]['status']}（应通过）")
    except Exception as e:
        fails.append(f"strict_lag_verdict 异常: {type(e).__name__}: {e}")

    # ---- 结论 ----
    print()
    if fails:
        for f in fails:
            print(f"[失败] {f}")
        print(f"总体: 失败（{len(fails)} 项问题）")
        return 1
    print("总体: 通过（B区H1-H4、提前量扫描、严格判据均可正常运行）")
    return 0


if __name__ == "__main__":
    sys.exit(main())