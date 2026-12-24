"""common/pdf_export.py (v0.1.0) — Markdown → PDF（经本机 Microsoft Word）。

设计要点（均为实测踩坑后的结论）：
1. Word COM 直接传中文会按 GBK 误处理（连路径都乱码）——因此：
   - 中文内容全部写入 UTF-8 HTML 文件，由 Word 按文件编码读取；
   - 中间文件放纯 ASCII 临时目录（%TEMP%\\qwb2b_pdf）；
   - PowerShell 脚本只含 ASCII，页眉经 UTF-8 header.txt 运行时读取。
2. Word 无头导出 PDF 用 SaveAs2(路径, 17)；路径必须 [string] 强转，
   否则 Join-Path 返回 psobject 导致 [ref] 转换异常且 Word 挂起。
3. 中文用宋体、代码数字用 Consolas；正文 10.5pt、1.3 倍行距，A4。
4. 无 Word / 导出失败时返回 False，调用方降级保留 MD，不阻断。

用法：
    from common.pdf_export import export_pdf
    ok = export_pdf(md_text, Path("out.pdf"), header="页眉文字")
"""

from __future__ import annotations

import html as _html
import os
import re
import subprocess
import tempfile
from pathlib import Path

SCRIPT_VERSION = "0.1.0"

MODULE_INFO = {
    "name": "common/pdf_export.py",
    "version": "0.1.0",
    "inputs": ["markdown 文本", "本机 Microsoft Word（COM）"],
    "outputs": ["PDF 文件"],
    "key_functions": ["export_pdf", "md_to_html", "word_available"],
    "preserved_features": [
        "中文内容走UTF-8文件，不经COM字符串传递（防GBK乱码）",
        "中间文件在纯ASCII临时目录，规避Word中文路径问题",
        "无Word或失败时返回False，调用方降级保留MD",
        "支持标题/列表/引用/表格/粗体/分隔线的轻量Markdown转换",
    ],
    "known_pitfalls": [
        "PowerShell脚本必须纯ASCII且带UTF-8 BOM才能被PS5.1正确解析",
        "SaveAs2路径参数必须[string]强转，Join-Path返回psobject会挂起",
        "Word进程异常退出可能残留，脚本内已用try/finally保证Quit",
        "临时目录用后即清，只删本次自产的中间文件",
    ],
}

_CSS = """
body { font-family: SimSun, serif; font-size: 10.5pt; line-height: 1.35; }
h1 { font-size: 16pt; font-family: SimHei, sans-serif; margin: 6pt 0; }
h2 { font-size: 13pt; font-family: SimHei, sans-serif; margin: 10pt 0 4pt 0;
     border-bottom: 0.5pt solid #bbb; padding-bottom: 2pt; }
h3 { font-size: 11.5pt; font-family: SimHei, sans-serif; margin: 8pt 0 3pt 0;
     page-break-after: avoid; }
p { margin: 2pt 0; }
p.quote { color: #555; margin: 2pt 0 2pt 10pt; font-size: 9.5pt; }
ul { margin: 2pt 0 4pt 16pt; }
li { margin: 1pt 0; }
table { border-collapse: collapse; margin: 4pt 0; }
th, td { border: 0.5pt solid #999; padding: 2pt 5pt; font-size: 9.5pt; }
th { background: #eee; }
hr { border: none; border-top: 0.5pt solid #ccc; margin: 6pt 0; }
b { font-family: SimHei, sans-serif; }
"""


