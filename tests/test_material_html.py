"""Saved web pages (.html, .htm) as call material (#156)."""

from copilot.material import load


def _page(tmp_path, name, markup, encoding="utf-8"):
    path = tmp_path / name
    path.write_bytes(markup.encode(encoding))
    return path


def test_html_keeps_title_headings_paragraphs_and_lists_in_order(tmp_path):
    path = _page(
        tmp_path,
        "pricing.html",
        "<!DOCTYPE html><html><head><title>Acme pricing</title>"
        '<meta charset="utf-8"><link rel="stylesheet" href="site.css"></head>'
        "<body><h1>Plans</h1>"
        "<p>Team plan:\n   40 EUR per   seat.</p>"
        "<ul><li>Annual billing</li><li>Monthly billing</li></ul>"
        "<p>Mixed <b>bold</b> and <a href='/x'>linked</a> text.</p>"
        "</body></html>",
    )

    [source] = load([path])

    assert source.kind == "html"
    assert source.warning is None
    assert source.text == (
        "Acme pricing\n"
        "Plans\n"
        "Team plan: 40 EUR per seat.\n"
        "Annual billing\nMonthly billing\n"
        "Mixed bold and linked text."
    )


def test_html_drops_scripts_styles_and_page_chrome(tmp_path):
    path = _page(
        tmp_path,
        "page.html",
        "<html><head><style>p { color: red }</style>"
        "<script>var price = 'not this';</script></head><body>"
        "<header><a href='/'>Home</a> Sign in</header>"
        "<nav><ul><li>Products</li><li>Blog</li></ul></nav>"
        "<main><p>The refund window is 30 days.</p>"
        "<script>track('<p>hidden</p>')</script><noscript>Enable JavaScript</noscript></main>"
        "<footer>Copyright 2026</footer></body></html>",
    )

    assert load([path])[0].text == "The refund window is 30 days."


def test_html_decodes_entities(tmp_path):
    path = _page(
        tmp_path,
        "entities.html",
        "<title>R&amp;D &mdash; notes</title>"
        "<p>Price &lt; 50&nbsp;&euro; &amp; &quot;fair&quot; &#8212; caf&eacute; &#x2713;</p>",
    )

    assert load([path])[0].text == 'R&D — notes\nPrice < 50 € & "fair" — café ✓'


def test_html_tables_become_rows_of_cells(tmp_path):
    path = _page(
        tmp_path,
        "table.html",
        "<table><tr><th>Plan</th><th>Price</th></tr>"
        "<tr><td>Team</td><td>200</td></tr>"
        "<tr><td>Solo</td><td></td></tr></table>"
        "<p>After the table</p>",
    )

    assert load([path])[0].text == "Plan | Price\nTeam | 200\nSolo\nAfter the table"


def test_html_line_breaks_and_preformatted_text(tmp_path):
    path = _page(
        tmp_path,
        "breaks.html",
        "<p>Line one<br>line two<br/>line three</p>"
        "<pre>def f():\n    return 1</pre>",
    )

    assert load([path])[0].text == "Line one\nline two\nline three\ndef f():\n    return 1"


def test_broken_html_still_gives_its_text(tmp_path):
    path = _page(
        tmp_path,
        "broken.htm",
        "<html><head><title>Draft</title><body><h2>Agenda<p>First item<div>Second <b>item"
        "<table><tr><td>a<td>b<tr><td>c</table></i></span><p>End",
    )

    [source] = load([path])

    assert source.kind == "html"
    assert source.warning is None
    assert "Agenda" in source.text
    assert "First item" in source.text
    assert "Second item" in source.text
    assert "a | b\nc" in source.text
    assert source.text.endswith("End")


def test_html_with_unclosed_title_still_reads_the_page(tmp_path):
    path = _page(tmp_path, "title.html", "<html><head><title>Draft<body><h1>Agenda</h1><p>First item")

    assert load([path])[0].text == "Draft\nAgenda\nFirst item"


def test_html_with_unclosed_head_still_reads_the_body(tmp_path):
    path = _page(tmp_path, "head.html", "<html><head><title>Notes</title><p>Body text</p>")

    assert load([path])[0].text == "Notes\nBody text"


def test_html_title_is_not_repeated_when_the_page_starts_with_it(tmp_path):
    path = _page(tmp_path, "same.html", "<title>Q3 review</title><h1>Q3 review</h1><p>Revenue up</p>")

    assert load([path])[0].text == "Q3 review\nRevenue up"


def test_html_with_no_text_is_flagged(tmp_path):
    path = _page(
        tmp_path,
        "empty.html",
        "<html><head><script>app()</script></head><body><div id='root'></div>"
        "<nav>Menu</nav></body></html>",
    )

    [source] = load([path])

    assert source.kind == "html"
    assert source.text == ""
    assert source.warning == "no text found"


def test_htm_suffix_and_upper_case_are_read_as_html(tmp_path):
    path = _page(tmp_path, "OLD.HTM", "<p>Legacy page</p>")

    [source] = load([path])

    assert source.kind == "html"
    assert source.text == "Legacy page"


def test_html_saved_in_windows_1252_is_read(tmp_path):
    path = _page(tmp_path, "legacy.html", "<p>Café – €5</p>", encoding="cp1252")

    assert load([path])[0].text == "Café – €5"


