"""Offline reviewer sheets: XLSX/CSV round trips, HMAC checks and hostile files. Pure."""

from __future__ import annotations

import io
import re
import zipfile

import pytest

from adjudicator.review_sheets import (
    COLUMNS,
    MAX_SHEET_BYTES,
    SheetRefused,
    SheetRow,
    campaign_key,
    check_rows,
    read_sheet,
    signed,
    write_csv,
    write_xlsx,
)

SECRET = bytes(range(32))
KEY = campaign_key(SECRET, "11111111-1111-4111-8111-111111111111")
OTHER_KEY = campaign_key(SECRET, "22222222-2222-4222-8222-222222222222")


def rows(key: bytes = KEY, n: int = 3) -> list[SheetRow]:
    return [
        signed(
            key,
            SheetRow(
                item=f"item-{i}",
                reviewer="IT lead",
                principal=f"user-{i:012x}",
                kind="Member",
                access="Global Administrator" if i == 0 else f'=HYPERLINK("x") group {i}',
                type="Active role" if i == 0 else "Member",
                privileged="Yes" if i == 0 else "No",
                recommendation="This account is disabled but still holds Global Administrator."
                if i == 0
                else "",
            ),
        )
        for i in range(n)
    ]


def fill(table: list[dict[str, str]], decisions: dict[int, tuple[str, str]]) -> None:
    for index, (decision, why) in decisions.items():
        table[index]["decision"] = decision
        table[index]["justification"] = why


def as_rows(parsed: list[dict[str, str]]) -> list[SheetRow]:
    return [SheetRow(**{key: row.get(key, "") for key, _ in COLUMNS}) for row in parsed]


def values(data: bytes, name: str) -> list[dict[str, str]]:
    return [dict(r.values) for r in read_sheet(data, name)]


# ----------------------------------------------------------------- round trips


@pytest.mark.parametrize("fmt", ["xlsx", "csv"])
def test_round_trip(fmt: str) -> None:
    original = rows()
    data = (
        write_xlsx(original, campaign="Q4", due="31 Oct 2026")
        if fmt == "xlsx"
        else write_csv(original)
    )
    parsed = values(data, f"sheet.{fmt}")
    assert [p["item"] for p in parsed] == ["item-0", "item-1", "item-2"]
    # Formula-looking text survives as text in both formats.
    assert parsed[1]["access"] == '=HYPERLINK("x") group 1'
    fill(parsed, {0: ("revoke", "Left in June."), 1: ("Needs info", ""), 2: ("KEEP", "")})
    back = (
        write_xlsx(as_rows(parsed), campaign="Q4", due="x")
        if fmt == "xlsx"
        else write_csv(as_rows(parsed))
    )
    decisions, problems = check_rows(
        read_sheet(back, f"filled.{fmt}"), KEY, {"item-0", "item-1", "item-2"}
    )
    assert problems == []
    assert [(d.item_id, d.decision, d.justification) for d in decisions] == [
        ("item-0", "revoke", "Left in June."),
        ("item-1", "needs_info", ""),
        ("item-2", "keep", ""),
    ]
    assert [d.number for d in decisions] == [2, 3, 4]


def test_csv_guards_against_formula_injection() -> None:
    text = write_csv(rows()).decode("utf-8-sig")
    assert "'=HYPERLINK" in text
    assert text.splitlines()[0].startswith("Item ID,Reviewer,Who")


def test_xlsx_has_a_decision_dropdown_and_instructions() -> None:
    data = write_xlsx(rows(), campaign="Q4 review", due="31 Oct 2026")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
        help_sheet = archive.read("xl/worksheets/sheet2.xml").decode()
    assert '<formula1>"keep,revoke,needs info"</formula1>' in sheet
    assert 'sqref="J2:J4"' in sheet
    assert "Campaign: Q4 review. Please return it by 31 Oct 2026." in help_sheet
    assert "<f>" not in sheet  # no formulas, ever


def test_an_excel_resave_with_shared_strings_is_read() -> None:
    """Excel rewrites inline strings into sharedStrings.xml; the reader handles both."""
    original = rows(n=2)
    table = [[h for _, h in COLUMNS], *[r.cells() for r in original]]
    keys = [key for key, _ in COLUMNS]
    table[1][keys.index("decision")] = "revoke"
    table[1][keys.index("justification")] = "Left in June."
    strings: list[str] = []
    cells = []
    for r, line in enumerate(table, start=1):
        out = []
        for c, value in enumerate(line):
            if value == "":
                continue
            strings.append(value)
            out.append(f'<c r="{chr(65 + c)}{r}" t="s"><v>{len(strings) - 1}</v></c>')
        cells.append(f'<row r="{r}">{"".join(out)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    sst = "".join(f"<si><r><t>{s[:3]}</t></r><r><t>{s[3:]}</t></r></si>" for s in strings)
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(write_xlsx(original, campaign="Q4", due="x"))) as src,
        zipfile.ZipFile(buffer, "w") as dst,
    ):
        for info in src.infolist():
            data = src.read(info)
            if info.filename == "xl/worksheets/sheet1.xml":
                body = f"<sheetData>{''.join(cells)}</sheetData>"
                data = f'<?xml version="1.0"?><worksheet {ns}>{body}</worksheet>'.encode()
            dst.writestr(info.filename, data)
        dst.writestr("xl/sharedStrings.xml", f"<sst {ns}>{sst}</sst>")
    decisions, problems = check_rows(
        read_sheet(buffer.getvalue(), "resaved.xlsx"), KEY, {"item-0", "item-1"}
    )
    assert problems == []
    assert [(d.item_id, d.decision) for d in decisions] == [("item-0", "revoke")]


