"""Conversión de documentos a markdown, sin LLM (costo cero de tokens).

Orden: `markitdown` si está instalado (mejor fidelidad en tablas), y si no,
lectores mínimos: texto/markdown directo, docx vía zip+XML de la stdlib y pdf
vía `pypdf`. Cualquier formato sin lector levanta un error claro.
"""

import html
import os
import re
import zipfile
from xml.etree import ElementTree as ET

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx(path):
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    out = []
    for p in root.iter(f"{_W}p"):
        text = "".join(t.text or "" for t in p.iter(f"{_W}t")).strip()
        if not text:
            continue
        style = p.find(f"{_W}pPr/{_W}pStyle")
        val = style.get(f"{_W}val", "") if style is not None else ""
        m = re.match(r"(?i)heading\s*(\d)", val)
        out.append(("#" * int(m.group(1)) + " " + text) if m else text)
    return "\n\n".join(out)


def _pdf(path):
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("Para leer PDF instalá `pypdf` (pip install pypdf)") from exc
    reader = PdfReader(path)
    return "\n\n".join((page.extract_text() or "").strip() for page in reader.pages)


def _html(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        raw = f.read()
    raw = re.sub(r"(?is)<(script|style).*?</\1>", "", raw)
    raw = re.sub(r"(?i)<h([1-6])[^>]*>", lambda m: "\n\n" + "#" * int(m.group(1)) + " ", raw)
    raw = re.sub(r"(?i)</(p|div|li|h[1-6]|tr)>|<br\s*/?>", "\n", raw)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(re.sub(r"<[^>]+>", "", raw))).strip()


SUPPORTED = (".md", ".markdown", ".txt", ".docx", ".pdf", ".html", ".htm")


def to_markdown(path):
    ext = os.path.splitext(path)[1].lower()
    if ext not in SUPPORTED:
        raise ValueError(f"Formato no soportado: {ext} ({path})")
    try:
        from markitdown import MarkItDown  # opcional

        return MarkItDown().convert(path).text_content
    except ImportError:
        pass
    if ext in (".md", ".markdown", ".txt"):
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    if ext == ".docx":
        return _docx(path)
    if ext == ".pdf":
        return _pdf(path)
    return _html(path)
