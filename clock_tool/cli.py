"""Command line entry points for clock table/project conversions."""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from clock_tool.core.design import build_design
from clock_tool.core.graph_builder import build_graph, main as legacy_main, read_rows
from clock_tool.io.drawio_writer import write_drawio
from clock_tool.io.drawio_reader import read_drawio_project
from clock_tool.io.pdf_writer import write_pdf
from clock_tool.io.project_json import read_project, write_project
from clock_tool.io.table_writer import write_table


COMMANDS = {
    "table-to-project",
    "project-to-table",
    "project-to-drawio",
    "table-to-drawio",
    "project-to-pdf",
    "table-to-pdf",
    "drawio-to-project",
    "drawio-to-table",
    "validate",
}


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or (argv[0] not in COMMANDS and argv[0] not in {"-h", "--help"}):
        legacy_main()
        return

    parser = argparse.ArgumentParser(description="Clock table/project conversion tool.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    table_to_project = subparsers.add_parser("table-to-project", help="Import CSV/XLSX into .clockproj.json")
    table_to_project.add_argument("input", type=Path)
    table_to_project.add_argument("-o", "--output", type=Path, required=True)
    table_to_project.add_argument("--top-module")

    project_to_table = subparsers.add_parser("project-to-table", help="Export .clockproj.json to CSV/XLSX")
    project_to_table.add_argument("input", type=Path)
    project_to_table.add_argument("-o", "--output", type=Path, required=True)

    project_to_drawio = subparsers.add_parser("project-to-drawio", help="Export .clockproj.json to draw.io")
    project_to_drawio.add_argument("input", type=Path)
    project_to_drawio.add_argument("-o", "--output", type=Path, required=True)
    project_to_drawio.add_argument("--top-module")

    table_to_drawio = subparsers.add_parser("table-to-drawio", help="Import table and export draw.io")
    table_to_drawio.add_argument("input", type=Path)
    table_to_drawio.add_argument("-o", "--output", type=Path, required=True)
    table_to_drawio.add_argument("--top-module")

    project_to_pdf = subparsers.add_parser("project-to-pdf", help="Export .clockproj.json to PDF")
    project_to_pdf.add_argument("input", type=Path)
    project_to_pdf.add_argument("-o", "--output", type=Path, required=True)
    project_to_pdf.add_argument("--top-module")

    table_to_pdf = subparsers.add_parser("table-to-pdf", help="Import table and export PDF")
    table_to_pdf.add_argument("input", type=Path)
    table_to_pdf.add_argument("-o", "--output", type=Path, required=True)
    table_to_pdf.add_argument("--top-module")

    drawio_to_project = subparsers.add_parser("drawio-to-project", help="Extract .clockproj.json from generated draw.io metadata")
    drawio_to_project.add_argument("input", type=Path)
    drawio_to_project.add_argument("-o", "--output", type=Path, required=True)

    drawio_to_table = subparsers.add_parser("drawio-to-table", help="Extract a clock table from generated draw.io metadata")
    drawio_to_table.add_argument("input", type=Path)
    drawio_to_table.add_argument("-o", "--output", type=Path, required=True)

    validate = subparsers.add_parser("validate", help="Validate a table or .clockproj.json")
    validate.add_argument("input", type=Path)

    args = parser.parse_args(argv)
    if args.command == "table-to-project":
        run_table_to_project(args.input, args.output, args.top_module)
    elif args.command == "project-to-table":
        run_project_to_table(args.input, args.output)
    elif args.command == "project-to-drawio":
        run_project_to_drawio(args.input, args.output, args.top_module)
    elif args.command == "table-to-drawio":
        run_table_to_drawio(args.input, args.output, args.top_module)
    elif args.command == "project-to-pdf":
        run_project_to_pdf(args.input, args.output, args.top_module)
    elif args.command == "table-to-pdf":
        run_table_to_pdf(args.input, args.output, args.top_module)
    elif args.command == "drawio-to-project":
        run_drawio_to_project(args.input, args.output)
    elif args.command == "drawio-to-table":
        run_drawio_to_table(args.input, args.output)
    elif args.command == "validate":
        run_validate(args.input)


def run_table_to_project(input_path: Path, output_path: Path, top_module: str | None) -> None:
    rows = read_rows(input_path)
    design = build_design(rows, top_module)
    write_project(output_path, design)
    print(f"Read {len(design.clocks)} clocks.")
    print(f"Top module: {design.top_module}")
    print(f"Project written to: {output_path.resolve()}")


def run_project_to_table(input_path: Path, output_path: Path) -> None:
    design = read_project(input_path)
    write_table(output_path, design)
    print(f"Read {len(design.clocks)} clocks from project.")
    print(f"Table written to: {output_path.resolve()}")


def run_project_to_drawio(input_path: Path, output_path: Path, top_module: str | None) -> None:
    design = read_project(input_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_drawio(output_path, design.clocks, top_module or design.top_module, settings=design.settings)
    ET.parse(output_path)
    print(f"Read {len(design.clocks)} clocks from project.")
    print(f"Top module: {top_module or design.top_module}")
    print(f"Draw.io file written to: {output_path.resolve()}")


def run_table_to_drawio(input_path: Path, output_path: Path, top_module: str | None) -> None:
    rows = read_rows(input_path)
    design = build_design(rows, top_module)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_drawio(output_path, design.clocks, design.top_module)
    ET.parse(output_path)
    print(f"Read {len(design.clocks)} clocks.")
    print(f"Top module: {design.top_module}")
    print(f"Draw.io file written to: {output_path.resolve()}")


def run_project_to_pdf(input_path: Path, output_path: Path, top_module: str | None) -> None:
    design = read_project(input_path)
    if top_module and top_module != design.top_module:
        design = build_design(design.clocks, top_module)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_pdf(output_path, design)
    print(f"Read {len(design.clocks)} clocks from project.")
    print(f"Top module: {design.top_module}")
    print(f"PDF file written to: {output_path.resolve()}")


def run_table_to_pdf(input_path: Path, output_path: Path, top_module: str | None) -> None:
    rows = read_rows(input_path)
    design = build_design(rows, top_module)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_pdf(output_path, design)
    print(f"Read {len(design.clocks)} clocks.")
    print(f"Top module: {design.top_module}")
    print(f"PDF file written to: {output_path.resolve()}")


def run_drawio_to_project(input_path: Path, output_path: Path) -> None:
    design = read_drawio_project(input_path)
    write_project(output_path, design)
    print(f"Read {len(design.clocks)} clocks from draw.io metadata.")
    print(f"Top module: {design.top_module}")
    print(f"Project written to: {output_path.resolve()}")


def run_drawio_to_table(input_path: Path, output_path: Path) -> None:
    design = read_drawio_project(input_path)
    write_table(output_path, design)
    print(f"Read {len(design.clocks)} clocks from draw.io metadata.")
    print(f"Table written to: {output_path.resolve()}")


def run_validate(input_path: Path) -> None:
    if input_path.suffix.lower() == ".json" or input_path.name.endswith(".clockproj.json"):
        design = read_project(input_path)
        rows = design.clocks
        source = "project"
    else:
        rows = read_rows(input_path)
        source = "table"
    by_name, edges = build_graph(rows)
    print(f"Valid {source}: {len(by_name)} clocks, {len(edges)} edges.")


if __name__ == "__main__":
    main()
