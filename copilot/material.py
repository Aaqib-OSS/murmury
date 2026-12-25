"""The material the copilot answers from: the files chosen before the call, turned into text.

PDF pages keep their page number, so an answer can point to it. Spreadsheets keep their cached
values (the numbers Excel last computed), sheet by sheet; hidden sheets are skipped. Excel (.xlsx,
.xlsm), CSV and LibreOffice (.ods) sheets share one shape: `[sheet Name]`, one line per row, each
cell as `B4=1,200`. Word and OpenDocument text (.odt) blocks and PowerPoint slides retain their
document order, and presentation notes stay with their slide. Call transcripts (.vtt, .srt) keep
their timestamps and speakers. Saved web pages (.html, .htm) become plain text: the page title
first, then headings, paragraphs, list items and table rows on their own lines, without scripts,
styles, inline SVG or the site's navigation, header and footer.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import html
import posixpath
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from io import StringIO
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile


@dataclass(frozen=True)
class Source:
    name: str
    kind: str  # "pdf", "xlsx", "ods", "csv", "docx", "pptx", "odt", "rtf", "transcript", "html", "text"
    text: str
    warning: str | None = None


def _pdf(path: Path) -> tuple[str, str | None]:
    from pypdf import PdfReader

    reader = PdfReader(path)
    if reader.is_encrypted:
        try:
            if not reader.decrypt(""):
                return "", "password-protected PDF"
        except Exception:
            return "", "password-protected PDF"
    pages = []
    for number, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            pages.append(f"[page {number}]\n{text}")
    extracted = "\n\n".join(pages)
    if not extracted:
        return "", "no text found (scanned?)"
    return extracted, None


def _cell(value: object) -> str:
    if isinstance(value, float):
        return f"{value:,.4f}".rstrip("0").rstrip(".") if abs(value) < 10 else f"{value:,.0f}"
    return str(value)


def _xlsx(path: Path) -> str:
    from openpyxl import load_workbook

    book = load_workbook(path, data_only=True, read_only=False)
    sheets = []
    for sheet in book.worksheets:
        if sheet.sheet_state != "visible":
            continue
        rows = []
        for row in sheet.iter_rows():
            cells = [f"{c.coordinate}={_cell(c.value)}" for c in row if c.value not in (None, "")]
            if cells:
                rows.append(" | ".join(cells))
        if rows:
            sheets.append(f"[sheet {sheet.title}]\n" + "\n".join(rows))
    return "\n\n".join(sheets)


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_IGNORED_NOTE_PLACEHOLDERS = {"sldNum", "dt", "hdr", "ftr", "sldImg"}


def _paragraph_text(paragraph: ET.Element, *, word: bool = False) -> str:
    text_tag = _W + "t" if word else _A + "t"
    tab_tag = _W + "tab"
    break_tags = {_W + "br", _W + "cr"}
    parts = []
    for element in paragraph.iter():
        if element.tag == text_tag:
            parts.append(element.text or "")
        elif word and element.tag == tab_tag:
            parts.append("\t")
        elif word and element.tag in break_tags:
            parts.append("\n")
    return "".join(parts).strip()


_ODT_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
_ODT_TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
_ODT_OFFICE = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"


def _odt_inline(element: ET.Element) -> str:
    """The text of an ODF paragraph or heading, with compressed spaces, tabs and breaks expanded."""
    parts = [element.text or ""]
    for child in element:
        if child.tag == _ODT_TEXT + "s":
            parts.append(" " * int(child.get(_ODT_TEXT + "c", "1")))
        elif child.tag == _ODT_TEXT + "tab":
            parts.append("\t")
        elif child.tag == _ODT_TEXT + "line-break":
            parts.append("\n")
        elif child.tag in (_ODT_TEXT + "note", _ODT_OFFICE + "annotation"):
            pass  # footnotes and comments are not part of the sentence/text
        else:
            parts.append(_odt_inline(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _odt_list(element: ET.Element) -> list[str]:
    """One line per list item paragraph, nested lists in place."""
    lines = []
    for item in element:
        if item.tag not in (_ODT_TEXT + "list-item", _ODT_TEXT + "list-header"):
            continue
        for child in item:
            if child.tag in (_ODT_TEXT + "p", _ODT_TEXT + "h"):
                if text := _odt_inline(child).strip():
                    lines.append(text)
            elif child.tag == _ODT_TEXT + "list":
                lines.extend(_odt_list(child))
    return lines


def _odt_table(element: ET.Element) -> list[str]:
    rows = []
    for row in element.iter(_ODT_TABLE + "table-row"):
        cells = []
        for cell in row:
            if cell.tag != _ODT_TABLE + "table-cell":
                continue
            paragraphs = [
                text
                for paragraph in cell.iter()
                if paragraph.tag in (_ODT_TEXT + "p", _ODT_TEXT + "h")
                if (text := _odt_inline(paragraph).strip())
            ]
            cells.append(" ".join(paragraphs))
        if any(cells):
            rows.append(" | ".join(cells))
    return rows


def _odt_blocks(container: ET.Element) -> list[str]:
    blocks = []
    for block in container:
        if block.tag in (_ODT_TEXT + "p", _ODT_TEXT + "h"):
            if text := _odt_inline(block).strip():
                blocks.append(text)
        elif block.tag == _ODT_TEXT + "list":
            if lines := _odt_list(block):
                blocks.append("\n".join(lines))
        elif block.tag == _ODT_TABLE + "table":
            if rows := _odt_table(block):
                blocks.append("\n".join(rows))
        elif block.tag == _ODT_TEXT + "section":
            blocks.extend(_odt_blocks(block))
    return blocks


def _odt(path: Path) -> str:
    """OpenDocument text (LibreOffice .odt): a zip whose content.xml holds the body."""
    with ZipFile(path) as archive:
        root = ET.fromstring(archive.read("content.xml"))
    body = root.find(f"{_ODT_OFFICE}body/{_ODT_OFFICE}text")
    return "\n\n".join(_odt_blocks(body)) if body is not None else ""


_ODT_STYLE = "{urn:oasis:names:tc:opendocument:xmlns:style:1.0}"
# Calc fills a sheet to the end with one repeated empty cell or row. Expanding that as written
# would give a million cells or lines, so a repeat copies at most this many times.
_ODS_MAX_REPEAT = 1_000


def _ods_repeat(value: str | None) -> int:
    """A table:number-rows-repeated or table:number-columns-repeated count; 1 when absent or bad.

    The full count is kept so row/column coordinates stay right; callers cap only how many
    copies they materialize.
    """
    try:
        repeat = int(value or "1")
    except ValueError:
        return 1
    return repeat if repeat > 0 else 1


def _ods_cell_paragraphs(element: ET.Element):
    """Paragraphs of a cell, skipping office:annotation comment subtrees."""
    for child in element:
        if child.tag == _ODT_OFFICE + "annotation":
            continue
        if child.tag in (_ODT_TEXT + "p", _ODT_TEXT + "h"):
            yield child
        else:
            yield from _ods_cell_paragraphs(child)


def _ods_cell_text(cell: ET.Element) -> str:
    """The text of one spreadsheet cell: its paragraphs, joined on one line."""
    paragraphs = [
        text
        for paragraph in _ods_cell_paragraphs(cell)
        if (text := _odt_inline(paragraph).strip())
    ]
    return " ".join(paragraphs)


def _ods_hidden_styles(root: ET.Element) -> set[str]:
    """The style names whose table properties hide the sheet that uses them."""
    hidden = set()
    for style in root.iter(_ODT_STYLE + "style"):
        properties = style.find(_ODT_STYLE + "table-properties")
        if properties is not None and properties.get(_ODT_TABLE + "display") == "false":
            hidden.add(style.get(_ODT_STYLE + "name", ""))
    return hidden


def _ods_cells(row: ET.Element) -> list[tuple[int, str]]:
    """(column number, text) for the populated cells of one row, repeated cells counted."""
    cells = []
    column = 1
    for cell in row:
        if cell.tag not in (_ODT_TABLE + "table-cell", _ODT_TABLE + "covered-table-cell"):
            continue
        span = _ods_repeat(cell.get(_ODT_TABLE + "number-columns-repeated"))
        # A covered cell is hidden under a merged one: it holds no value of its own.
        value = _ods_cell_text(cell) if cell.tag == _ODT_TABLE + "table-cell" else ""
        if value:
            cells.extend((column + offset, value) for offset in range(min(span, _ODS_MAX_REPEAT)))
        column += span
    return cells


def _ods(path: Path) -> str:
    """OpenDocument spreadsheet (LibreOffice .ods), shaped like the Excel output."""
    with ZipFile(path) as archive:
        root = ET.fromstring(archive.read("content.xml"))
    spreadsheet = root.find(f"{_ODT_OFFICE}body/{_ODT_OFFICE}spreadsheet")
    if spreadsheet is None:
        return ""
    hidden_styles = _ods_hidden_styles(root)
    sheets = []
    for table in spreadsheet.iter(_ODT_TABLE + "table"):
        if table.get(_ODT_TABLE + "display") == "false":
            continue
        if table.get(_ODT_TABLE + "style-name", "") in hidden_styles:
            continue
        rows = []
        row_number = 0
        for row in table.iter(_ODT_TABLE + "table-row"):
            span = _ods_repeat(row.get(_ODT_TABLE + "number-rows-repeated"))
            cells = _ods_cells(row)
            # Empty repeated rows are how LibreOffice fills the sheet to the bottom:
            # advance the row number once instead of walking every one of them.
            if cells:
                for offset in range(min(span, _ODS_MAX_REPEAT)):
                    number = row_number + offset + 1
                    rows.append(" | ".join(f"{_column_letter(column)}{number}={value}" for column, value in cells))
            row_number += span
        if rows:
            sheets.append(f"[sheet {table.get(_ODT_TABLE + 'name', '')}]\n" + "\n".join(rows))
    return "\n\n".join(sheets)


def _rtf(path: Path) -> str:
    """Extract plain text from an RTF document, ignoring non-text destinations."""
    data = path.read_bytes()
    if not data:
        return ""

    destinations = {
        "colortbl",
        "fonttbl",
        "info",
        "pict",
        "stylesheet",
    }
    # Each entry holds skip, Unicode fallback count, code page, and group-start state.
    groups: list[tuple[bool, int, str, bool]] = [(False, 1, "cp1252", False)]
    output = []
    text_bytes = bytearray()

    def flush_text() -> None:
        if text_bytes:
            output.append(text_bytes.decode(groups[-1][2], errors="replace"))
            text_bytes.clear()

    def skip_fallback(index: int, count: int) -> int:
        while count and index < len(data):
            char = data[index]
            if char in (ord("{"), ord("}")):
                break
            if char != ord("\\"):
                index += 1
            elif index + 1 >= len(data):
                break
            elif data[index + 1] == ord("'"):
                if index + 3 >= len(data):
                    raise ValueError("incomplete RTF hex escape")
                try:
                    int(data[index + 2 : index + 4], 16)
                except ValueError as error:
                    raise ValueError("invalid RTF hex escape") from error
                index += 4
            elif (
                ord("A") <= data[index + 1] <= ord("Z")
                or ord("a") <= data[index + 1] <= ord("z")
            ):
                index += 2
                while index < len(data) and (
                    ord("A") <= data[index] <= ord("Z")
                    or ord("a") <= data[index] <= ord("z")
                ):
                    index += 1
                if index < len(data) and data[index] in (ord("-"), ord("+")):
                    index += 1
                while index < len(data) and ord("0") <= data[index] <= ord("9"):
                    index += 1
                if index < len(data) and data[index] == ord(" "):
                    index += 1
            else:
                index += 2
            count -= 1
        return index

    index = 0
    while index < len(data):
        char = data[index]
        skip, unicode_fallback, codepage, at_group_start = groups[-1]

        if char == ord("{"):
            flush_text()
            groups.append((skip, unicode_fallback, codepage, True))
            index += 1
            continue
        if char == ord("}"):
            flush_text()
            if len(groups) == 1:
                raise ValueError("unmatched RTF closing brace")
            groups.pop()
            index += 1
            continue
        if char in (ord("\r"), ord("\n"), ord("\t")):
            index += 1
            continue
        if char != ord("\\"):
            if at_group_start and char == ord(" "):
                index += 1
                continue
            if not skip:
                text_bytes.append(char)
            if at_group_start:
                groups[-1] = (skip, unicode_fallback, codepage, False)
            index += 1
            continue

        if index + 1 >= len(data):
            raise ValueError("incomplete RTF control")
        symbol = data[index + 1]
        if symbol == ord("'"):
            if index + 3 >= len(data):
                raise ValueError("incomplete RTF hex escape")
            try:
                value = int(data[index + 2 : index + 4], 16)
            except ValueError as error:
                raise ValueError("invalid RTF hex escape") from error
            if not skip:
                text_bytes.append(value)
            if at_group_start:
                groups[-1] = (skip, unicode_fallback, codepage, False)
            index += 4
            continue

        if ord("A") <= symbol <= ord("Z") or ord("a") <= symbol <= ord("z"):
            name_start = index + 1
            index = name_start
            while index < len(data) and (
                ord("A") <= data[index] <= ord("Z")
                or ord("a") <= data[index] <= ord("z")
            ):
                index += 1
            name = data[name_start:index].decode("ascii").lower()
            number_start = index
            if index < len(data) and data[index] in (ord("-"), ord("+")):
                index += 1
            while index < len(data) and ord("0") <= data[index] <= ord("9"):
                index += 1
            number = int(data[number_start:index]) if index > number_start else None
            if index < len(data) and data[index] == ord(" "):
                index += 1

            if at_group_start and name in destinations:
                skip = True
            elif at_group_start:
                at_group_start = False

            if name == "bin":
                if number is None or number < 0 or index + number > len(data):
                    raise ValueError("invalid RTF binary data length")
                if not skip:
                    flush_text()
                index += number
            elif not skip:
                if name in ("ansi", "mac", "pc", "pca"):
                    flush_text()
                    codepage = {
                        "ansi": "cp1252",
                        "mac": "mac_roman",
                        "pc": "cp437",
                        "pca": "cp850",
                    }[name]
                elif name == "ansicpg" and number is not None:
                    flush_text()
                    codepage = {10000: "mac_roman", 65001: "utf-8"}.get(
                        number, f"cp{number}"
                    )
                    try:
                        b"".decode(codepage)
                    except LookupError as error:
                        raise ValueError(f"unsupported RTF code page: {number}") from error
                elif name == "uc" and number is not None:
                    if number < 0:
                        raise ValueError("invalid RTF Unicode fallback count")
                    unicode_fallback = number
                elif name == "u":
                    if number is None:
                        raise ValueError("RTF Unicode escape has no value")
                    flush_text()
                    output.append(chr(number & 0xFFFF))
                    index = skip_fallback(index, unicode_fallback)
                elif name in ("par", "line"):
                    flush_text()
                    output.append("\n")
                elif name == "tab":
                    flush_text()
                    output.append("\t")

            groups[-1] = (skip, unicode_fallback, codepage, at_group_start)
            continue

        index += 2
        if symbol == ord("*"):
            if at_group_start:
                groups[-1] = (True, unicode_fallback, codepage, True)
        elif symbol in (ord("\\"), ord("{"), ord("}")):
            if not skip:
                text_bytes.append(symbol)
            if at_group_start:
                groups[-1] = (skip, unicode_fallback, codepage, False)
        elif symbol == ord("~") and not skip:
            flush_text()
            output.append("\u00a0")
        elif symbol == ord("_") and not skip:
            flush_text()
            output.append("\u2011")
        elif symbol == ord("-"):
            pass

    flush_text()
    if len(groups) != 1:
        raise ValueError("unclosed RTF group")
    return "".join(output).encode("utf-16-le", "surrogatepass").decode(
        "utf-16-le", "replace"
    )


def _docx(path: Path) -> str:
    with ZipFile(path) as archive:
        body = ET.fromstring(archive.read("word/document.xml")).find(_W + "body")
        if body is None:
            return ""

        blocks = []
        for block in body:
            if block.tag == _W + "p":
                text = _paragraph_text(block, word=True)
                if text:
                    blocks.append(text)
            elif block.tag == _W + "tbl":
                rows = []
                for row in block.findall(_W + "tr"):
                    cells = []
                    for cell in row.findall(_W + "tc"):
                        paragraphs = [
                            text
                            for paragraph in cell.findall(_W + "p")
                            if (text := _paragraph_text(paragraph, word=True))
                        ]
                        cells.append(" ".join(paragraphs))
                    if any(cells):
                        rows.append(" | ".join(cells))
                if rows:
                    blocks.append("\n".join(rows))
        return "\n\n".join(blocks)


def _relationship_targets(archive: ZipFile, relationships_path: str) -> dict[str, str]:
    try:
        root = ET.fromstring(archive.read(relationships_path))
    except KeyError:
        return {}
    return {
        relationship.attrib["Id"]: relationship.attrib["Target"]
        for relationship in root.findall(_REL + "Relationship")
    }


def _resolve_target(base: str, target: str) -> str:
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    return posixpath.normpath(posixpath.join(base, target))


def _presentation_notes(archive: ZipFile, slide_path: str) -> str:
    rels_path = posixpath.join(
        posixpath.dirname(slide_path),
        "_rels",
        posixpath.basename(slide_path) + ".rels",
    )
    try:
        relationships = ET.fromstring(archive.read(rels_path))
    except KeyError:
        return ""
    for relationship in relationships.findall(_REL + "Relationship"):
        if not relationship.attrib.get("Type", "").endswith("/notesSlide"):
            continue
        notes_path = _resolve_target(
            posixpath.dirname(slide_path), relationship.attrib["Target"]
        )
        notes = ET.fromstring(archive.read(notes_path))
        paragraphs = []
        for shape in notes.iter(_P + "sp"):
            placeholder = shape.find("./" + _P + "nvSpPr/" + _P + "nvPr/" + _P + "ph")
            if placeholder is not None and placeholder.attrib.get("type") in _IGNORED_NOTE_PLACEHOLDERS:
                continue
            text_body = shape.find(_P + "txBody")
            if text_body is None:
                continue
            paragraphs.extend(
                text
                for paragraph in text_body.findall(_A + "p")
                if (text := _paragraph_text(paragraph))
            )
        return "\n".join(paragraphs)
    return ""


def _pptx(path: Path) -> str:
    with ZipFile(path) as archive:
        presentation = ET.fromstring(archive.read("ppt/presentation.xml"))
        relationships = _relationship_targets(archive, "ppt/_rels/presentation.xml.rels")
        slides = presentation.findall("./" + _P + "sldIdLst/" + _P + "sldId")
        blocks = []
        for number, slide_id in enumerate(slides, start=1):
            target = relationships.get(slide_id.attrib.get(_R + "id", ""))
            if not target:
                continue
            slide_path = _resolve_target("ppt", target)
            slide = ET.fromstring(archive.read(slide_path))
            paragraphs = [
                text
                for paragraph in slide.iter(_A + "p")
                if (text := _paragraph_text(paragraph))
            ]
            block = f"[slide {number}]"
            if paragraphs:
                block += "\n" + "\n".join(paragraphs)
            notes = _presentation_notes(archive, slide_path)
            if notes:
                block += "\n[notes]\n" + notes
            blocks.append(block)
        return "\n\n".join(blocks)


def _text(path: Path) -> str:
    """UTF-8 first (a BOM is dropped), then cp1252 for older notes and exports, then latin-1, which
    maps every byte, so a stray file never stops the whole call."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="latin-1")