def _inline(s: str) -> str:
    s = _html.escape(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return s


def md_to_html(md_text: str) -> str:
    """轻量 Markdown → HTML（标题/列表/引用/表格/粗体/分隔线）。"""
    out = []
    lines = md_text.splitlines()
    i, n = 0, len(lines)
    while i < n:
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            lvl = len(m.group(1))
            out.append(f"<h{lvl}>{_inline(m.group(2))}</h{lvl}>")
            i += 1
            continue
        if re.match(r"^(-{3,}|\*{3,})$", s):
            out.append("<hr/>")
            i += 1
            continue
        if s.startswith(">"):
            buf = []
            while i < n and lines[i].strip().startswith(">"):
                buf.append(_inline(lines[i].strip().lstrip(">").strip()))
                i += 1
            out.append('<p class="quote">' + "<br/>".join(buf) + "</p>")
            continue
        if s.startswith("|") and i + 1 < n and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            header = [c.strip() for c in s.strip("|").split("|")]
            i += 2
            t = ["<table><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in header) + "</tr>"]
            while i < n and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                t.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in cells) + "</tr>")
                i += 1
            t.append("</table>")
            out.append("".join(t))
            continue
        if re.match(r"^[-*]\s+", s):
            items = []
            while i < n and re.match(r"^[-*]\s+", lines[i].strip()):
                items.append("<li>" + _inline(re.sub(r"^[-*]\s+", "", lines[i].strip())) + "</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue
        out.append(f"<p>{_inline(s)}</p>")
        i += 1
    return (f'<html><head><meta charset="utf-8"><style>{_CSS}</style></head>'
            f"<body>{''.join(out)}</body></html>")


# 纯 ASCII 的 PowerShell 导出脚本：所有中文经文件传递
_PS_SCRIPT = r'''
$ErrorActionPreference = 'Stop'
$dir = $args[0]
$html = Join-Path $dir 'report.html'
[string]$out = Join-Path $dir 'report.pdf'
$headerText = (Get-Content (Join-Path $dir 'header.txt') -Raw -Encoding UTF8).Trim()
$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try {
    $doc = $word.Documents.Open($html, $false, $false)
    $ps = $doc.PageSetup
    $ps.PageWidth = $word.CentimetersToPoints(21.0)
    $ps.PageHeight = $word.CentimetersToPoints(29.7)
    $ps.TopMargin = $word.CentimetersToPoints(2.0)
    $ps.BottomMargin = $word.CentimetersToPoints(1.8)
    $ps.LeftMargin = $word.CentimetersToPoints(2.0)
    $ps.RightMargin = $word.CentimetersToPoints(2.0)
    $ps.HeaderDistance = $word.CentimetersToPoints(1.0)
    $hr = $doc.Sections.Item(1).Headers.Item(1).Range
    $hr.Text = $headerText
    $hr.Font.Name = 'SimSun'
    $hr.Font.Size = 9
    $hr.ParagraphFormat.TabStops.ClearAll()
    $rightPos = $ps.PageWidth - $ps.LeftMargin - $ps.RightMargin
    $hr.ParagraphFormat.TabStops.Add($rightPos, 2) | Out-Null
    $tail = $doc.Sections.Item(1).Headers.Item(1).Range
    $tail.Collapse(0)
    $doc.Fields.Add($tail, 33) | Out-Null
    $doc.Repaginate()
    $doc.SaveAs2($out, 17)
    $doc.Close(0)
    Write-Output 'PDF_OK'
} finally {
    $word.Quit()
}
'''


def word_available() -> bool:
    """探测本机是否装有 Microsoft Word（只查注册表/常见路径，不启动）。"""
    candidates = [
        r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
        r"C:\Program Files (x86)\Microsoft Office\root\Office16\WINWORD.EXE",
        r"C:\Program Files\Microsoft Office\Office16\WINWORD.EXE",
    ]
    return any(Path(p).exists() for p in candidates)


def export_pdf(md_text: str, out_path: Path, header: str = "", timeout: int = 240) -> bool:
    """把 Markdown 文本导出为 PDF。成功 True；无 Word/失败 False（不抛异常）。"""
    out_path = Path(out_path)
    if not word_available():
        return False
    tmp = Path(tempfile.gettempdir()) / "qwb2b_pdf"
    try:
        tmp.mkdir(parents=True, exist_ok=True)
        (tmp / "report.html").write_text(md_to_html(md_text), encoding="utf-8")
        (tmp / "header.txt").write_text(header or " ", encoding="utf-8")
        ps = tmp / "export.ps1"
        # PS5.1 需要 BOM 才按 UTF-8 解析；脚本本身纯 ASCII，BOM 无害
        ps.write_bytes(b"\xef\xbb\xbf" + _PS_SCRIPT.encode("ascii"))
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-File", str(ps), str(tmp)],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout,
        )
        produced = tmp / "report.pdf"
        if proc.returncode != 0 or not produced.exists():
            return False
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(produced.read_bytes())
        return True
    except Exception:
        return False
    finally:
        # 只清理本次自产的中间文件
        for name in ("report.html", "report.pdf", "header.txt", "export.ps1"):
            try:
                (tmp / name).unlink(missing_ok=True)
            except Exception:
                pass