"""Table writers for clock project exports."""

from __future__ import annotations

import csv
import html
import zipfile
from pathlib import Path

from clock_tool.core.design import ClockDesign, clock_row_to_dict
from clock_tool.core.graph_builder import REQUIRED_HEADERS


# The define_clk_field column leads the table. A non-empty value marks the row
# as a comment that is shown/exported but excluded from diagram generation.
# node_type carries the user-defined mux chain role (mux_start / mux /
# mux_internal / mux_end); it is trailing and never influences the diagram.
DEFINE_CLK_COLUMN = "define_clk_field"
NODE_TYPE_COLUMN = "node_type"
TABLE_HEADERS = [DEFINE_CLK_COLUMN, *REQUIRED_HEADERS, "occ", NODE_TYPE_COLUMN]

# STA format: leading define_clk_field column, the trailing attribute + occ +
# node_type columns dropped, and a trailing blank "USER_GROUP" column.
# REQUIRED_HEADERS ends with "attribute", so slicing it off plus skipping occ /
# node_type leaves clk_name..master_clock.
USER_GROUP_COLUMN = "USER_GROUP"
STA_HEADERS = [DEFINE_CLK_COLUMN, *REQUIRED_HEADERS[:-1], USER_GROUP_COLUMN]

NODE_TYPES = ("mux_start", "mux", "mux_internal", "mux_end")


def export_headers(sta: bool) -> list[str]:
    return STA_HEADERS if sta else TABLE_HEADERS


def export_row_values(row, headers: list[str]) -> list[str]:
    # clock_row_to_dict has no "define_clk_field"/"USER_GROUP" key, so they
    # render blank. Columns absent from `headers` (e.g. node_type in STA) drop.
    data = clock_row_to_dict(row)
    return [data.get(header, "") for header in headers]


def sta_row_dicts(clocks) -> list[dict[str, str]]:
    """Flatten mux chains into STA rows.

    Rows whose node_type is "mux" are dropped; every remaining row that has a
    master re-points it past any skipped mux clocks, landing on the nearest
    upstream non-mux clock (a mux_internal or, ultimately, the mux_start). PLL
    rows keep no upstream master.
    """
    by_name = {row.clk_name: row for row in clocks}

    def node_type(row) -> str:
        return (row.node_type or "").strip().lower()

    def resolve_master(row):
        current = by_name.get(row.master_clock)
        while current is not None and node_type(current) == "mux":
            current = by_name.get(current.master_clock)
        return current

    dicts: list[dict[str, str]] = []
    for row in clocks:
        if node_type(row) == "mux":
            continue
        data = clock_row_to_dict(row)
        if row.master_clock:
            master = resolve_master(row)
            if master is not None:
                data["master_clock"] = master.clk_name
                data["master_source"] = master.clock_source
        if (row.attribute or "").lower() == "pll":
            data["master_clock"] = ""
            data["master_source"] = ""
        dicts.append(data)
    return dicts


def write_table(path: Path, design: ClockDesign, sta: bool = False) -> None:
    suffix = path.suffix.lower()
    if suffix in {".csv", ".tsv"}:
        write_csv(path, design, delimiter="\t" if suffix == ".tsv" else ",", sta=sta)
        return
    if suffix in {".xlsx", ".xlsm"}:
        write_xlsx(path, design, sta=sta)
        return
    raise SystemExit(f"Unsupported table output format: {path.suffix}")


def export_value_rows(design: ClockDesign, headers: list[str], sta: bool) -> list[list[str]]:
    if sta:
        return [[data.get(header, "") for header in headers] for data in sta_row_dicts(design.clocks)]
    return [export_row_values(row, headers) for row in design.clocks]


def write_csv(path: Path, design: ClockDesign, delimiter: str = ",", sta: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = export_headers(sta)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=delimiter)
        writer.writerow(headers)
        for values in export_value_rows(design, headers, sta):
            writer.writerow(values)


def write_xlsx(path: Path, design: ClockDesign, sta: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    headers = export_headers(sta)
    rows = [headers, *export_value_rows(design, headers, sta)]
    sheet_xml = build_sheet_xml(rows)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", CONTENT_TYPES)
        archive.writestr("_rels/.rels", ROOT_RELS)
        archive.writestr("xl/workbook.xml", WORKBOOK)
        archive.writestr("xl/_rels/workbook.xml.rels", WORKBOOK_RELS)
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)


def build_sheet_xml(rows: list[list[str]]) -> str:
    xml_rows = []
    for row_index, values in enumerate(rows, start=1):
        cells = []
        for column_index, value in enumerate(values, start=1):
            ref = f"{column_name(column_index)}{row_index}"
            cells.append(
                f'<c r="{ref}" t="inlineStr"><is><t>{html.escape(str(value))}</t></is></c>'
            )
        xml_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(xml_rows)}</sheetData>'
        "</worksheet>"
    )


def column_name(index: int) -> str:
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(ord("A") + remainder) + name
    return name


CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

WORKBOOK = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="clocks" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>"""

WORKBOOK_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>"""
