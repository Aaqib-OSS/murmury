"""LibreOffice spreadsheets (.ods) as call material (#185)."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from copilot.material import load

OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"


def _ods(path: Path, spreadsheet: str | None, styles: str = "") -> None:
    """A minimal .ods: a zip whose content.xml holds the sheets."""
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        if spreadsheet is not None:
            archive.writestr(
                "content.xml",
                f'<office:document-content xmlns:office="{OFFICE}" xmlns:text="{TEXT}" '
                f'xmlns:table="{TABLE}" xmlns:style="{STYLE}">'
                f"<office:automatic-styles>{styles}</office:automatic-styles>"
                f"<office:body><office:spreadsheet>{spreadsheet}"
                "</office:spreadsheet></office:body></office:document-content>",
            )


def _text_cell(text: str) -> str:
    return f"<table:table-cell><text:p>{text}</text:p></table:table-cell>"


def test_ods_lists_visible_sheets_with_cell_coordinates(tmp_path):
    path = tmp_path / "prices.ods"
    _ods(
        path,
        '<table:table table:name="Prices">'
        "<table:table-row>"
        f"{_text_cell('Plan')}"
        '<table:table-cell office:value-type="float" office:value="1200"><text:p>1,200</text:p>'
        "</table:table-cell>"
        "</table:table-row>"
        "<table:table-row>"
        f"{_text_cell('Team')}"
        '<table:table-cell office:value-type="float" office:value="200"><text:p>200</text:p>'
        "</table:table-cell>"
        "</table:table-row>"
        "</table:table>"
        '<table:table table:name="Notes">'
        f"<table:table-row>{_text_cell('renewal in May')}</table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    assert source.kind == "ods"
    assert source.warning is None
    assert source.text == (
        "[sheet Prices]\n"
        "A1=Plan | B1=1,200\n"
        "A2=Team | B2=200\n"
        "\n"
        "[sheet Notes]\n"
        "A1=renewal in May"
    )


def test_ods_hidden_sheet_by_style_is_left_out(tmp_path):
    path = tmp_path / "book.ods"
    _ods(
        path,
        '<table:table table:name="Visible" table:style-name="ta1">'
        f"<table:table-row>{_text_cell('shown')}</table:table-row>"
        "</table:table>"
        '<table:table table:name="Hidden" table:style-name="ta2">'
        f"<table:table-row>{_text_cell('secret')}</table:table-row>"
        "</table:table>",
        styles=f'<style:style style:name="ta2" style:family="table">'
        f'<style:table-properties table:display="false"/></style:style>',
    )

    [source] = load([path])

    assert "[sheet Visible]" in source.text
    assert "shown" in source.text
    assert "Hidden" not in source.text
    assert "secret" not in source.text


def test_ods_hidden_sheet_by_direct_table_display_is_left_out(tmp_path):
    path = tmp_path / "book.ods"
    _ods(
        path,
        '<table:table table:name="Hidden" table:display="false">'
        f"<table:table-row>{_text_cell('secret')}</table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    assert source.warning == "no text found"
    assert "secret" not in source.text


def test_ods_empty_cells_are_skipped(tmp_path):
    path = tmp_path / "book.ods"
    _ods(
        path,
        '<table:table table:name="Sheet1">'
        "<table:table-row>"
        f"{_text_cell('a')}"
        "<table:table-cell/>"
        f"{_text_cell('c')}"
        "</table:table-row>"
        "<table:table-row><table:table-cell/></table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    assert source.text == "[sheet Sheet1]\nA1=a | C1=c"


def test_ods_repeated_empty_columns_keep_the_right_letter(tmp_path):
    path = tmp_path / "book.ods"
    _ods(
        path,
        '<table:table table:name="Sheet1">'
        "<table:table-row>"
        "<table:table-cell/>"
        "<table:table-cell/>"
        f"{_text_cell('B2')}"
        '</table:table-row>'
        "<table:table-row>"
        '<table:table-cell table:number-columns-repeated="3"/>'
        '<table:table-cell office:value-type="float" office:value="1200"><text:p>1,200</text:p>'
        "</table:table-cell>"
        "</table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    assert source.text == "[sheet Sheet1]\nC1=B2\nD2=1,200"


def test_ods_repeated_rows_repeat_their_values(tmp_path):
    path = tmp_path / "book.ods"
    _ods(
        path,
        '<table:table table:name="Sheet1">'
        '<table:table-row table:number-rows-repeated="2">'
        f"{_text_cell('same')}"
        "</table:table-row>"
        f"<table:table-row>{_text_cell('next')}</table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    assert source.text == "[sheet Sheet1]\nA1=same\nA2=same\nA3=next"


def test_ods_cell_with_several_paragraphs_and_spans_stays_on_one_line(tmp_path):
    path = tmp_path / "book.ods"
    _ods(
        path,
        '<table:table table:name="Sheet1">'
        "<table:table-row><table:table-cell>"
        "<text:p>Team <text:span>plan</text:span></text:p>"
        "<text:p>(5 seats)</text:p>"
        "</table:table-cell></table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    assert source.text == "[sheet Sheet1]\nA1=Team plan (5 seats)"


def test_ods_written_by_calc_with_repeated_trailing_rows(tmp_path):
    path = tmp_path / "book.ods"
    _ods(
        path,
        '<table:table table:name="Sheet1">'
        f"<table:table-row>{_text_cell('only row')}</table:table-row>"
        '<table:table-row table:number-rows-repeated="1048576">'
        '<table:table-cell table:number-columns-repeated="1024"/>'
        "</table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    assert source.text == "[sheet Sheet1]\nA1=only row"


def test_broken_ods_cannot_be_read(tmp_path):
    path = tmp_path / "broken.ods"
    _ods(path, None)

    [source] = load([path])

    assert source.kind == "ods"
    assert source.text == ""
    assert source.warning == "could not read ODS"


def test_ods_that_is_not_a_zip_cannot_be_read(tmp_path):
    path = tmp_path / "not-a-zip.ods"
    path.write_text("Plans,1200", encoding="utf-8")

    [source] = load([path])

    assert source.warning == "could not read ODS"


def test_empty_ods_has_no_text(tmp_path):
    path = tmp_path / "empty.ods"
    _ods(path, '<table:table table:name="Sheet1"><table:table-row/></table:table>')

    [source] = load([path])

    assert source.warning == "no text found"


def test_uppercase_ods_extension_uses_the_ods_loader(tmp_path):
    path = tmp_path / "BOOK.ODS"
    _ods(
        path,
        '<table:table table:name="Sheet1">'
        f"<table:table-row>{_text_cell('upper')}</table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    assert source.kind == "ods"
    assert source.text == "[sheet Sheet1]\nA1=upper"


def test_ods_repeated_rows_are_capped(tmp_path):
    path = tmp_path / "book.ods"
    _ods(
        path,
        '<table:table table:name="Sheet1">'
        '<table:table-row table:number-rows-repeated="1000000">'
        f"{_text_cell('wide')}"
        "</table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    lines = source.text.splitlines()
    assert lines[0] == "[sheet Sheet1]"
    assert len(lines) == 1 + 1000


def test_ods_repeated_columns_are_capped(tmp_path):
    path = tmp_path / "book.ods"
    _ods(
        path,
        '<table:table table:name="Sheet1">'
        "<table:table-row>"
        '<table:table-cell table:number-columns-repeated="1000000"><text:p>wide</text:p></table:table-cell>'
        "</table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    assert source.text.count("=wide") == 1000
    assert source.text.startswith("[sheet Sheet1]\nA1=wide")


def test_ods_long_gap_of_empty_repeated_rows_keeps_the_row_reference(tmp_path):
    path = tmp_path / "book.ods"
    _ods(
        path,
        '<table:table table:name="Sheet1">'
        f"<table:table-row>{_text_cell('first')}</table:table-row>"
        '<table:table-row table:number-rows-repeated="2998"><table:table-cell/></table:table-row>'
        f"<table:table-row>{_text_cell('last')}</table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    assert source.text == "[sheet Sheet1]\nA1=first\nA3000=last"


def test_ods_long_gap_of_empty_repeated_columns_keeps_the_column_reference(tmp_path):
    path = tmp_path / "book.ods"
    _ods(
        path,
        '<table:table table:name="Sheet1">'
        "<table:table-row>"
        '<table:table-cell table:number-columns-repeated="1501"/>'
        f"{_text_cell('far')}"
        "</table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    assert source.text == "[sheet Sheet1]\nBET1=far"


def test_ods_cell_comment_is_not_part_of_the_cell_value(tmp_path):
    path = tmp_path / "book.ods"
    _ods(
        path,
        '<table:table table:name="Sheet1">'
        "<table:table-row><table:table-cell>"
        "<text:p>x<office:annotation><text:p>private note</text:p>"
        "</office:annotation></text:p>"
        "</table:table-cell></table:table-row>"
        "</table:table>",
    )

    [source] = load([path])

    assert source.text == "[sheet Sheet1]\nA1=x"
    assert "private note" not in source.text
