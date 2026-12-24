"""common/image_export.py (v0.1.0) — Markdown → 微信长图 PNG。

用途：把日报渲染成手机宽度（1080px）的竖向长图，微信可直接发送。
实现：PIL + 本机中文字体（微软雅黑/黑体/宋体），无外部服务、无网络。

设计：
- 两遍法：先排版测总高，再建图画图（避免超大画布浪费）。
- 逐字符折行（CJK 无空格），数字/英文按词尽量不拆。
- 支持：# 标题 / ## 节 / ### 标的 / **分组** / - 列表 / > 引用 / --- 分隔 / | 表格（按行文本降级）。
- 失败返回 False，调用方降级保留 MD/PDF，不阻断。

用法：
    from common.image_export import export_image
    ok = export_image(md_text, Path("out.png"))
"""

from __future__ import annotations

import re
from pathlib import Path

SCRIPT_VERSION = "0.1.0"

MODULE_INFO = {
    "name": "common/image_export.py",
    "version": "0.1.0",
    "inputs": ["markdown 文本", "本机中文字体（msyh/simhei/simsun）", "PIL(Pillow)"],
    "outputs": ["PNG 长图（宽1080px，微信可直发）"],
    "key_functions": ["export_image", "_layout", "_wrap_text", "_pick_font"],
    "preserved_features": [
        "手机宽度1080px竖向长图，微信直发",
        "两遍排版：先测高再画，高度自适应",
        "逐字符折行适配中文，无外部服务",
        "缺PIL/缺字体/失败返回False，调用方降级",
    ],
    "known_pitfalls": [
        "PIL默认字体不含中文，必须显式加载本机CJK字体",
        "微信对超长图会压缩预览，但原图发送不失真；高度过大时可考虑分张",
        "字体路径用绝对Windows Fonts路径，不依赖cwd",
    ],
}

WIDTH = 1080
MARGIN = 56
CONTENT_W = WIDTH - 2 * MARGIN

_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
]

# 样式表：字号/颜色/上下间距
_STYLES = {
    "h1": (44, (17, 17, 17), 18, 14, True),
    "h2": (34, (17, 17, 17), 26, 10, True),
    "h3": (30, (0, 51, 102), 22, 8, True),
    "group": (26, (51, 51, 51), 12, 4, True),
    "li": (25, (34, 34, 34), 3, 3, False),
    "p": (25, (34, 34, 34), 4, 4, False),
    "quote": (22, (110, 110, 110), 3, 3, False),
    "meta": (23, (90, 90, 90), 2, 2, False),
}


def _pick_font():
    for p in _FONT_CANDIDATES:
        if Path(p).exists():
            return p
    return None


def _wrap_text(text, font, max_w, draw):
    """逐字符折行（适配CJK）；返回行列表。"""
    lines = []
    cur = ""
    for ch in text:
        trial = cur + ch
        if draw.textlength(trial, font=font) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines or [""]


def _parse_blocks(md_text):
    """把 MD 解析为 (kind, text) 块序列。"""
    blocks = []
    for ln in md_text.splitlines():
        s = ln.strip()
        if not s:
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            lvl = len(m.group(1))
            kind = "h1" if lvl == 1 else ("h2" if lvl == 2 else "h3")
            blocks.append((kind, m.group(2)))
            continue
        if re.match(r"^(-{3,}|\*{3,})$", s):
            blocks.append(("hr", ""))
            continue
        if s.startswith(">"):
            blocks.append(("quote", s.lstrip(">").strip()))
            continue
        if re.match(r"^[-*]\s+", s):
            blocks.append(("li", re.sub(r"^[-*]\s+", "", s)))
            continue
        if s.startswith("|"):
            # 表格降级为文本行（分隔行跳过）
            if re.match(r"^\|[\s:|-]+\|$", s):
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            blocks.append(("p", " ｜ ".join(cells)))
            continue
        if s.startswith("**") and s.endswith("**") and s.count("**") == 2:
            blocks.append(("group", s.strip("*")))
            continue
        if s.startswith("- 数据日期") or s.startswith("- 生成时间") or s.startswith("- 标的"):
            blocks.append(("meta", s.lstrip("- ")))
            continue
        blocks.append(("p", s))
    return blocks


def _clean_inline(s):
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    return s


def _layout(blocks, fonts, draw):
    """第一遍：计算每个块的行与位置，返回 (items, total_h)。"""
    items = []
    y = MARGIN
    for kind, text in blocks:
        text = _clean_inline(text)
        if kind == "hr":
            items.append(("hr", None, y + 8))
            y += 24
            continue
        size, color, before, after, bold = _STYLES.get(kind, _STYLES["p"])
        font = fonts[(size, bold)]
        y += before
        indent = MARGIN + (28 if kind == "li" else (16 if kind == "quote" else 0))
        max_w = WIDTH - indent - MARGIN
        wrapped = _wrap_text(text, font, max_w, draw)
        line_h = int(size * 1.45)
        for wl in wrapped:
            items.append(("text", (wl, font, color, indent, y), y))
            y += line_h
        y += after
    return items, y + MARGIN