# --------------------------------------------------------------- tampering


def test_an_edited_row_is_refused_by_number() -> None:
    parsed = values(write_csv(rows()), "s.csv")
    parsed[1]["access"] = "Global Administrator"  # someone upgrades their own access
    parsed[1]["decision"] = "keep"
    decisions, problems = check_rows(
        read_sheet(write_csv(as_rows(parsed)), "s.csv"), KEY, {"item-0", "item-1", "item-2"}
    )
    assert decisions == []
    assert problems == [
        "Row 3: the row was edited (Item ID, Reviewer, Who, Access or Type) or comes from "
        "another campaign, so its check value doesn't match."
    ]


def test_a_row_from_another_campaign_is_refused() -> None:
    foreign = rows(key=OTHER_KEY, n=1)
    decisions, problems = check_rows(read_sheet(write_csv(foreign), "s.csv"), KEY, {"item-0"})
    assert decisions == [] and len(problems) == 1 and "another campaign" in problems[0]


def test_unknown_items_duplicates_and_bad_decisions() -> None:
    parsed = values(write_csv(rows()), "s.csv")
    fill(parsed, {0: ("maybe", ""), 1: ("keep", "")})
    doubled = [*parsed, dict(parsed[1])]
    decisions, problems = check_rows(
        read_sheet(write_csv(as_rows(doubled)), "s.csv"), KEY, {"item-0", "item-1"}
    )
    assert [d.item_id for d in decisions] == ["item-1"]
    assert problems == [
        "Row 2: “maybe” isn't a decision. Use keep, revoke or needs info.",
        "Row 4: this item isn't part of this campaign.",
        "Row 5: the same item is also on row 3.",
    ]


def test_a_blank_decision_is_left_undecided() -> None:
    decisions, problems = check_rows(
        read_sheet(write_csv(rows()), "s.csv"), KEY, {"item-0", "item-1", "item-2"}
    )
    assert decisions == [] and problems == []


# ----------------------------------------------------------- hostile files


def _xlsx_with(sheet_xml: bytes) -> bytes:
    buffer = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(write_xlsx(rows(), campaign="Q4", due="x"))) as src,
        zipfile.ZipFile(buffer, "w") as dst,
    ):
        for info in src.infolist():
            data = sheet_xml if info.filename == "xl/worksheets/sheet1.xml" else src.read(info)
            dst.writestr(info.filename, data)
    return buffer.getvalue()


def test_xml_entities_are_refused() -> None:
    bomb = (
        b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">'
        b'<!ENTITY lol2 "&lol;&lol;&lol;">]>'
        b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        b'<row r="1"><c r="A1" t="inlineStr"><is><t>&lol2;</t></is></c></row>'
        b"</sheetData></worksheet>"
    )
    with pytest.raises(SheetRefused, match="can't be read safely"):
        read_sheet(_xlsx_with(bomb), "bomb.xlsx")
    external = (
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        b'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>'
    )
    with pytest.raises(SheetRefused, match="can't be read safely"):
        read_sheet(_xlsx_with(external), "xxe.xlsx")


def test_a_zip_bomb_is_refused() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/worksheets/sheet1.xml", b"\0" * (30 * 1024 * 1024))
    with pytest.raises(SheetRefused, match="expands to more data"):
        read_sheet(buffer.getvalue(), "bomb.xlsx")


@pytest.mark.parametrize(
    ("data", "name", "message"),
    [
        (b"", "x.xlsx", "The file is empty."),
        (b"x" * (MAX_SHEET_BYTES + 1), "x.xlsx", "larger than 5 MB"),
        (b"%PDF-1.7", "x.pdf", "as .xlsx or .csv"),
        (b"not a zip", "x.xlsx", "isn't an .xlsx file"),
        (b"PK\x03\x04broken", "x.xlsx", "damaged"),
        (b"Name,Email\nA,B\n", "x.csv", "columns Item ID, Reviewer"),
        (b"Item ID\xff\xfe", "x.csv", "isn't UTF-8"),
    ],
    ids=["empty", "too-large", "pdf", "not-zip", "broken-zip", "foreign-csv", "not-utf8"],
)
def test_wrong_files_are_refused_with_a_reason(data: bytes, name: str, message: str) -> None:
    with pytest.raises(SheetRefused, match=re.escape(message)):
        read_sheet(data, name)


def test_a_workbook_without_sheets_is_refused() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
    with pytest.raises(SheetRefused, match="no workbook"):
        read_sheet(buffer.getvalue(), "empty.xlsx")
