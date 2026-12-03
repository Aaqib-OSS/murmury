from copilot import material


def test_csv_rows_reach_prompt(tmp_path):
    path = tmp_path / "plans.csv"
    path.write_text('Company,Plan\n"Acme, Inc.",Pro\n\n', encoding="utf-8")

    sources = material.load([path])
    expected = "A1=Company | B1=Plan\nA2=Acme, Inc. | B2=Pro"

    assert sources[0].kind == "csv"
    assert sources[0].warning is None
    assert sources[0].text == expected
    assert material.as_prompt(sources) == f'<source name="plans.csv" kind="csv">\n{expected}\n</source>'


def test_empty_csv_warns(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_bytes(b"")

    [source] = material.load([path])

    assert source.text == ""
    assert source.warning == "no text found"


def test_cp1252_csv_preserves_accents(tmp_path):
    path = tmp_path / "companies.csv"
    path.write_bytes("Company\nCafé\n".encode("cp1252"))

    assert "A2=Café" in material.as_prompt(material.load([path]))


def test_csv_keeps_cell_coordinates_past_empty_columns(tmp_path):
    path = tmp_path / "wide.csv"
    row = ["00123", "", "Pro"] + [""] * 23 + ["Last"]
    path.write_text(",".join(row) + "\n", encoding="utf-8")

    [source] = material.load([path])

    assert source.text == "A1=00123 | C1=Pro | AA1=Last"


def test_semicolon_csv_splits_cells(tmp_path):
    path = tmp_path / "plans.csv"
    path.write_text("Company;Plan\nAcme;Pro\n", encoding="utf-8")

    [source] = material.load([path])

    assert source.text == "A1=Company | B1=Plan\nA2=Acme | B2=Pro"


def test_tab_separated_csv_splits_cells(tmp_path):
    path = tmp_path / "plans.csv"
    path.write_text("Company\tPlan\nAcme\tPro\n", encoding="utf-8")

    [source] = material.load([path])

    assert source.text == "A1=Company | B1=Plan\nA2=Acme | B2=Pro"


def test_tsv_file_is_read_as_tab_separated(tmp_path):
    path = tmp_path / "plans.tsv"
    path.write_text("Company\tPlan\nAcme\tPro\n", encoding="utf-8")

    [source] = material.load([path])

    assert source.text == "A1=Company | B1=Plan\nA2=Acme | B2=Pro"


def test_quoted_semicolon_in_comma_file_stays_one_cell(tmp_path):
    path = tmp_path / "plans.csv"
    path.write_text('"Acme; Inc.",Pro\n', encoding="utf-8")

    [source] = material.load([path])

    assert source.text == "A1=Acme; Inc. | B1=Pro"


def test_one_column_csv_keeps_one_cell_per_row(tmp_path):
    path = tmp_path / "companies.csv"
    path.write_text("Company\nAcme\n", encoding="utf-8")

    [source] = material.load([path])

    assert source.text == "A1=Company\nA2=Acme"