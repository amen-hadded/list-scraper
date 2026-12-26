"""Tests for list_scraper.files module: CSV, JSON and Excel."""

import csv
import io
import json
import zipfile
from xml.etree import ElementTree

import pytest

from list_scraper.files import save_csv, save_xlsx, to_csv, to_xlsx

ITEMS = [
    {"title": "Laptop <A> & \"co\"", "price": "1 299,50 €", "amount": 1299.5, "rating": "4.5", "url": "https://shop.test/p?a=1&b=2",
     "details": "N/A", "features": {"memory": "16 GB"}},
    {"title": "لابتوب 📱", "price": "N/A", "amount": None, "rating": "N/A", "url": "N/A", "details": "N/A"},
]
MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def sheet_of(book: bytes) -> tuple:
    """The rows of an Excel workbook, and the addresses that its cells open"""
    with zipfile.ZipFile(io.BytesIO(book)) as archive:
        parts = {name: ElementTree.fromstring(archive.read(name)) for name in archive.namelist()}  # each one is valid XML
    sheet = parts["xl/worksheets/sheet1.xml"]
    rows = [{cell.get("r"): float(cell.find(f"{MAIN}v").text) if cell.get("t") is None else "".join(cell.itertext())
             for cell in row} for row in sheet.iter(f"{MAIN}row")]
    links = parts.get("xl/worksheets/_rels/sheet1.xml.rels")
    return rows, [] if links is None else [link.get("Target") for link in links]


def test_excel_workbook(tmp_path):
    assert save_xlsx(ITEMS, str(tmp_path / "list.xlsx"))
    rows, links = sheet_of((tmp_path / "list.xlsx").read_bytes())
    # What no entry has makes no column, and what the texts say makes some
    assert list(rows[0].values()) == ["title", "price", "amount", "rating", "url", "memory"]
    assert rows[1] == {"A2": "Laptop <A> & \"co\"", "B2": "1 299,50 €", "C2": 1299.5, "D2": 4.5, "E2": "https://shop.test/p?a=1&b=2", "F2": "16 GB"}
    assert rows[2] == {"A3": "لابتوب 📱"}
    assert set(links) == {"https://shop.test/p?a=1&b=2"}


def test_excel_keeps_texts_as_texts():
    rows, _ = sheet_of(to_xlsx(["code", "count", "text"], [["007", "12", "=1+1"], ["012", "7", "a\x0bb"]]))
    assert rows[1] == {"A2": "007", "B2": 12, "C2": "=1+1"}
    assert rows[2] == {"A3": "012", "B3": 7, "C3": "ab"}


def test_excel_with_many_columns():
    rows, _ = sheet_of(to_xlsx([str(n) for n in range(30)], [[n for n in range(30)]]))
    assert list(rows[1])[25:28] == ["Z2", "AA2", "AB2"]


@pytest.mark.parametrize("text, written", [
    ('=HYPERLINK("https://bad.test")', '\'=HYPERLINK("https://bad.test")'), ("@SUM(1)", "'@SUM(1)"), ("+1+cmd|'/C calc'!A0", "'+1+cmd|'/C calc'!A0"),
    ("-67% | In stock", "-67% | In stock"), ("+216 71 000 000", "+216 71 000 000"), ("Laptop (new)", "Laptop (new)"),
])
def test_no_formula_comes_from_a_site(text, written):
    assert next(csv.reader(io.StringIO(to_csv(["a"], [[text]]).decode("utf-8-sig").splitlines()[1]))) == [written]


def test_csv_for_french_spreadsheets(tmp_path):
    assert to_csv(["prix", "titre"], [[1299.5, "a;b"], [None, "c"]], french=True).decode("utf-8-sig") == 'prix;titre\r\n1299,5;"a;b"\r\n;c\r\n'
    assert save_csv(ITEMS, str(tmp_path / "list.csv"))
    assert (tmp_path / "list.csv").read_bytes().startswith(b"\xef\xbb\xbftitle,price,amount")
