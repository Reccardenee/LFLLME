import pytest
from app.core.ingestion import detect_format, parse_source


def test_html_import_removes_script_and_style_and_preserves_headings():
    source = b'''<!doctype html><html><head><title>Hidden title</title><style>.x{color:red}</style></head><body><h1>Research notes</h1><p>First paragraph.</p><script>alert("no")</script><p>Second paragraph.</p></body></html>'''
    parsed = parse_source("notes.html", source, "text/html")
    assert parsed.format == "html"
    assert "Research notes" in parsed.text
    assert "First paragraph." in parsed.text
    assert "Second paragraph." in parsed.text
    assert "alert" not in parsed.text
    assert "color:red" not in parsed.text


def test_csv_import_keeps_column_names_attached_to_values():
    source = "Name,Role,Note\nMira,Scholar,Studies old maps\nTomas,Guide,Knows the coast\n".encode()
    parsed = parse_source("characters.csv", source, "text/csv")
    assert parsed.format == "csv"
    assert "Name: Mira" in parsed.text
    assert "Role: Scholar" in parsed.text
    assert "Note: Studies old maps" in parsed.text
    assert parsed.metadata["row_count"] == 2
    assert parsed.metadata["column_count"] == 3


def test_csv_supports_semicolon_delimiter_and_utf8_bom():
    source = "\ufeffNome;Descrizione\nÈlia;Ricerca storica\n".encode("utf-8")
    parsed = parse_source("fonti.csv", source)
    assert "Nome: Èlia" in parsed.text
    assert "Descrizione: Ricerca storica" in parsed.text


@pytest.mark.parametrize(("filename", "expected"), [("page.htm", "html"), ("data.csv", "csv"), ("book.epub", "epub")])
def test_supported_format_detection(filename, expected):
    assert detect_format(filename) == expected


def test_empty_html_and_csv_fail_clearly():
    with pytest.raises(ValueError, match="HTML contains no readable text"):
        parse_source("empty.html", b"<html><script>ignore()</script></html>")
    with pytest.raises(ValueError, match="CSV contains no readable rows"):
        parse_source("empty.csv", b"\n\n")
