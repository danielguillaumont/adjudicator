"""Offline reviewer sheets for access reviews: XLSX and CSV, HMAC-checked. Pure.

A manager who never logs in gets a sheet of their items, fills in Decision
and Justification, and the owner imports it back. Each row carries a check
value: an HMAC over the row's identifying cells with a per-campaign key. A row
that was edited, or that comes from another campaign, fails the check and is
refused by name.

XLSX is written with the standard library and read with ``defusedxml`` under
size, member-count and row limits; no formulas are ever evaluated.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import re
import zipfile
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

if TYPE_CHECKING:  # type hints only; all parsing goes through defusedxml
    from xml.etree.ElementTree import Element  # nosec B405  # type hints only, never parses

SheetFormat = Literal["xlsx", "csv"]

MAX_SHEET_BYTES: Final = 5 * 1024 * 1024
MAX_ROWS: Final = 10_000
MAX_MEMBERS: Final = 64
MAX_UNCOMPRESSED: Final = 40 * 1024 * 1024
MAX_RATIO: Final = 200
SHEET_NAME: Final = "Review"
KEY_CONTEXT: Final = b"adjudicator.review-sheet.v1:"

# (key, header). Item, Reviewer, Who, Access and Type are signed.
COLUMNS: Final[tuple[tuple[str, str], ...]] = (
    ("item", "Item ID"),
    ("reviewer", "Reviewer"),
    ("principal", "Who"),
    ("kind", "Kind"),
    ("access", "Access"),
    ("type", "Type"),
    ("privileged", "Privileged"),
    ("risk", "Risk"),
    ("recommendation", "Recommendation"),
    ("decision", "Decision"),
    ("justification", "Justification"),
    ("check", "Check (don't edit)"),
)
SIGNED: Final = ("item", "reviewer", "principal", "access", "type")
# Columns added after sheets were first issued: a sheet exported before them still imports.
OPTIONAL: Final = frozenset({"risk"})
HEADERS: Final = {header.lower(): key for key, header in COLUMNS}
DECISION_WORDS: Final = {
    "keep": "keep",
    "revoke": "revoke",
    "needs info": "needs_info",
    "needs_info": "needs_info",
    "needs-info": "needs_info",
}
_CSV_DANGEROUS: Final = ("=", "+", "-", "@", "\t", "\r")
_ILLEGAL_XML: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_CELL_REF: Final = re.compile(r"^([A-Z]{1,3})(\d+)$")


class SheetRefused(ValueError):
    """The uploaded sheet can't be used. The message is safe to show."""


@dataclass(frozen=True)
class SheetRow:
    item: str
    reviewer: str
    principal: str
    kind: str
    access: str
    type: str
    privileged: str
    recommendation: str
    risk: str = ""
    decision: str = ""
    justification: str = ""
    check: str = ""

    def cells(self) -> list[str]:
        return [str(getattr(self, key)) for key, _ in COLUMNS]


@dataclass(frozen=True)
class ParsedRow:
    number: int  # as the reviewer sees it (header is row 1)
    values: Mapping[str, str]


@dataclass(frozen=True)
class SheetDecision:
    number: int
    item_id: str
    decision: str
    justification: str


# ------------------------------------------------------------------ keys


def campaign_key(secret: bytes, campaign_id: str) -> bytes:
    """A per-campaign HMAC key derived from the local sheet secret."""
    return hmac.new(secret, KEY_CONTEXT + campaign_id.encode("ascii"), hashlib.sha256).digest()


def row_check(key: bytes, values: Mapping[str, str]) -> str:
    message = "\x1f".join(str(values.get(name, "")).strip() for name in SIGNED)
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def signed(key: bytes, row: SheetRow) -> SheetRow:
    values = {name: getattr(row, name) for name in SIGNED}
    return SheetRow(**{**row.__dict__, "check": row_check(key, values)})


# --------------------------------------------------------------- writing


def _xml_text(value: str) -> str:
    value = _ILLEGAL_XML.sub("", value)
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _column(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        name = chr(65 + rem) + name
    return name


def _sheet_xml(rows: Sequence[Sequence[str]], widths: Sequence[int], validation: str | None) -> str:
    out = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        '<sheetViews><sheetView workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        "</sheetView></sheetViews>",
        "<cols>",
    ]
    for i, width in enumerate(widths, start=1):
        out.append(f'<col min="{i}" max="{i}" width="{width}" customWidth="1"/>')
    out.append("</cols><sheetData>")
    for r, row in enumerate(rows, start=1):
        style = ' s="1"' if r == 1 else ""
        out.append(f'<row r="{r}">')
        for c, value in enumerate(row):
            out.append(
                f'<c r="{_column(c)}{r}" t="inlineStr"{style}><is><t xml:space="preserve">'
                f"{_xml_text(value)}</t></is></c>"
            )
        out.append("</row>")
    out.append("</sheetData>")
    if validation:
        out.append(
            '<dataValidations count="1"><dataValidation type="list" allowBlank="1" '
            f'showErrorMessage="1" sqref="{validation}">'
            '<formula1>"keep,revoke,needs info"</formula1></dataValidation></dataValidations>'
        )
    out.append("</worksheet>")
    return "".join(out)


