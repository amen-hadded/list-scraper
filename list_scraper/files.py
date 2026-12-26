"""
Writes what was collected to a file: CSV, JSON, or a real Excel workbook.
"""

import csv
import io
import json
import logging
import os
import re
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

logger = logging.getLogger(__name__)

# A spreadsheet would run a text of the site that looks like a formula
_FORMULA = re.compile(r"[=+\-@].*[(!]", re.S)
_PLAIN_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,14})(?:\.\d+)?")
_NOT_IN_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
MOST_LINKS = 60_000   # Excel opens no more in one sheet
LONGEST_TEXT = 32_000


def own_folder() -> Path:
    """Where the program keeps what it remembers from one time to the next"""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base or Path.home()) / "list-scraper"


def _known(value):
    """The value, or None when the site does not give it"""
    return None if value in ("", "N/A") else value


def table_of(products: list) -> tuple:
    """The products as (names of the columns that hold something, rows)"""
    products = [{**{name: value for name, value in p.items() if name != "features"}, **(p.get("features") or {})}
                for p in products]
    names = [name for name in dict.fromkeys(name for p in products for name in p)
             if any(_known(p.get(name)) is not None for p in products)]
    return names, [[_known(p.get(name)) for name in names] for p in products]


def to_csv(titles: list, rows: list, french: bool = False) -> bytes:
    """In French, spreadsheets expect semicolons between the columns, and decimal commas"""
    def write(value):
        if value is None:
            return ""
        if isinstance(value, (int, float)):
            return str(value).replace(".", ",") if french else str(value)
        return f"'{value}" if _FORMULA.match(str(value)) else str(value)

    text = io.StringIO(newline="")
    writer = csv.writer(text, delimiter=";" if french else ",")
    writer.writerow(titles)
    writer.writerows([write(value) for value in row] for row in rows)
    return text.getvalue().encode("utf-8-sig")  # with this encoding, Excel shows the accents


def to_json(names: list, rows: list) -> bytes:
    return json.dumps([dict(zip(names, row)) for row in rows], ensure_ascii=False, indent=2).encode("utf-8")


