"""Whatever the owner downloads last can be opened and read."""

import zipfile

import pytest
from PIL import Image

from fakes import pdf
from jarvis_gate.connectors.files import Files


def packed(path, **parts):
    with zipfile.ZipFile(path, "w") as file:
        for name, text in parts.items():
            file.writestr(name.replace("__", "/") + ".xml", text)


@pytest.fixture
def read(tmp_path):
    return lambda name: Files(None).read(str(tmp_path / name))


def test_a_pdf(tmp_path, read):
    (tmp_path / "invoice.PDF").write_bytes(pdf("Total 1,250 rupees"))
    assert "Total 1,250 rupees" in read("invoice.PDF") and "page 1 of 1" in read("invoice.PDF")


def test_a_scanned_pdf_is_shown(tmp_path, read):
    Image.new("RGB", (800, 600), "white").save(tmp_path / "scan.pdf")
    out = read("scan.pdf")
    assert out["image"] and "scan" in out["note"]


def test_word_powerpoint_and_opendocument(tmp_path, read):
    packed(tmp_path / "a.docx", word__document='<w:d xmlns:w="w"><w:p><w:r><w:t>Dear </w:t></w:r><w:r><w:t>Maya</w:t></w:r></w:p><w:p/><w:p><w:r><w:t>Bye</w:t></w:r></w:p></w:d>')
    assert read("a.docx") == "Dear Maya\nBye"
    packed(tmp_path / "a.pptx", ppt__slides__slide10='<a:s xmlns:a="a"><a:p><a:t>Last</a:t></a:p></a:s>', ppt__slides__slide2='<a:s xmlns:a="a"><a:p><a:t>First</a:t></a:p></a:s>')
    assert read("a.pptx") == "[slide 1]\nFirst\n\n[slide 2]\nLast"
    packed(tmp_path / "a.odt", content='<o xmlns:t="t"><t:h>Title</t:h><t:p>Some <t:b>bold</t:b> words</t:p></o>')
    assert read("a.odt") == "Title\nSome bold words"


def test_excel(tmp_path, read):
    packed(tmp_path / "a.xlsx", xl__workbook='<w><sheets><sheet name="Trades"/></sheets></w>', xl__sharedStrings="<s><si><t>Day</t></si><si><r><t>Pro</t></r><r><t>fit</t></r></si></s>",
           xl__styles='<s><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></s>',
           xl__worksheets__sheet1='<w><sheetData><row><c t="s"><v>0</v></c><c t="s"><v>1</v></c></row><row><c s="1"><v>46379</v></c><c><v>210.5</v></c></row><row/></sheetData></w>')
    assert read("a.xlsx") == "[sheet Trades]\nDay | Profit\n2026-12-23 | 210.5"


def test_text_pictures_and_zips(tmp_path, read):
    (tmp_path / "a.txt").write_bytes("नमस्ते".encode("utf-8-sig"))
    (tmp_path / "b.txt").write_bytes("héllo".encode("utf-16"))
    (tmp_path / "big.csv").write_text("1,2\n" * 200_000)
    Image.new("RGB", (3000, 900)).save(tmp_path / "chart.png")
    packed(tmp_path / "all.zip", photos__one="x")
    assert read("a.txt") == "नमस्ते" and read("b.txt") == "héllo" and read("big.csv").endswith("the rest is left out")
    assert read("chart.png")["image"] and "photos/one.xml" in read("all.zip")


@pytest.mark.parametrize("name,what,says", [
    ("setup.exe", b"MZ\0\0\0", "isn't text"), ("film.mp4", b"\0\0", "video_probe"), ("broken.pdf", b"%PDF-1.4 nothing", "can't be read"), ("broken.docx", b"PK", "can't be read"), ("broken.png", b"\x89PNG", "can't be read"),
])
def test_what_cant_be_read_says_why(tmp_path, read, name, what, says):
    (tmp_path / name).write_bytes(what)
    with pytest.raises(ValueError, match=says):
        read(name)


def test_a_small_file_that_unpacks_to_something_enormous(tmp_path, read):
    with zipfile.ZipFile(tmp_path / "bomb.docx", "w", zipfile.ZIP_DEFLATED) as file:
        file.writestr("word/document.xml", b"<a>" + b" " * 40_000_000 + b"</a>")
    with pytest.raises(ValueError, match="too big"):
        read("bomb.docx")