def test_stray_end_tags_do_not_hide_later_text(tmp_path):
    path = _page(tmp_path, "stray.html", "</nav></footer><p>Still here</p></script><p>And here</p>")

    assert load([path])[0].text == "Still here\nAnd here"


def test_setup_accepts_html_files():
    from copilot.setup import SUFFIXES, TYPES

    assert {".html", ".htm"} <= SUFFIXES
    assert "*.html" in TYPES and "*.htm" in TYPES


def test_svg_titles_are_not_added_to_the_page_title(tmp_path):
    path = _page(
        tmp_path,
        "icons.html",
        "<title>Acme pricing</title><body>"
        '<nav><a href="/"><svg><title>Menu</title></svg></a></nav>'
        "<p>Download <svg><title>arrow</title><path d='M0 0'/></svg> the report</p></body>",
    )

    assert load([path])[0].text == "Acme pricing\nDownload the report"


def test_text_inside_inline_svg_is_dropped(tmp_path):
    path = _page(
        tmp_path,
        "report.html",
        "<head><title>Report</title></head><body><svg><title>menu icon</title>"
        "<text x='0' y='10'>chart label</text></svg><p>Revenue 3M</p></body>",
    )

    assert load([path])[0].text == "Report\nRevenue 3M"


def test_only_the_first_title_names_the_page(tmp_path):
    path = _page(tmp_path, "two.html", "<title>First</title><title>Second</title><p>Body</p>")

    assert load([path])[0].text == "First\nBody"


def test_header_and_footer_inside_an_article_are_kept(tmp_path):
    path = _page(
        tmp_path,
        "article.html",
        "<title>Site</title><header><a href='/'>Home</a></header>"
        "<article><header><h1>Q3 pricing</h1><p>By Ann</p></header>"
        "<p>Price is 40 EUR.</p><footer>Updated 1 Dec</footer></article>"
        "<footer>Copyright 2026</footer>",
    )

    assert load([path])[0].text == "Site\nQ3 pricing\nBy Ann\nPrice is 40 EUR.\nUpdated 1 Dec"


def test_header_inside_main_or_section_is_kept(tmp_path):
    path = _page(
        tmp_path,
        "sections.html",
        "<main><header><h1>Handbook</h1></header>"
        "<section><header><h2>Leave</h2></header><p>25 days a year.</p></section></main>",
    )

    assert load([path])[0].text == "Handbook\nLeave\n25 days a year."


def test_a_cell_with_two_paragraphs_stays_one_cell(tmp_path):
    path = _page(
        tmp_path,
        "confluence.html",
        "<table><tr><th>Plan</th><th>Price</th><th>Seats</th></tr>\n"
        "<tr><td><p>Pro</p><p>(annual)</p></td><td>49</td><td>10</td></tr></table>",
    )

    assert load([path])[0].text == "Plan | Price | Seats\nPro (annual) | 49 | 10"


def test_a_line_break_or_div_inside_a_cell_stays_in_that_cell(tmp_path):
    path = _page(
        tmp_path,
        "notion.html",
        "<table><tr><th>Plan</th><th>Price</th><th>Seats</th></tr>"
        "<tr><td>Pro<br>annual</td><td>49</td><td>10</td></tr>"
        "<tr><td><div>Team</div><div><ul><li>monthly</li></ul></div></td>"
        "<th><p>99</p></th><td>25<br/></td></tr></table>"
        "<p>Prices in EUR.</p><p>Billed per seat.</p>",
    )

    assert load([path])[0].text == (
        "Plan | Price | Seats\n"
        "Pro annual | 49 | 10\n"
        "Team monthly | 99 | 25\n"
        "Prices in EUR.\n"
        "Billed per seat."
    )


def test_an_unclosed_cell_with_blocks_still_ends_at_the_next_cell(tmp_path):
    path = _page(
        tmp_path,
        "unclosed.html",
        "<table><tr><td><p>Pro</p><p>(annual)</p><td>49<tr><td>Solo<br>monthly<td>9</table>",
    )

    assert load([path])[0].text == "Pro (annual) | 49\nSolo monthly | 9"


def test_an_empty_cell_keeps_its_place_in_the_row(tmp_path):
    path = _page(
        tmp_path,
        "blank.html",
        "<table><tr><th>Plan</th><th>Price</th><th>Seats</th></tr>"
        "<tr><td></td><td>49</td><td>10</td></tr>"
        "<tr><td>Team</td><th> </th><td>25</td></tr>"
        "<tr><td>Solo</td><td>9</td><td></td></tr></table>",
    )

    assert load([path])[0].text == (
        "Plan | Price | Seats\n"
        " | 49 | 10\n"
        "Team |  | 25\n"
        "Solo | 9"
    )


def test_an_empty_unclosed_cell_keeps_its_place_and_an_empty_row_is_skipped(tmp_path):
    path = _page(
        tmp_path,
        "blank-unclosed.html",
        "<table><tr><td><td>49<td>10<tr><td></td><td><br></td></tr>"
        "<tr><td><p></p></td><td>Pro</td></tr></table>",
    )

    assert load([path])[0].text == " | 49 | 10\n | Pro"