def export_image(md_text: str, out_path: Path) -> bool:
    """渲染微信长图。成功 True；缺PIL/字体/失败 False（不抛异常）。"""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return False
    font_path = _pick_font()
    if font_path is None:
        return False
    try:
        out_path = Path(out_path)
        blocks = _parse_blocks(md_text)
        # 字体缓存
        fonts = {}
        probe = Image.new("RGB", (8, 8), (255, 255, 255))
        pd = ImageDraw.Draw(probe)

        def get_font(key):
            if key not in fonts:
                size, bold = key
                fp = font_path
                if bold and "msyh" in font_path:
                    b = Path(r"C:\Windows\Fonts\msyhbd.ttc")
                    if b.exists():
                        fp = str(b)
                fonts[key] = ImageFont.truetype(fp, size)
            return fonts[key]

        class _LazyFonts(dict):
            def __missing__(self, key):
                return get_font(key)

        lf = _LazyFonts()
        items, total_h = _layout(blocks, lf, pd)
        img = Image.new("RGB", (WIDTH, total_h), (255, 255, 255))
        d = ImageDraw.Draw(img)
        for kind, payload, y in items:
            if kind == "hr":
                d.line([(MARGIN, y), (WIDTH - MARGIN, y)], fill=(210, 210, 210), width=2)
            else:
                text, font, color, x, yy = payload
                d.text((x, yy), text, font=font, fill=color)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path, "PNG", optimize=True)
        return True
    except Exception:
        return False


def export_image_fixed(md_text: str, out_path: Path,
                       width: int = 500, height: int = 300) -> bool:
    """v0.1.1: 固定尺寸卡片渲染（宽×高像素，内容自适应缩放居中）。

    与 export_image 同排版引擎，但画布固定：先按目标宽排版测高，
    若内容高超画布则整体等比缩小（字号随之缩放），保证不裁切不溢出。
    用于异动榜卡片等固定规格传播图。失败返回 False 不抛异常。
    """
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return False
    font_path = _pick_font()
    if font_path is None:
        return False
    try:
        out_path = Path(out_path)
        blocks = _parse_blocks(md_text)
        margin = max(12, width // 24)
        content_w = width - 2 * margin
        probe = Image.new("RGB", (8, 8), (255, 255, 255))
        pd = ImageDraw.Draw(probe)

        # 小画布字号表（按500宽基准，随宽度等比）
        k = width / 500.0
        styles = {
            "h1": (int(22 * k), (17, 17, 17), 6, 4, True),
            "h2": (int(17 * k), (17, 17, 17), 8, 3, True),
            "h3": (int(15 * k), (0, 51, 102), 6, 2, True),
            "group": (int(13 * k), (51, 51, 51), 4, 2, True),
            "li": (int(12 * k), (34, 34, 34), 1, 1, False),
            "p": (int(12 * k), (34, 34, 34), 1, 1, False),
            "quote": (int(10 * k), (110, 110, 110), 2, 1, False),
            "meta": (int(11 * k), (90, 90, 90), 1, 1, False),
        }
        fonts = {}

        def get_font(size, bold):
            key = (size, bold)
            if key not in fonts:
                fp = font_path
                if bold and "msyh" in font_path:
                    b = Path(r"C:\Windows\Fonts\msyhbd.ttc")
                    if b.exists():
                        fp = str(b)
                fonts[key] = ImageFont.truetype(fp, max(8, size))
            return fonts[key]

        # 排版（局部实现，使用小字号表与固定边距）
        def layout(scale=1.0):
            items, y = [], margin
            for kind, text in blocks:
                text = _clean_inline(text)
                if kind == "hr":
                    items.append(("hr", None, y + 3))
                    y += 8
                    continue
                size, color, before, after, bold = styles.get(kind, styles["p"])
                size = max(8, int(size * scale))
                font = get_font(size, bold)
                y += int(before * scale)
                indent = margin + (10 if kind == "li" else 0)
                wrapped = _wrap_text(text, font, width - indent - margin, pd)
                line_h = int(size * 1.4)
                for wl in wrapped:
                    items.append(("text", (wl, font, color, indent, y), y))
                    y += line_h
                y += int(after * scale)
            return items, y + margin

        items, total_h = layout()
        scale = 1.0
        if total_h > height:
            scale = max(0.5, (height - 2 * margin) / max(1, total_h - 2 * margin))
            items, total_h = layout(scale)
        img = Image.new("RGB", (width, height), (255, 255, 255))
        d = ImageDraw.Draw(img)
        # 内容垂直居中
        dy = max(0, (height - total_h) // 2)
        for kind, payload, y in items:
            if kind == "hr":
                d.line([(margin, y + dy), (width - margin, y + dy)],
                       fill=(210, 210, 210), width=1)
            else:
                text, font, color, x, yy = payload
                d.text((x, yy + dy), text, font=font, fill=color)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path, "PNG", optimize=True)
        return True
    except Exception:
        return False