_SML: Final = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_PKG: Final = "http://schemas.openxmlformats.org/package/2006"
_DOC_REL: Final = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_XML_HEAD: Final = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_CONTENT_TYPES: Final = (
    f'{_XML_HEAD}<Types xmlns="{_PKG}/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    f'<Override PartName="/xl/workbook.xml" ContentType="{_SML}.sheet.main+xml"/>'
    f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{_SML}.worksheet+xml"/>'
    f'<Override PartName="/xl/worksheets/sheet2.xml" ContentType="{_SML}.worksheet+xml"/>'
    f'<Override PartName="/xl/styles.xml" ContentType="{_SML}.styles+xml"/>'
    "</Types>"
)
_ROOT_RELS: Final = (
    f'{_XML_HEAD}<Relationships xmlns="{_PKG}/relationships">'
    f'<Relationship Id="rId1" Type="{_DOC_REL}/officeDocument" Target="xl/workbook.xml"/>'
    "</Relationships>"
)
_WORKBOOK: Final = (
    f'{_XML_HEAD}<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
    f'xmlns:r="{_DOC_REL}">'
    '<sheets><sheet name="Review" sheetId="1" r:id="rId1"/>'
    '<sheet name="How to fill in" sheetId="2" r:id="rId2"/></sheets></workbook>'
)
_WORKBOOK_RELS: Final = (
    f'{_XML_HEAD}<Relationships xmlns="{_PKG}/relationships">'
    f'<Relationship Id="rId1" Type="{_DOC_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
    f'<Relationship Id="rId2" Type="{_DOC_REL}/worksheet" Target="worksheets/sheet2.xml"/>'
    f'<Relationship Id="rId3" Type="{_DOC_REL}/styles" Target="styles.xml"/>'
    "</Relationships>"
)
_STYLES: Final = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
    "</styleSheet>"
)
_WIDTHS: Final = (38, 18, 26, 10, 40, 22, 11, 36, 60, 14, 40, 34)


def instructions(campaign: str, due: str) -> list[list[str]]:
    return [
        ["How to fill in this access review"],
        [f"Campaign: {campaign}. Please return it by {due}."],
        ["For each row, write keep, revoke or needs info in the Decision column."],
        ["A justification is required for every revoke, and for keep on privileged access."],
        ["Leave a row's Decision empty if you can't decide yet."],
        ["Don't edit Item ID, Reviewer, Who, Access, Type or Check: changed rows are refused."],
        ["People are shown as tokens such as user-3f9a…; the owner can tell you who they are."],
    ]


def write_xlsx(rows: Sequence[SheetRow], *, campaign: str, due: str) -> bytes:
    table = [[header for _, header in COLUMNS], *[row.cells() for row in rows]]
    decision_col = _column([key for key, _ in COLUMNS].index("decision"))
    validation = f"{decision_col}2:{decision_col}{max(len(table), 2)}"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        parts = {
            "[Content_Types].xml": _CONTENT_TYPES,
            "_rels/.rels": _ROOT_RELS,
            "xl/workbook.xml": _WORKBOOK,
            "xl/_rels/workbook.xml.rels": _WORKBOOK_RELS,
            "xl/styles.xml": _STYLES,
            "xl/worksheets/sheet1.xml": _sheet_xml(table, _WIDTHS, validation),
            "xl/worksheets/sheet2.xml": _sheet_xml(instructions(campaign, due), (100,), None),
        }
        for name, text in parts.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, text.encode("utf-8"))
    return buffer.getvalue()


def _csv_cell(value: str) -> str:
    # Spreadsheets run cells that start like a formula; quote them (CSV injection).
    return f"'{value}" if value.startswith(_CSV_DANGEROUS) else value