def _column(number: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA"""
    letters = ""
    number += 1
    while number:
        number, rest = divmod(number - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def to_xlsx(titles: list, rows: list, names: list = None) -> bytes:
    """
    An Excel workbook: true numbers, links that open, a header that stays in view and filters

    Args:
        titles: What is written above the columns
        names: What the columns are, when they are not called by their names: the
               "title" leads to the "url", and an "amount" has two decimals
    """
    names = names or titles
    rows = [list(row) for row in rows]
    for i in range(len(names)):
        # "12" in all the lines of a column is a number, "007" is not
        values = [row[i] for row in rows if row[i] is not None]
        if values and all(isinstance(value, str) and _PLAIN_NUMBER.fullmatch(value) for value in values):
            for row in rows:
                row[i] = None if row[i] is None else float(row[i]) if "." in row[i] else int(row[i])

    links, lines = [], []

    def cell(place: str, value, style: int) -> str:
        if value is None:
            return ""
        if isinstance(value, (int, float)):
            return f'<c r="{place}" s="{style}"><v>{value}</v></c>'
        text = escape(_NOT_IN_XML.sub("", str(value))[:LONGEST_TEXT])
        return f'<c r="{place}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'

    lines.append("".join(cell(f"{_column(i)}1", title, 1) for i, title in enumerate(titles)))
    address = names.index("url") if "url" in names else None
    for number, row in enumerate(rows, 2):
        cells = []
        for i, value in enumerate(row):
            place = f"{_column(i)}{number}"
            target = row[address] if names[i] == "title" and address is not None else value if names[i] in ("url", "image") else None
            is_link = isinstance(target, str) and target.startswith(("http://", "https://")) and len(target) < 2000
            if is_link and value is not None and len(links) < MOST_LINKS:
                links.append((place, target))
            style = 2 if is_link else 3 if names[i].startswith("amount") else 0
            cells.append(cell(place, value, style))
        lines.append("".join(cells))

    def width(i: int) -> int:
        longest = max([len(str(titles[i])) + 3, *(len(str(row[i])) for row in rows[:200] if row[i] is not None)])
        return max(9, min(longest + 2, 60 if names[i] in ("title", "details") else 32))

    last = f"{_column(len(names) - 1)}{len(rows) + 1}"
    main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    relations = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    package = "http://schemas.openxmlformats.org/package/2006"
    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    sheet = (
        f'<worksheet {main} xmlns:r="{relations}"><dimension ref="A1:{last}"/>'
        '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        "</sheetView></sheetViews>"
        "<cols>" + "".join(f'<col min="{i + 1}" max="{i + 1}" width="{width(i)}" customWidth="1"/>' for i in range(len(names)))
        + "</cols><sheetData>" + "".join(f'<row r="{n}">{line}</row>' for n, line in enumerate(lines, 1))
        + f'</sheetData><autoFilter ref="A1:{last}"/>'
        + ("<hyperlinks>" + "".join(f'<hyperlink ref="{place}" r:id="r{n}"/>' for n, (place, _) in enumerate(links))
           + "</hyperlinks>" if links else "")
        + "</worksheet>")
    parts = {
        "[Content_Types].xml":
            f'<Types xmlns="{package}/content-types"><Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{kind}.sheet.main+xml"/>'
            f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{kind}.worksheet+xml"/>'
            f'<Override PartName="/xl/styles.xml" ContentType="{kind}.styles+xml"/></Types>',
        "_rels/.rels":
            f'<Relationships xmlns="{package}/relationships">'
            f'<Relationship Id="r0" Type="{relations}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml":
            f'<workbook {main} xmlns:r="{relations}"><sheets><sheet name="list-scraper" sheetId="1" r:id="r0"/></sheets>'
            f"<definedNames><definedName name=\"_xlnm._FilterDatabase\" localSheetId=\"0\" hidden=\"1\">'list-scraper'!$A$1:"
            f"${_column(len(names) - 1)}${len(rows) + 1}</definedName></definedNames></workbook>",
        "xl/_rels/workbook.xml.rels":
            f'<Relationships xmlns="{package}/relationships">'
            f'<Relationship Id="r0" Type="{relations}/worksheet" Target="worksheets/sheet1.xml"/>'
            f'<Relationship Id="r1" Type="{relations}/styles" Target="styles.xml"/></Relationships>',
        "xl/styles.xml":  # 0: ordinary, 1: header, 2: link, 3: amount
            f'<styleSheet {main}><fonts count="3"><font><sz val="11"/><name val="Calibri"/></font>'
            '<font><b/><sz val="11"/><name val="Calibri"/></font>'
            '<font><u/><sz val="11"/><color rgb="FF0B57A4"/><name val="Calibri"/></font></fonts>'
            '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><fgColor rgb="FFE4EBF2"/></patternFill></fill></fills>'
            "<borders count=\"1\"><border/></borders><cellStyleXfs count=\"1\"><xf/></cellStyleXfs>"
            '<cellXfs count="4"><xf/><xf fontId="1" fillId="2" applyFont="1" applyFill="1"/>'
            '<xf fontId="2" applyFont="1"/><xf numFmtId="4" applyNumberFormat="1"/></cellXfs>'
            '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>',
        "xl/worksheets/sheet1.xml": sheet,
    }
    if links:
        parts["xl/worksheets/_rels/sheet1.xml.rels"] = (
            f'<Relationships xmlns="{package}/relationships">' + "".join(
                f'<Relationship Id="r{n}" Type="{relations}/hyperlink" Target={quoteattr(_NOT_IN_XML.sub("", target))} TargetMode="External"/>'
                for n, (_, target) in enumerate(links)) + "</Relationships>")

    file = io.BytesIO()
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            archive.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + text)
    return file.getvalue()


WRITERS = {"csv": to_csv, "json": to_json, "xlsx": to_xlsx}


def save(products: list, filename: str, kind: str = None) -> bool:
    """
    Saves products to a file

    Args:
        kind: "csv", "json" or "xlsx"; by default, what the name of the file ends with

    Returns:
        False if there is nothing to save, or if it failed
    """
    if not products:
        logger.warning("No products to save")
        return False
    path = Path(filename)
    kind = kind or path.suffix.lower()[1:]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "json":  # programs prefer each product as it is
            rows = [{name: _known(value) for name, value in p.items()} for p in products]
            path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            path.write_bytes(WRITERS[kind](*table_of(products)))
    except OSError as e:
        logger.error(f"{filename} could not be saved: {e}")
        return False
    logger.info(f"Results saved: {filename}")
    return True


def save_csv(products: list, filename: str = "results.csv") -> bool:
    """Saves products to CSV, for spreadsheets too: see save"""
    return save(products, filename, "csv")


def save_json(products: list, filename: str = "results.json") -> bool:
    """Saves products to JSON: see save"""
    return save(products, filename, "json")


def save_xlsx(products: list, filename: str = "results.xlsx") -> bool:
    """Saves products to an Excel workbook: see save"""
    return save(products, filename, "xlsx")
