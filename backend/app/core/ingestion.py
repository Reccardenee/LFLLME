"""Document ingestion and normalization for user-provided source files."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path


@dataclass
class ParsedSource:
    title: str
    format: str
    text: str
    metadata: dict


class _HTMLTextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.in_script = False
        self.in_style = False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.in_script = self.in_style = True
        elif tag in {"p", "div", "section", "article", "li", "h1", "h2", "h3", "br"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"}:
            self.in_script = self.in_style = False
        elif tag in {"p", "div", "section", "article", "li", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.in_script and not self.in_style and data.strip():
            self.parts.append(data)

    def text(self) -> str:
        text = "".join(self.parts)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


def _clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\u00a0", " ", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _docx_to_text(data: bytes) -> str:
    from docx import Document
    doc = Document(io.BytesIO(data))
    blocks: list[str] = []
    for p in doc.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        style = (p.style.name or "").lower() if p.style else ""
        if "heading 1" in style:
            blocks.append(f"# {t}")
        elif "heading 2" in style:
            blocks.append(f"## {t}")
        else:
            blocks.append(t)
    return _clean_text("\n\n".join(blocks))


def _pdf_to_text(data: bytes) -> tuple[str, dict]:
    import fitz
    doc = fitz.open(stream=data, filetype="pdf")
    pages: list[str] = []
    text_pages = 0
    ocr_pages = 0
    for idx, page in enumerate(doc):
        text = page.get_text("text").strip()
        if not text:
            try:
                import pytesseract
                from PIL import Image
                pix = page.get_pixmap(matrix=fitz.Matrix(1.8, 1.8), alpha=False)
                image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                text = pytesseract.image_to_string(image).strip()
                if text:
                    ocr_pages += 1
            except Exception:
                text = ""
        if text:
            text_pages += 1
            pages.append(text)
    meta = {"page_count": len(doc), "text_pages": text_pages, "ocr_pages": ocr_pages}
    return _clean_text("\n\n".join(pages)), meta


def _epub_to_text(data: bytes) -> tuple[str, dict]:
    # Dependency-free EPUB support: extract XHTML/HTML members from the ZIP.
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith((".xhtml", ".html", ".htm"))]
        try:
            import xml.etree.ElementTree as ET
            container = ET.fromstring(zf.read("META-INF/container.xml"))
            ns = {"c": "urn:oasis:names:tc:opendocument:xmlns:container"}
            rootfile = container.find(".//c:rootfile", ns)
            opf_path = rootfile.attrib.get("full-path") if rootfile is not None else None
            if opf_path and opf_path in zf.namelist():
                opf = ET.fromstring(zf.read(opf_path))
                base = str(Path(opf_path).parent).replace("\\", "/")
                item_map = {}
                for item in opf.findall(".//{*}item"):
                    href = item.attrib.get("href", "")
                    item_map[item.attrib.get("id", "")] = str(Path(base, href)).replace("\\", "/")
                spine_ids = [item.attrib.get("idref") for item in opf.findall(".//{*}spine/{*}itemref")]
                ordered = [item_map[i] for i in spine_ids if i in item_map and item_map[i] in zf.namelist()]
                if ordered:
                    names = ordered
        except Exception:
            names.sort()
        parts: list[str] = []
        for name in names:
            parser = _HTMLTextParser()
            try:
                parser.feed(zf.read(name).decode("utf-8", errors="replace"))
                txt = parser.text()
                if txt:
                    parts.append(txt)
            except Exception:
                continue
    return _clean_text("\n\n".join(parts)), {"html_members": len(names)}


def detect_format(filename: str, content_type: str | None = None) -> str:
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext in {"txt", "text"}:
        return "txt"
    if ext in {"md", "markdown"}:
        return "md"
    if ext in {"docx"}:
        return "docx"
    if ext in {"pdf"}:
        return "pdf"
    if ext in {"epub"}:
        return "epub"
    if ext in {"html", "htm"}:
        return "html"
    if ext == "csv":
        return "csv"
    ct = (content_type or "").lower()
    if "pdf" in ct:
        return "pdf"
    if "wordprocessingml" in ct:
        return "docx"
    if "epub" in ct:
        return "epub"
    if "html" in ct:
        return "html"
    if "csv" in ct:
        return "csv"
    if "markdown" in ct:
        return "md"
    return "txt"


def parse_source(filename: str, data: bytes, content_type: str | None = None) -> ParsedSource:
    fmt = detect_format(filename, content_type)
    title = Path(filename).stem or "Imported Book"
    metadata: dict = {"original_filename": filename, "format": fmt}
    if fmt in {"txt", "md"}:
        text = data.decode("utf-8", errors="replace")
    elif fmt == "docx":
        text = _docx_to_text(data)
    elif fmt == "pdf":
        text, extra = _pdf_to_text(data)
        metadata.update(extra)
        if not text.replace("\n", " ").strip():
            raise ValueError("PDF contains no extractable text; OCR is required for this file")
    elif fmt == "epub":
        text, extra = _epub_to_text(data)
        metadata.update(extra)
        if not text:
            raise ValueError("EPUB contains no readable HTML content")
    elif fmt == "html":
        parser = _HTMLTextParser()
        try:
            parser.feed(data.decode("utf-8-sig", errors="replace"))
            text = parser.text()
        except Exception as exc:
            raise ValueError(f"HTML could not be parsed: {exc}") from exc
        if not text:
            raise ValueError("HTML contains no readable text")
    elif fmt == "csv":
        decoded = data.decode("utf-8-sig", errors="replace")
        try:
            sample = decoded[:8192]
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            except csv.Error:
                dialect = csv.excel
            rows = list(csv.reader(io.StringIO(decoded, newline=""), dialect))
        except csv.Error as exc:
            raise ValueError(f"CSV could not be parsed: {exc}") from exc
        rows = [[cell.strip() for cell in row] for row in rows]
        rows = [row for row in rows if any(cell for cell in row)]
        if not rows:
            raise ValueError("CSV contains no readable rows")
        width = max(len(row) for row in rows)
        rows = [row + [""] * (width - len(row)) for row in rows]
        headers = rows[0]
        if len(rows) == 1:
            text = "Columns: " + " | ".join(cell or f"Column {i+1}" for i, cell in enumerate(headers))
            metadata.update({"row_count": 0, "column_count": width, "has_header": True})
        else:
            names = [cell or f"Column {i+1}" for i, cell in enumerate(headers)]
            records = []
            for row_number, row in enumerate(rows[1:], start=2):
                records.append("Row " + str(row_number) + ": " + "; ".join(
                    f"{name}: {value}" for name, value in zip(names, row) if value
                ))
            text = "Columns: " + " | ".join(names) + "\n\n" + "\n\n".join(records)
            metadata.update({"row_count": len(rows) - 1, "column_count": width, "has_header": True})
    else:
        text = data.decode("utf-8", errors="replace")
    return ParsedSource(title=title, format=fmt, text=_clean_text(text), metadata=metadata)


def normalize_heading_structure(text: str, fmt: str) -> str:
    """Convert common chapter/section headings to markdown headings for downstream parsing."""
    if fmt == "md":
        return text
    lines = text.splitlines()
    out: list[str] = []
    for line in lines:
        s = line.strip()
        if not s:
            out.append("")
            continue
        if re.match(r"^(chapter|capitolo|chap\.)\s+[A-Za-z0-9IVXLC.-]+\b.*$", s, re.I):
            out.append(f"## {s}")
        elif re.match(r"^(part|parte)\s+[A-Za-z0-9IVXLC.-]+\b.*$", s, re.I):
            out.append(f"# {s}")
        else:
            out.append(line)
    return "\n".join(out)
