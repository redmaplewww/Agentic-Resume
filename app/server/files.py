"""上传文件 → 纯文本。支持 Markdown / TXT / DOCX / PDF。"""

from __future__ import annotations

from pathlib import Path

MAX_UPLOAD_BYTES = 20 * 1024 * 1024


def extract_text(filename: str, data: bytes) -> str:
    ext = Path(filename or "").suffix.lower()
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("文件超过 20MB")
    if ext in (".md", ".markdown", ".txt"):
        for enc in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")
    if ext == ".docx":
        return _from_docx(data)
    if ext == ".pdf":
        return _from_pdf(data)
    raise ValueError("只支持 Markdown、TXT、DOCX、PDF 文件")


def _from_docx(data: bytes) -> str:
    import io

    from docx import Document

    doc = Document(io.BytesIO(data))
    lines = []
    for p in doc.paragraphs:
        text = p.text.strip()
        if not text:
            continue
        style = (p.style.name or "").lower()
        if style.startswith("heading") or style == "title":
            digits = "".join(ch for ch in style if ch.isdigit())
            level = min(int(digits or 1), 3)
            lines.append("#" * level + " " + text)
        else:
            lines.append(text)
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                lines.append("　".join(dict.fromkeys(cells)))
    return "\n".join(lines)


def _from_pdf(data: bytes) -> str:
    import fitz  # PyMuPDF

    text = []
    with fitz.open(stream=data, filetype="pdf") as pdf:
        for page in pdf:
            text.append(page.get_text("text"))
    out = "\n".join(text).strip()
    if len(out) < 20:
        raise ValueError("这份 PDF 读不出文字（可能是扫描件），请粘贴简历文字或改用 DOCX")
    return out
