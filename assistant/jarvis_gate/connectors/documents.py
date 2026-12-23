"""The words in a PDF, Word, Excel, PowerPoint or OpenDocument file."""

from __future__ import annotations

import re
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

LONGEST = 60_000  # characters; more than fits in the model's memory anyway
BIGGEST = 30_000_000  # bytes of one part, unpacked: a small zip can hold something enormous
DOCUMENTS = {".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"}


def words(path: str) -> str:
    """Everything it says, "" if there are no words in it."""
    kind = Path(path).suffix.casefold()
    try:
        if kind == ".pdf":
            return _pdf(path)
        with zipfile.ZipFile(path) as file:
            return {".docx": _word, ".xlsx": _sheets, ".pptx": _slides}.get(kind, _open_document)(file)[:LONGEST].strip()
    except ValueError:
        raise
    except Exception as err:  # a broken file can go wrong in any way
        raise ValueError(f"this {kind[1:].upper()} file can't be read ({type(err).__name__}); it may be damaged") from err


def scan(path: str):
    """The picture on the first page, for a PDF that is a scan. None if there isn't one."""
    from pypdf import PdfReader

    try:
        pictures = PdfReader(path).pages[0].images
        return max((p.image for p in pictures if p.image), key=lambda image: image.width * image.height, default=None)
    except Exception:
        return None


def _pdf(path: str) -> str:
    from pypdf import PdfReader

    file = PdfReader(path)
    if file.is_encrypted and not file.decrypt(""):
        raise ValueError("this PDF is locked with a password")
    pages, length = [], 0
    for number, page in enumerate(file.pages, 1):
        text = page.extract_text().strip()
        pages.append(f"[page {number} of {len(file.pages)}]\n{text}" if text else "")
        length += len(text)
        if length > LONGEST or number == 60:
            break
    return "\n\n".join(filter(None, pages))[:LONGEST]


def _part(file: zipfile.ZipFile, name: str) -> ElementTree.Element:
    if file.getinfo(name).file_size > BIGGEST:
        raise ValueError("this file is too big to read")
    return ElementTree.fromstring(file.read(name))


def _name(element: ElementTree.Element) -> str:
    return element.tag.rpartition("}")[2]


def _lines(root: ElementTree.Element, line: tuple[str, ...], text: str) -> str:
    """One line for each paragraph. text: the elements that hold the words, "" for all of them."""
    found = []
    for paragraph in (e for e in root.iter() if _name(e) in line):
        if text:
            found.append("".join(e.text or "" if _name(e) == text else "\t" if _name(e) in ("tab", "br") else "" for e in paragraph.iter()))
        else:
            found.append("".join(paragraph.itertext()))
    return "\n".join(filter(str.strip, found))


def _word(file: zipfile.ZipFile) -> str:
    return _lines(_part(file, "word/document.xml"), ("p",), "t")


def _slides(file: zipfile.ZipFile) -> str:
    names = sorted((n for n in file.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.search(r"\d+", n)[0]))
    return "\n\n".join(f"[slide {number}]\n{_lines(_part(file, name), ('p',), 't')}" for number, name in enumerate(names, 1))


def _open_document(file: zipfile.ZipFile) -> str:
    return _lines(_part(file, "content.xml"), ("p", "h"), "")


def _sheets(file: zipfile.ZipFile) -> str:
    there = set(file.namelist())
    shared = ["".join(e.text or "" for e in item.iter() if _name(e) == "t") for item in _part(file, "xl/sharedStrings.xml") if _name(item) == "si"] if "xl/sharedStrings.xml" in there else []
    dates = _date_styles(_part(file, "xl/styles.xml")) if "xl/styles.xml" in there else set()
    titles = [e.get("name", "") for e in _part(file, "xl/workbook.xml").iter() if _name(e) == "sheet"]
    names = sorted((n for n in there if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)), key=lambda n: int(re.search(r"\d+", n)[0]))
    out, length = [], 0
    for number, name in enumerate(names):
        out.append(f"[sheet {titles[number] if number < len(titles) else number + 1}]")
        for row in (e for e in _part(file, name).iter() if _name(e) == "row"):
            cells = [_cell(c, shared, dates) for c in row if _name(c) == "c"]
            if any(cells):
                out.append(" | ".join(cells))
                length += len(out[-1])
            if length > LONGEST:
                return "\n".join(out)
    return "\n".join(out)


def _cell(cell: ElementTree.Element, shared: list[str], dates: set[int]) -> str:
    value, kind = next((e.text or "" for e in cell if _name(e) == "v"), ""), cell.get("t", "")
    if kind == "inlineStr":
        return "".join(e.text or "" for e in cell.iter() if _name(e) == "t")
    if kind == "s":
        return shared[int(value)] if value.isdigit() and int(value) < len(shared) else ""
    if value and not kind and int(cell.get("s", 0)) in dates:
        try:
            return (datetime(1899, 12, 30) + timedelta(days=float(value))).strftime("%Y-%m-%d %H:%M").removesuffix(" 00:00")
        except (ValueError, OverflowError):
            pass
    return value


def _date_styles(styles: ElementTree.Element) -> set[int]:
    """The cell styles that show a number as a date."""
    own = {e.get("numFmtId"): re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", e.get("formatCode", "")).casefold() for e in styles.iter() if _name(e) == "numFmt"}
    used = next((list(e) for e in styles if _name(e) == "cellXfs"), [])
    return {n for n, style in enumerate(used) if 14 <= int(style.get("numFmtId", 0)) <= 22 or re.search(r"[yd]", own.get(style.get("numFmtId"), ""))}
