"""The words in a PDF, Word, Excel, PowerPoint or OpenDocument file."""

from __future__ import annotations

import re
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

LONGEST = 60_000  # characters; more than fits in the model's memory anyway
BIGGEST = 30_000_000  # bytes of one part, unpacked: a small zip can hold something enormous
PATIENCE = 15  # seconds; then what was read so far has to do
DOCUMENTS = {".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"}


def words(path: str) -> str:
    """Everything it says, "" if there are no words in it."""
    kind = Path(path).suffix.casefold()
    try:
        with open(path, "rb") as file:
            if file.read(4) == b"\xd0\xcf\x11\xe0":  # that's how Office wraps a file with a password
                raise ValueError("this file is locked with a password")
        if kind == ".pdf":
            return _pdf(path).encode("utf-8", "replace").decode()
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
        for page in PdfReader(path).pages[:5]:  # the first one may be blank
            if found := [p.image for p in page.images if p.image]:
                return max(found, key=lambda image: image.width * image.height).rotate(-page.rotation, expand=True)
    except Exception:
        pass
    return None


def _pdf(path: str) -> str:
    from pypdf import PdfReader

    file = PdfReader(path)
    if file.is_encrypted and not file.decrypt(""):
        raise ValueError("this PDF is locked with a password")
    pages, length, began = [], 0, time.monotonic()
    if filled := {k: v for k, v in (file.get_form_text_fields() or {}).items() if v}:
        pages.append("[filled in]\n" + "\n".join(f"{k}: {v}" for k, v in filled.items()))
    for number, page in enumerate(file.pages, 1):
        try:
            text = page.extract_text().strip()
        except Exception:
            text = "(this page can't be read)"
        pages.append(f"[page {number} of {len(file.pages)}]\n{text}" if text else "")
        length += len(text)
        if length > LONGEST or number == 60 or time.monotonic() - began > PATIENCE:
            break
    return "\n\n".join(filter(None, pages))[:LONGEST]


def _part(file: zipfile.ZipFile, name: str) -> ElementTree.Element:
    if file.getinfo(name).file_size > BIGGEST:
        raise ValueError("this file is too big to read")
    return ElementTree.fromstring(file.read(name))


def _name(element: ElementTree.Element) -> str:
    return element.tag.rpartition("}")[2]


def _targets(file: zipfile.ZipFile, main: str, tag: str) -> list[tuple[str, str]]:
    """The sheets or slides in the order the owner sees them, with their names. The files are often numbered differently."""
    folder, _, name = main.rpartition("/")
    there, about = set(file.namelist()), f"{folder}/_rels/{name}.rels"
    if main not in there or about not in there:
        return []
    places, found = {e.get("Id"): e.get("Target", "") for e in _part(file, about)}, []
    for e in (e for e in _part(file, main).iter() if _name(e) == tag):
        to = next((places.get(value, "") for key, value in e.items() if key.endswith("}id")), "")
        to = to[1:] if to.startswith("/") else f"{folder}/{to}"
        if to in there and "chartsheets" not in to:
            found.append((e.get("name", ""), to))
    return found


def _numbered(file: zipfile.ZipFile, pattern: str) -> list[str]:
    return sorted((n for n in file.namelist() if re.fullmatch(pattern, n)), key=lambda n: int(re.search(r"\d+", n)[0]))


def _text(root: ElementTree.Element) -> str:
    """A line for each paragraph and each row of a table. Without recursion, because a file can be nested as deep as it likes."""
    stack, out = [(root, False)], []
    while stack:
        element, done = stack.pop()
        name = _name(element)
        if done:
            out.append({"p": "\n", "tr": "\n", "tc": " | "}.get(name, ""))
        elif name != "Fallback":  # the same text box once more, for old versions of Word
            out.append((element.text or "") if name == "t" else "\t" if name == "tab" else "\n" if name == "br" else "")
            stack.append((element, True))
            stack.extend((child, False) for child in reversed(element))
    text = re.sub(r" \| \n", "\n", re.sub(r"\n+ \| ", " | ", "".join(out)))
    return re.sub(r"\n{2,}", "\n", text).strip()


def _word(file: zipfile.ZipFile) -> str:
    return _text(_part(file, _numbered(file, r"word/document\d+\.xml")[0] if "word/document.xml" not in file.namelist() else "word/document.xml"))


def _slides(file: zipfile.ZipFile) -> str:
    out, began = [], time.monotonic()
    for number, name in enumerate([to for _, to in _targets(file, "ppt/presentation.xml", "sldId")] or _numbered(file, r"ppt/slides/slide\d+\.xml"), 1):
        out.append(f"[slide {number}]\n{_text(_part(file, name))}")
        if sum(map(len, out)) > LONGEST or time.monotonic() - began > PATIENCE:
            break
    return "\n\n".join(out)


def _open_document(file: zipfile.ZipFile) -> str:
    out, length = [], 0
    for paragraph in (e for e in _part(file, "content.xml").iter() if _name(e) in ("p", "h")):
        out.append("".join(paragraph.itertext()).strip())
        length += len(out[-1])
        if length > LONGEST:
            break
    return "\n".join(filter(None, out))


def _sheets(file: zipfile.ZipFile) -> str:
    there = set(file.namelist())
    shared = ["".join(e.text or "" for e in item.iter() if _name(e) == "t") for item in _part(file, "xl/sharedStrings.xml") if _name(item) == "si"] if "xl/sharedStrings.xml" in there else []
    dates = _date_styles(_part(file, "xl/styles.xml")) if "xl/styles.xml" in there else set()
    sheets = _targets(file, "xl/workbook.xml", "sheet") or [(str(n), name) for n, name in enumerate(_numbered(file, r"xl/worksheets/sheet\d+\.xml"), 1)]
    out, length = [], 0
    for title, name in sheets:
        out.append(f"[sheet {title}]")
        for row in (e for e in _part(file, name).iter() if _name(e) == "row"):
            cells = []
            for cell in (c for c in row if _name(c) == "c"):
                column = 0
                for letter in re.match(r"[A-Z]*", cell.get("r", ""))[0]:
                    column = column * 26 + ord(letter) - 64
                cells += [""] * min(column - 1 - len(cells), 200)  # empty cells aren't in the file, but the columns have to stay in line
                cells.append(_cell(cell, shared, dates))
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
    if kind == "b":
        return "TRUE" if value == "1" else "FALSE"
    if value and kind in ("", "n") and int(cell.get("s", 0)) in dates:
        try:
            when = datetime(1899, 12, 30) + timedelta(seconds=round(float(value) * 86400))  # half past nine is 0.395833333
            return when.strftime("%H:%M" if float(value) < 1 else "%Y-%m-%d %H:%M").removesuffix(" 00:00")
        except (ValueError, OverflowError):
            pass
    return value


def _date_styles(styles: ElementTree.Element) -> set[int]:
    """The cell styles that show a number as a date."""
    own = {e.get("numFmtId"): re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", e.get("formatCode", "")).casefold() for e in styles.iter() if _name(e) == "numFmt"}
    used = next((list(e) for e in styles if _name(e) == "cellXfs"), [])
    return {n for n, style in enumerate(used) if 14 <= int(style.get("numFmtId", 0)) <= 22 or re.search(r"[yd]", own.get(style.get("numFmtId"), ""))}