def write_csv(rows: Sequence[SheetRow]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([header for _, header in COLUMNS])
    for row in rows:
        writer.writerow([_csv_cell(cell) for cell in row.cells()])
    return ("﻿" + buffer.getvalue()).encode("utf-8")


def write_table_csv(table: Sequence[Sequence[str]]) -> bytes:
    """Any table as UTF-8 CSV with a BOM, formula-like cells quoted (CSV injection)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    for row in table:
        writer.writerow([_csv_cell(cell) for cell in row])
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def write_table_xlsx(
    table: Sequence[Sequence[str]],
    *,
    sheet: str,
    widths: Sequence[int],
    about: Sequence[Sequence[str]],
) -> bytes:
    """Any table as a two-sheet .xlsx: the table (bold header) and an "About" sheet."""
    workbook = (
        f'{_XML_HEAD}<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        f'xmlns:r="{_DOC_REL}">'
        f'<sheets><sheet name="{_xml_text(sheet[:31]).replace(chr(34), "&quot;")}" '
        'sheetId="1" r:id="rId1"/>'
        '<sheet name="About" sheetId="2" r:id="rId2"/></sheets></workbook>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        parts = {
            "[Content_Types].xml": _CONTENT_TYPES,
            "_rels/.rels": _ROOT_RELS,
            "xl/workbook.xml": workbook,
            "xl/_rels/workbook.xml.rels": _WORKBOOK_RELS,
            "xl/styles.xml": _STYLES,
            "xl/worksheets/sheet1.xml": _sheet_xml(table, widths, None),
            "xl/worksheets/sheet2.xml": _sheet_xml(about, (100,), None),
        }
        for name, text in parts.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, text.encode("utf-8"))
    return buffer.getvalue()


# --------------------------------------------------------------- reading


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(element: Element, name: str) -> Iterator[Element]:
    return (child for child in element if _local(child.tag) == name)


def _text(element: Element) -> str:
    return "".join(t.text or "" for t in element.iter() if _local(t.tag) == "t")


def _parse_xml(data: bytes, what: str) -> Element:
    try:
        root: Element = SafeET.fromstring(data, forbid_dtd=True)
    except (DefusedXmlException, SafeET.ParseError) as error:
        raise SheetRefused(f"The spreadsheet's {what} can't be read safely ({error}).") from None
    return root


def _open_zip(data: bytes) -> zipfile.ZipFile:
    if not data.startswith(b"PK"):
        raise SheetRefused(
            "This isn't an .xlsx file. Upload the sheet you exported, as .xlsx or .csv."
        )
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise SheetRefused("The .xlsx file is damaged and can't be opened.") from None
    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS:
        raise SheetRefused("The .xlsx file has too many parts to be a plain sheet.")
    total = sum(i.file_size for i in infos)
    if total > MAX_UNCOMPRESSED or any(
        i.compress_size and i.file_size / i.compress_size > MAX_RATIO for i in infos
    ):
        raise SheetRefused("The .xlsx file expands to more data than a sheet can hold.")
    return archive


def _member(archive: zipfile.ZipFile, name: str) -> bytes | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    with archive.open(info) as handle:
        data = handle.read(MAX_UNCOMPRESSED + 1)
    if len(data) > MAX_UNCOMPRESSED:
        raise SheetRefused("The .xlsx file expands to more data than a sheet can hold.")
    return data


def _review_sheet_path(archive: zipfile.ZipFile) -> str:
    workbook = _member(archive, "xl/workbook.xml")
    rels = _member(archive, "xl/_rels/workbook.xml.rels")
    if workbook is None or rels is None:
        raise SheetRefused("This .xlsx file has no workbook. Upload the sheet you exported.")
    sheets = [
        s
        for group in _children(_parse_xml(workbook, "workbook"), "sheets")
        for s in _children(group, "sheet")
    ]
    if not sheets:
        raise SheetRefused("This .xlsx file has no sheets.")
    chosen = next((s for s in sheets if s.get("name") == SHEET_NAME), sheets[0])
    rel_id = next((v for k, v in chosen.attrib.items() if _local(k) == "id"), None)
    for rel in _parse_xml(rels, "relationships"):
        if rel.get("Id") == rel_id:
            target = (rel.get("Target") or "").lstrip("/")
            return target if target.startswith("xl/") else f"xl/{target}"
    raise SheetRefused("The .xlsx file's sheet list is damaged.")


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    data = _member(archive, "xl/sharedStrings.xml")
    if data is None:
        return []
    return [_text(si) for si in _children(_parse_xml(data, "shared strings"), "si")]


def _col_index(ref: str | None, fallback: int) -> int:
    if not ref:
        return fallback
    match = _CELL_REF.match(ref.upper())
    if not match:
        return fallback
    index = 0
    for char in match.group(1):
        index = index * 26 + (ord(char) - 64)
    return index - 1


def _cell_value(cell: Element, shared: Sequence[str]) -> str:
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        inline = next(_children(cell, "is"), None)
        return _text(inline) if inline is not None else ""
    value = next(_children(cell, "v"), None)
    raw = (value.text or "") if value is not None else ""
    if kind == "s":
        try:
            return shared[int(raw)]
        except (ValueError, IndexError):
            return ""
    if kind == "b":
        return "TRUE" if raw == "1" else "FALSE"
    return raw


def _xlsx_table(data: bytes) -> list[list[str]]:
    archive = _open_zip(data)
    path = _review_sheet_path(archive)
    sheet = _member(archive, path)
    if sheet is None:
        raise SheetRefused("The review sheet is missing from the .xlsx file.")
    shared = _shared_strings(archive)
    root = _parse_xml(sheet, "review sheet")
    table: list[list[str]] = []
    for data_el in _children(root, "sheetData"):
        for row in _children(data_el, "row"):
            if len(table) > MAX_ROWS:
                raise SheetRefused(f"The sheet has more than {MAX_ROWS} rows.")
            cells: dict[int, str] = {}
            for position, cell in enumerate(_children(row, "c")):
                cells[_col_index(cell.get("r"), position)] = _cell_value(cell, shared)
            width = max(cells) + 1 if cells else 0
            line = [cells.get(i, "") for i in range(min(width, 64))]
            number = int(row.get("r") or len(table) + 1)
            while len(table) < number - 1:
                table.append([])
            table.append(line)
    return table


def _uncsv(value: str) -> str:
    if value.startswith("'") and value[1:].startswith(_CSV_DANGEROUS):
        return value[1:]
    return value


def _csv_table(data: bytes) -> list[list[str]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SheetRefused(
            "The CSV file isn't UTF-8. Save it as “CSV UTF-8” and try again."
        ) from None
    table: list[list[str]] = []
    try:
        for row in csv.reader(io.StringIO(text)):
            if len(table) > MAX_ROWS:
                raise SheetRefused(f"The sheet has more than {MAX_ROWS} rows.")
            table.append([_uncsv(cell) for cell in row[:64]])
    except csv.Error as error:
        raise SheetRefused(f"The CSV file can't be read: {error}.") from None
    return table


def read_table(data: bytes, filename: str, *, what: str = "sheet") -> list[list[str]]:
    """The cells of an uploaded .xlsx (its "Review" sheet, else the first) or .csv, as
    rows of strings, with the same limits and safe parsing as reviewer sheets."""
    if not data:
        raise SheetRefused("The file is empty.")
    if len(data) > MAX_SHEET_BYTES:
        raise SheetRefused(f"The file is larger than {MAX_SHEET_BYTES // (1024 * 1024)} MB.")
    lower = filename.lower()
    if lower.endswith(".xlsx"):
        return _xlsx_table(data)
    if lower.endswith(".csv"):
        return _csv_table(data)
    raise SheetRefused(f"Upload the {what} as .xlsx or .csv.")


def read_sheet(data: bytes, filename: str) -> list[ParsedRow]:
    """Rows of an uploaded sheet, by column key. Refuses anything that isn't one."""
    table = read_table(data, filename, what="reviewer sheet")
    if not table:
        raise SheetRefused("The sheet is empty.")
    header = [HEADERS.get(cell.strip().lower()) for cell in table[0]]
    missing = [h for key, h in COLUMNS if key not in header and key not in OPTIONAL]
    if missing:
        raise SheetRefused(
            "This isn't a reviewer sheet from Adjudicator: the columns "
            f"{', '.join(missing)} are missing."
        )
    rows: list[ParsedRow] = []
    for number, line in enumerate(table[1:], start=2):
        values = {key: line[i].strip() for i, key in enumerate(header) if key and i < len(line)}
        if any(values.values()):
            rows.append(ParsedRow(number, values))
    return rows


# ------------------------------------------------------------- checking


def check_rows(
    rows: Sequence[ParsedRow], key: bytes, known_items: Iterable[str]
) -> tuple[list[SheetDecision], list[str]]:
    """Decisions from a sheet, or the reasons rows are refused (row numbers included)."""
    known = set(known_items)
    seen: dict[str, int] = {}
    decisions: list[SheetDecision] = []
    problems: list[str] = []
    for row in rows:
        item = row.values.get("item", "")
        where = f"Row {row.number}"
        if not item:
            problems.append(f"{where}: the Item ID is empty.")
            continue
        expected = row_check(key, row.values)
        if not hmac.compare_digest(expected, row.values.get("check", "").lower()):
            problems.append(
                f"{where}: the row was edited (Item ID, Reviewer, Who, Access or Type) or "
                "comes from another campaign, so its check value doesn't match."
            )
            continue
        if item not in known:
            problems.append(f"{where}: this item isn't part of this campaign.")
            continue
        if item in seen:
            problems.append(f"{where}: the same item is also on row {seen[item]}.")
            continue
        seen[item] = row.number
        word = row.values.get("decision", "").strip().lower()
        if not word:
            continue
        decision = DECISION_WORDS.get(word)
        if decision is None:
            problems.append(
                f"{where}: “{row.values.get('decision', '')}” isn't a decision. "
                "Use keep, revoke or needs info."
            )
            continue
        decisions.append(
            SheetDecision(row.number, item, decision, row.values.get("justification", "").strip())
        )
    return decisions, problems