# Parts of a saved page that are not its content: code, styling, icons and the site's menus. Inline
# SVG is skipped whole, so an icon's <title> (its tooltip) never reaches the text or the page title.
_HTML_SKIPPED = {"script", "style", "noscript", "template", "svg", "nav"}
# The site's banner and footer. Inside an article, main or section they hold that part's own title
# or byline instead, so there they are read like any other block.
_HTML_CHROME = {"header", "footer"}
_HTML_SECTIONS = {"article", "main", "section"}
# Tags that start a new line: headings, paragraphs, list items, table rows and other blocks.
_HTML_BLOCKS = {
    "address", "article", "aside", "blockquote", "dd", "details", "div", "dl", "dt", "figcaption",
    "figure", "form", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li", "main", "ol", "p", "pre",
    "section", "summary", "table", "ul",
}
_HTML_CELLS = {"td", "th"}


class _HTMLText(HTMLParser):
    """Collects the readable text of a page, one line per block. Entities are decoded by the parser
    (convert_charrefs), and a broken page (unclosed or stray tags) still gives the text it has.

    Table cells are joined with " | ". `colspan` and `rowspan` are not handled: a spanning cell
    counts as one cell, so the cells after it sit one column to the left."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.lines: list[str] = []
        self._words: list[str] = []
        self._cells: list[str] | None = None  # the cells of the open table row
        self._in_cell = False  # inside a <td> or <th>: its blocks share one cell
        self._skipped: list[str] = []  # open tags whose text is dropped
        self._in_title = False
        self._title_done = False  # only the document's first <title> names the page
        self._in_head = False
        self._sections = 0  # open article, main and section elements
        self._pre = 0

    def _flush(self) -> None:
        text = "".join(self._words)
        self._words = []
        text = text.strip("\n") if self._pre else " ".join(text.split())
        if not text.strip():
            return
        if self._cells is not None:
            self._cells.append(text)
        else:
            self.lines.append(text)

    def _break(self) -> None:
        """End the line at a block edge. Inside a table cell, a block (a <p>, <div> or <br>) only
        adds a space, so a cell with two blocks stays one cell and the columns keep their place."""
        if self._in_cell and not self._pre:
            self._words.append(" ")
        else:
            self._flush()

    def _end_cell(self) -> None:
        """Close the open <td> or <th>. An empty cell still takes its place in the row, so the
        cells after it stay under their own headers."""
        if not self._in_cell:
            self._flush()
            return
        self._in_cell = False
        count = len(self._cells) if self._cells is not None else 0
        self._flush()
        if self._cells is not None and len(self._cells) == count:
            self._cells.append("")

    def _end_row(self) -> None:
        self._end_cell()
        cells, self._cells = self._cells, None
        while cells and not cells[-1]:  # empty cells at the end move no column
            cells.pop()
        if cells:  # a row of only empty cells is skipped
            self.lines.append(" | ".join(cells))

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in _HTML_BLOCKS or tag in _HTML_CELLS or tag == "tr":
            self._in_head = False  # a page whose <head> is never closed still has a body
        if tag in _HTML_SKIPPED or (tag in _HTML_CHROME and not self._sections):
            if tag == "nav" or tag in _HTML_CHROME:  # blocks end the line; an icon or script inside a sentence does not
                self._break()
            self._skipped.append(tag)
        elif self._skipped:
            return
        elif tag == "title":
            if self._title_done:  # a later <title> is not part of the text either
                self._skipped.append(tag)
            else:
                self._in_title = True
        elif tag == "head":
            self._in_head = True
        elif tag == "body":
            self._in_head = False
        elif tag == "br":
            self._words.append("\n" if self._pre else " ")
            if not self._pre:
                self._break()
        elif tag == "tr":
            if self._cells is not None:  # the previous row was never closed
                self._end_row()
            else:
                self._flush()
            self._cells = []
        elif tag in _HTML_CELLS:
            self._end_cell()  # also ends a cell that was never closed
            if self._cells is None:  # a cell outside a row still starts its own row
                self._cells = []
            self._in_cell = True
        elif tag in _HTML_BLOCKS or tag in _HTML_CHROME or tag in _HTML_SECTIONS:
            self._break()
            if tag == "pre":
                self._pre += 1
            elif tag in _HTML_SECTIONS:
                self._sections += 1

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        # <br/> and <hr/>: the same break as the plain tag, and no end tag follows.
        if tag in ("br", "hr"):
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if self._skipped:
            if tag in self._skipped:  # a stray end tag is ignored
                while self._skipped.pop() != tag:
                    pass
            return
        if tag == "title":
            if self._in_title:
                self._in_title = False
                self._title_done = True
        elif tag == "head":
            self._in_head = False
        elif tag == "tr" or (tag == "table" and self._cells is not None):
            self._end_row()
        elif tag in _HTML_CELLS:
            self._end_cell()
        elif tag in _HTML_BLOCKS or tag in _HTML_CHROME or tag in _HTML_SECTIONS:
            self._break()
            if tag == "pre" and self._pre:
                self._pre -= 1
            elif tag in _HTML_SECTIONS and self._sections:
                self._sections -= 1

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skipped and not self._in_head:
            self._words.append(data)

    def text(self) -> str:
        self.close()
        if self._in_title and "<" in self.title:
            # A <title> that is never closed swallows the rest of the page as its text: read that
            # text again as the page itself, without a title.
            rest = _HTMLText()
            rest.feed(self.title)
            return rest.text()
        if self._cells is not None:
            self._end_row()
        self._flush()
        title = " ".join(self.title.split())
        lines = self.lines
        if title and (not lines or lines[0] != title):
            lines = [title, *lines]
        return "\n".join(lines)


def _html(path: Path) -> str:
    """A saved web page as plain text, read with the same encodings as a text file."""
    parser = _HTMLText()
    parser.feed(_text(path))
    return parser.text()


def _delimiter(text: str) -> str:
    """Pick comma, semicolon or tab from the first line, ignoring quoted text."""
    
    counts = {",": 0, ";": 0, "\t": 0}
    in_quotes = False
    for char in text:
        if char == '"':
            in_quotes = not in_quotes
        elif char in "\r\n" and not in_quotes:
            break
        elif char in counts and not in_quotes:
            counts[char] += 1
    best = max(counts, key=counts.get)
    if counts[best] == 0 or list(counts.values()).count(counts[best]) > 1:
        return ","
    return best


def _column_letter(number: int) -> str:
    """1 -> A, 26 -> Z, 27 -> AA: the letter a spreadsheet shows above a column."""
    letters = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(ord("A") + remainder) + letters
    return letters


def _csv(path: Path) -> str:
    """Read CSV rows as spreadsheet-style cell references."""
    text = _text(path)
    delimiter = "\t" if path.suffix.lower() == ".tsv" else _delimiter(text)
    reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter)
    
    rows = []
    for row_number, row in enumerate(reader, start=1):
        cells = [
            f"{_column_letter(column_number)}{row_number}={value}"
            for column_number, value in enumerate(row, start=1)
            if value != ""
        ]
        if cells:
            rows.append(" | ".join(cells))

    return "\n".join(rows)


def _parse_timestamp(raw: str, *, srt: bool) -> int | None:
    """Parse a WebVTT or SubRip timestamp into whole seconds, or None if malformed."""
    sep = r"[,.]" if srt else r"\."
    match = re.fullmatch(rf"(?:(\d+):)?(\d{{2}}):(\d{{2}}){sep}\d{{3}}", raw.strip())
    if not match:
        return None
    hours = int(match.group(1)) if match.group(1) is not None else 0
    minutes = int(match.group(2))
    seconds = int(match.group(3))
    if minutes >= 60 or seconds >= 60:
        return None
    return hours * 3600 + minutes * 60 + seconds


def _format_timestamp(seconds: int, *, include_hours: bool) -> str:
    """Format whole seconds as mm:ss, or hh:mm:ss when include_hours is True."""
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if include_hours or hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


_VOICE_RE = re.compile(r"<v(?:\.[^>\s]+)*\s+([^>]+)>")


def _strip_cue_segment(segment: str) -> str:
    """Strip inline tags/entities and collapse whitespace in a cue segment."""
    cleaned = re.sub(r"<[^>]+>", "", segment)
    return " ".join(html.unescape(cleaned).split())


def _extract_prefix_speaker(cleaned: str) -> tuple[str | None, str]:
    """Extract optional 'Speaker: text' prefix from plain cue text."""
    prefix_match = re.match(r"^([^\W\d_][\w .'-]{0,59}):\s+(.+)$", cleaned)
    if prefix_match:
        return prefix_match.group(1).strip(), prefix_match.group(2).strip()
    return None, cleaned


def _clean_cue_text(lines: list[str]) -> list[tuple[str | None, str]]:
    """Extract (speaker, text) turns from cue text lines, splitting multi-voice cues."""
    raw = " ".join(line.strip() for line in lines if line.strip())
    if not raw:
        return []
    matches = list(_VOICE_RE.finditer(raw))
    if not matches:
        cleaned = _strip_cue_segment(raw)
        if not cleaned:
            return []
        return [_extract_prefix_speaker(cleaned)]
    turns: list[tuple[str | None, str]] = []
    if matches[0].start() > 0:
        leading = _strip_cue_segment(raw[: matches[0].start()])
        if leading:
            turns.append(_extract_prefix_speaker(leading))
    for idx, match in enumerate(matches):
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw)
        cleaned = _strip_cue_segment(raw[match.end() : end])
        if cleaned:
            turns.append((match.group(1).strip(), cleaned))
    return turns


def _format_turns(cues: list[tuple[int, str | None, str]]) -> str:
    """Merge consecutive cues from the same speaker and format as [mm:ss] Speaker: text."""
    merged: list[tuple[int, str | None, str]] = []
    for start, speaker, text in cues:
        if not text:
            continue
        if merged and speaker is not None and merged[-1][1] == speaker:
            prev_start, prev_speaker, prev_text = merged[-1]
            merged[-1] = (prev_start, prev_speaker, f"{prev_text} {text}")
        else:
            merged.append((start, speaker, text))
    if not merged:
        return ""
    include_hours = any(ts >= 3600 for ts, _, _ in merged)
    lines = []
    for ts, speaker, text in merged:
        stamp = _format_timestamp(ts, include_hours=include_hours)
        lines.append(f"[{stamp}] {speaker}: {text}" if speaker else f"[{stamp}] {text}")
    return "\n".join(lines)


def _parse_transcript_blocks(text: str, *, srt: bool) -> str:
    """Parse WebVTT or SubRip cue blocks into clean, citable turns."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return ""
    cues: list[tuple[int, str | None, str]] = []
    for block in re.split(r"\n[ \t]*\n+", normalized):
        lines = [line for line in block.split("\n") if line.strip() != ""]
        if not lines:
            continue
        first = lines[0].strip()
        if not srt and (
            first.startswith("WEBVTT")
            or first == "NOTE"
            or first.startswith(("NOTE ", "NOTE\t"))
            or first == "STYLE"
            or first.startswith(("STYLE ", "STYLE\t"))
            or first == "REGION"
            or first.startswith(("REGION ", "REGION\t"))
        ):
            continue
        timing_idx = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if timing_idx is None:
            continue
        left, right = lines[timing_idx].split("-->", 1)
        start_token = left.strip()
        end_tokens = right.strip().split()
        if not end_tokens:
            continue
        start_secs = _parse_timestamp(start_token, srt=srt)
        end_secs = _parse_timestamp(end_tokens[0], srt=srt)
        if start_secs is None or end_secs is None:
            continue
        for speaker, cue_text in _clean_cue_text(lines[timing_idx + 1 :]):
            if cue_text:
                cues.append((start_secs, speaker, cue_text))
    return _format_turns(cues)


