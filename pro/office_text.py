from __future__ import annotations

import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree

OFFICE_SUFFIXES = {".docx", ".xlsx", ".pptx"}

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def is_office(path: Path | str) -> bool:
    return Path(path).suffix.lower() in OFFICE_SUFFIXES


def _docx_text(archive: zipfile.ZipFile) -> str:
    try:
        raw = archive.read("word/document.xml")
    except KeyError:
        return ""
    root = ElementTree.fromstring(raw)
    paragraphs = []
    for paragraph in root.iter(f"{_W}p"):
        pieces = [
            node.text or ""
            for node in paragraph.iter(f"{_W}t")
        ]
        text = "".join(pieces).strip()
        if text:
            paragraphs.append(text)
    return "\n".join(paragraphs)


def _xlsx_text(archive: zipfile.ZipFile) -> str:
    shared: list[str] = []
    try:
        root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
        for item in root.iter(f"{_S}si"):
            shared.append("".join(node.text or "" for node in item.iter(f"{_S}t")))
    except KeyError:
        pass

    sheets = sorted(
        name
        for name in archive.namelist()
        if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)
    )
    blocks = []
    for name in sheets:
        try:
            root = ElementTree.fromstring(archive.read(name))
        except (KeyError, ElementTree.ParseError):
            continue
        rows = []
        for row in root.iter(f"{_S}row"):
            cells = []
            for cell in row.iter(f"{_S}c"):
                kind = cell.get("t")
                value = ""
                if kind == "inlineStr":
                    value = "".join(node.text or "" for node in cell.iter(f"{_S}t"))
                else:
                    node = cell.find(f"{_S}v")
                    if node is not None and node.text is not None:
                        value = node.text
                        if kind == "s":
                            try:
                                value = shared[int(value)]
                            except (ValueError, IndexError):
                                pass
                if value:
                    cells.append(value)
            if cells:
                rows.append("\t".join(cells))
        if rows:
            blocks.append(f"[{Path(name).stem}]\n" + "\n".join(rows))
    return "\n\n".join(blocks)


def _pptx_text(archive: zipfile.ZipFile) -> str:
    slides = sorted(
        (
            name
            for name in archive.namelist()
            if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)
        ),
        key=lambda name: int(re.search(r"(\d+)", name).group(1)),
    )
    blocks = []
    for index, name in enumerate(slides, 1):
        try:
            root = ElementTree.fromstring(archive.read(name))
        except (KeyError, ElementTree.ParseError):
            continue
        lines = []
        for paragraph in root.iter(f"{_A}p"):
            text = "".join(node.text or "" for node in paragraph.iter(f"{_A}t")).strip()
            if text:
                lines.append(text)
        if lines:
            blocks.append(f"[第 {index} 页]\n" + "\n".join(lines))
    return "\n\n".join(blocks)


def extract_office_text(path: Path | str) -> str:
    file = Path(path)
    try:
        with zipfile.ZipFile(file) as archive:
            suffix = file.suffix.lower()
            if suffix == ".docx":
                return _docx_text(archive)
            if suffix == ".xlsx":
                return _xlsx_text(archive)
            if suffix == ".pptx":
                return _pptx_text(archive)
    except (OSError, zipfile.BadZipFile):
        return ""
    return ""
