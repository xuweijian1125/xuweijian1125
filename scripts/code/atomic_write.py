"""atomic_write.py — 原子写工具

所有需要"要么写成功、要么一个字节都不动"的写入，都走这里。
Windows 上 os.replace 是原子的（同分区）。

提供：
- safe_mkdir(path)
- atomic_write_text(path, content, encoding="utf-8")
- atomic_write_bytes(path, content)
- atomic_write_parquet(df, path, **kwargs)   # 主表/历史表必须走这个
- atomic_write_json(path, obj, **kwargs)     # manifest 等
- atomic_replace(src, dst)
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Union


def safe_mkdir(path: Union[str, Path]) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def _temp_in_same_dir(target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".atomic_", dir=str(target.parent))
    os.close(fd)
    return Path(tmp)


def atomic_write_text(path: Union[str, Path], content: str, encoding: str = "utf-8") -> Path:
    p = Path(path)
    tmp = _temp_in_same_dir(p)
    try:
        with open(tmp, "w", encoding=encoding, newline="\n") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
        return p
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except Exception:
                pass
        raise


def atomic_write_bytes(path: Union[str, Path], content: bytes) -> Path:
    p = Path(path)
    tmp = _temp_in_same_dir(p)
    try:
        with open(tmp, "wb") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
        return p
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except Exception:
                pass
        raise


def atomic_write_parquet(df, path: Union[str, Path], **kwargs) -> Path:
    """原子写 parquet：先写同目录临时文件，成功后 os.replace。

    为什么需要它：
    features_history.parquet 等主表是每日全量重写，且被 04/05/05b/06/07
    全部依赖。直接 df.to_parquet(target) 时若中途断电/异常，
    目标文件会留下半截内容，整条下游链路一起损坏。

    kwargs 透传给 DataFrame.to_parquet（如 index=False、engine=...）。
    """
    p = Path(path)
    tmp = _temp_in_same_dir(p)
    try:
        df.to_parquet(tmp, **kwargs)
        # 以读写模式打开才能 fsync（Windows 上只读句柄 fsync 报
        # OSError: [Errno 9] Bad file descriptor）。
        # to_parquet 已关闭文件，这里重新打开仅用于刷盘。
        with open(tmp, "r+b") as f:
            os.fsync(f.fileno())
        os.replace(tmp, p)
        return p
    except Exception:
        if tmp.exists():
            try:
                tmp.unlink()
            except Exception:
                pass
        raise


def atomic_write_json(path: Union[str, Path], obj, **kwargs) -> Path:
    """原子写 JSON（manifest 等）。默认 ensure_ascii=False, indent=2。"""
    import json
    kwargs.setdefault("ensure_ascii", False)
    kwargs.setdefault("indent", 2)
    kwargs.setdefault("default", str)
    return atomic_write_text(path, json.dumps(obj, **kwargs))


def atomic_replace(src: Union[str, Path], dst: Union[str, Path]) -> Path:
    """用 src 覆盖 dst，原子。要求同目录。"""
    src_p, dst_p = Path(src), Path(dst)
    if src_p.parent.resolve() != dst_p.parent.resolve():
        raise ValueError(f"atomic_replace 要求 src 和 dst 在同一目录: {src_p} vs {dst_p}")
    os.replace(src_p, dst_p)
    return dst_p


if __name__ == "__main__":
    test_path = Path(__file__).resolve().parent / "_atomic_test.txt"
    atomic_write_text(test_path, "hello\nworld\n")
    assert test_path.read_text(encoding="utf-8") == "hello\nworld\n"
    test_path.unlink()
    print("[OK] atomic_write 自检通过")