def _vtt(path: Path) -> str:
    """Load a WebVTT (.vtt) transcript into clean, citable turns."""
    return _parse_transcript_blocks(_text(path), srt=False)


def _srt(path: Path) -> str:
    """Load a SubRip (.srt) transcript into clean, citable turns."""
    return _parse_transcript_blocks(_text(path), srt=True)


def _parse_icalendar_property(line: str) -> tuple[str, dict[str, str], str]:
    """Parse an iCalendar property, respecting quoted parameter values."""
    in_quotes = False
    colon_index = -1

    # Find the first colon outside quoted parameter values.
    for index, char in enumerate(line):
        if char == '"':
            in_quotes = not in_quotes
        elif char == ":" and not in_quotes:
            colon_index = index
            break

    if colon_index == -1 or in_quotes:
        raise ValueError("invalid iCalendar property")

    header = line[:colon_index].strip()
    value = line[colon_index + 1:]

    # Split the header on semicolons outside quoted values.
    parts = []
    current = []
    in_quotes = False

    for char in header:
        if char == '"':
            in_quotes = not in_quotes

        if char == ";" and not in_quotes:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)

    if in_quotes:
        raise ValueError("unclosed quoted parameter")

    parts.append("".join(current))

    property_name = parts[0].strip().upper()

    if not property_name:
        raise ValueError("missing property name")

    params = {}

    for part in parts[1:]:
        if "=" not in part:
            raise ValueError("invalid property parameter")

        key, parameter_value = part.split("=", 1)
        key = key.strip().upper()
        parameter_value = parameter_value.strip()

        if not key:
            raise ValueError("empty parameter name")

        if (
            len(parameter_value) >= 2
            and parameter_value.startswith('"')
            and parameter_value.endswith('"')
        ):
            parameter_value = parameter_value[1:-1]

        params[key] = parameter_value

    return property_name, params, value

def _unfold_icalendar_lines(text: str) -> list[str]:
    """Normalize and unfold iCalendar lines."""

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    unfolded = []

    for line in normalized.split("\n"):
        line = line.rstrip()

        if line.startswith((" ", "\t")):
            if unfolded:
                unfolded[-1] += line[1:]
            continue

        if line:
            unfolded.append(line)

    return unfolded

def _ics_unescape(value: str) -> str:
    """Unescape iCalendar text values in a single pass."""
    return re.sub(
        r"\\([\\;,nN])",
        lambda match: {
            "\\": "\\",
            ";": ";",
            ",": ",",
            "n": "\n",
            "N": "\n",
        }[match.group(1)],
        value,
    )


def _ics_datetime(value: str, params: dict[str, str]):
    """Parse an iCalendar date or date-time without failing on unknown zones."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if len(value) == 8:
        parsed = datetime.strptime(value, "%Y%m%d")
        return parsed, parsed.strftime("%Y-%m-%d (all day)")

    if value.endswith("Z"):
        parsed = datetime.strptime(value, "%Y%m%dT%H%M%SZ")
        parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed, parsed.strftime("%Y-%m-%d %H:%M UTC")

    parsed = datetime.strptime(value, "%Y%m%dT%H%M%S")
    tzid = params.get("TZID")

    if tzid:
        try:
            parsed = parsed.replace(tzinfo=ZoneInfo(tzid))
            return parsed, parsed.strftime("%Y-%m-%d %H:%M %Z")
        except ZoneInfoNotFoundError:
            return parsed, f"{parsed:%Y-%m-%d %H:%M} ({tzid}; timezone unknown)"

    return parsed, parsed.strftime("%Y-%m-%d %H:%M")


def _ics_recurrence(value: str) -> str:
    """Turn common RRULE values into readable recurrence descriptions."""
    rules = {}

    for part in value.split(";"):
        if "=" in part:
            key, item = part.split("=", 1)
            rules[key.upper()] = item.upper()

    frequency = rules.get("FREQ", "")
    interval = int(rules.get("INTERVAL", "1"))

    names = {
        "DAILY": "day",
        "WEEKLY": "week",
        "MONTHLY": "month",
        "YEARLY": "year",
    }

    if frequency not in names:
        return f"Repeats (RRULE: {value})"

    unit = names[frequency]

    if interval == 1:
        description = f"Every {unit}"
    else:
        description = f"Every {interval} {unit}s"

    weekdays = {
        "MO": "Monday",
        "TU": "Tuesday",
        "WE": "Wednesday",
        "TH": "Thursday",
        "FR": "Friday",
        "SA": "Saturday",
        "SU": "Sunday",
    }

    ordinals = {
        1: "first",
        2: "second",
        3: "third",
        4: "fourth",
        5: "fifth",
        -1: "last",
        -2: "second-to-last",
        -3: "third-to-last",
        -4: "fourth-to-last",
        -5: "fifth-to-last",
    }

    if "BYDAY" in rules:
        days = []

        for day in rules["BYDAY"].split(","):
            match = re.fullmatch(r"([+-]?\d+)?(MO|TU|WE|TH|FR|SA|SU)", day)

            if not match:
                days.append(day)
                continue

            ordinal_text, weekday_code = match.groups()
            weekday = weekdays[weekday_code]

            if ordinal_text:
                ordinal = int(ordinal_text)
                ordinal_name = ordinals.get(ordinal)

                if ordinal_name:
                    days.append(f"{ordinal_name} {weekday}")
                else:
                    days.append(f"{ordinal_text} {weekday}")
            else:
                days.append(weekday)

        description += ": " + ", ".join(days)

    return description


def _ics(path: Path) -> str:
    """Load an iCalendar file into readable event blocks."""

    raw = _text(path)
    lines = [line.rstrip() for line in _unfold_icalendar_lines(raw)]

    events = []
    current_event = None
    nested_component_depth = 0

    for line in lines:
        if current_event is None:
            if line == "BEGIN:VEVENT":
                current_event = []
                nested_component_depth = 0
            continue

        if line.startswith("BEGIN:"):
            nested_component_depth += 1
            continue

        if line.startswith("END:"):
            if nested_component_depth > 0:
                nested_component_depth -= 1
            elif line == "END:VEVENT":
                if current_event:
                    events.append(current_event)
                current_event = None
            continue

        if nested_component_depth > 0:
            continue

        try:
            current_event.append(_parse_icalendar_property(line))
        except ValueError:
            continue
    # Preserve a readable event even if END:VEVENT is missing.
    if current_event:
        events.append(current_event)

    if not events:
        return ""

    parsed_events = []

    for properties in events:
        fields = {}
        attendees = []

        for name, params, value in properties:
            value = _ics_unescape(value)

            if name == "ATTENDEE":
                email = re.sub(r"(?i)^mailto:", "", value)
                attendee_name = params.get("CN", email)
                status = params.get("PARTSTAT", "NEEDS-ACTION")
                attendees.append(
                    f"{attendee_name} <{email}> — {status.replace('-', ' ').lower()}"
                )

            elif name == "ORGANIZER":
                email = re.sub(r"(?i)^mailto:", "", value)
                fields["organizer"] = params.get("CN", email)
                fields["organizer_email"] = email

            else:
                fields[name] = (value, params)

        summary = fields.get("SUMMARY", ("Untitled event",))[0]
        status = fields.get("STATUS", ("",))[0].upper()

        start_text = "Not specified"
        start_sort = datetime.max.replace(tzinfo=timezone.utc)


        if "DTSTART" in fields:
            value, params = fields["DTSTART"]

            try:
                start_dt, start_text = _ics_datetime(value, params)
                start_sort = start_dt

                if start_sort.tzinfo is None:
                    start_sort = start_sort.astimezone()

                start_sort = start_sort.astimezone(timezone.utc)

            except (ValueError, OverflowError):
                start_text = value

        end_text = None

        if "DTEND" in fields:
            value, params = fields["DTEND"]

            try:
                _, end_text = _ics_datetime(value, params)
            except (ValueError, OverflowError):
                end_text = value

        output = [f"Event: {summary}"]

        if status == "CANCELLED":
            output.append("Status: CANCELLED")

        output.append(f"Starts: {start_text}")

        if end_text:
            output.append(f"Ends: {end_text}")

        if "organizer" in fields:
            output.append(
                f"Organizer: {fields['organizer']} "
                f"<{fields['organizer_email']}>"
            )

        if attendees:
            output.append("Attendees:")
            output.extend(f"- {attendee}" for attendee in attendees)

        if "LOCATION" in fields:
            output.append(f"Location: {fields['LOCATION'][0]}")

        if "URL" in fields:
            output.append(f"Meeting link: {fields['URL'][0]}")

        if "DESCRIPTION" in fields:
            output.append(f"Description:\n{fields['DESCRIPTION'][0]}")

        if "RRULE" in fields:
            output.append(
                f"Repeats: {_ics_recurrence(fields['RRULE'][0])}"
            )


        parsed_events.append((start_sort, "\n".join(output)))

    now = datetime.now(timezone.utc)

    # Upcoming events first (earliest first), then past events (latest first).
    parsed_events.sort(
        key=lambda event: (
            event[0] < now,
            event[0] if event[0] >= now else -event[0].timestamp(),
        )
    )
    return "\n\n".join(event[1] for event in parsed_events)


def load(paths: list[Path]) -> list[Source]:
    sources = []
    for path in paths:
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            kind = "pdf"
        elif suffix in (".xlsx", ".xlsm"):
            kind = "xlsx"
        elif suffix in (".csv", ".tsv"):
            kind = "csv"
        elif suffix == ".docx":
            kind = "docx"
        elif suffix == ".pptx":
            kind = "pptx"
        elif suffix == ".odt":
            kind = "odt"
        elif suffix == ".ods":
            kind = "ods"
        elif suffix == ".rtf":
            kind = "rtf"
        elif suffix == ".ics":
            kind = "icalendar"
        elif suffix in (".vtt", ".srt"):
            kind = "transcript"
        elif suffix in (".html", ".htm"):
            kind = "html"
        else:
            kind = "text"
        try:
            if kind == "pdf":
                text, warning = _pdf(path)
            elif kind == "xlsx":
                text = _xlsx(path)
                warning = None
            elif kind == "csv":
                text = _csv(path)
                warning = None
            elif kind == "docx":
                text = _docx(path)
                warning = None
            elif kind == "pptx":
                text = _pptx(path)
                warning = None
            elif kind == "odt":
                text = _odt(path)
                warning = None
            elif kind == "ods":
                text = _ods(path)
                warning = None
            elif kind == "rtf":
                text = _rtf(path)
                warning = None
            elif kind == "icalendar":
                text = _ics(path)
                warning = None
            elif kind == "transcript":
                text = _vtt(path) if suffix == ".vtt" else _srt(path)
                warning = None
            elif kind == "html":
                text = _html(path)
                warning = None
            else:
                text = _text(path)
                warning = None
        except Exception:
            text = ""
            warning = f"could not read {kind.upper()}"
        if not text.strip() and warning is None:
            warning = "no text found"
        sources.append(Source(path.name, kind, text, warning))
    return sources


MIME_TO_SUFFIX: dict[str, str] = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-excel.sheet.macroenabled.12": ".xlsm",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.oasis.opendocument.text": ".odt",
    "application/vnd.oasis.opendocument.spreadsheet": ".ods",
    "application/rtf": ".rtf",
    "text/rtf": ".rtf",
    "text/csv": ".csv",
    "application/csv": ".csv",
    "text/tab-separated-values": ".tsv",
    "text/calendar": ".ics",
}


def suffix_for_mime(mime_type: str | None) -> str | None:
    """Map a MIME type (ignoring parameters like charset) to a supported file suffix."""
    if not mime_type:
        return None
    base = mime_type.split(";", 1)[0].strip().lower()
    return MIME_TO_SUFFIX.get(base)


def load_bytes(data: bytes, mime_type: str, name: str = "resource") -> tuple[str, str | None]:
    """Decode raw bytes of a known MIME type using the same loaders as local files.

    Writes to a temporary directory that is always removed on exit.
    """
    import tempfile

    suffix = suffix_for_mime(mime_type)
    if suffix is None:
        return "", f"unsupported binary type {mime_type or 'unknown'}"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"resource{suffix}"
        path.write_bytes(data)
        loaded = load([path])
    if not loaded:
        return "", f"could not read {mime_type}"
    return loaded[0].text, loaded[0].warning


def as_prompt(sources: list[Source]) -> str:
    """One stable block of text: same files in, same bytes out, so the prompt cache holds.
    The name is escaped, so a file called 'Offer "final".pdf' or 'R&D <draft>.md' still gives a valid tag."""
    return "\n\n".join(f'<source name="{html.escape(s.name, quote=True)}" kind="{s.kind}">\n{s.text}\n</source>'
                         for s in sources)
