#!/usr/bin/env python3
"""Generate clock tree diagrams from an Excel or CSV clock table."""

from __future__ import annotations

import argparse
import csv
import html
import json
import math
import re
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable


REQUIRED_HEADERS = [
    "clk_name",
    "nod_period",
    "od_period",
    "wave",
    "clock_source",
    "master_source",
    "master_clock",
    "attribute",
]


ATTRIBUTE_COLORS = {
    "input": ("#dbeafe", "#1d4ed8"),
    "pll": ("#fef3c7", "#b45309"),
    "internal": ("#dcfce7", "#15803d"),
    "generated": ("#e0e7ff", "#4338ca"),
}

HIERARCHY_FILLS = [
    "#eef2ff",
    "#ecfeff",
    "#f0fdf4",
    "#fff7ed",
    "#fdf2f8",
    "#f5f3ff",
]
HIERARCHY_STROKES = [
    "#6366f1",
    "#0891b2",
    "#16a34a",
    "#ea580c",
    "#db2777",
    "#7c3aed",
]
PLL_FILL = "#fef3c7"
PLL_STROKE = "#b45309"
MUX_FILL = "#ede9fe"
MUX_STROKE = "#7c3aed"
NET_PALETTE = [
    "#2563eb",
    "#dc2626",
    "#16a34a",
    "#9333ea",
    "#ea580c",
    "#0891b2",
    "#be123c",
    "#4f46e5",
    "#0f766e",
    "#a16207",
]


@dataclass(frozen=True)
class ClockRow:
    clk_name: str
    nod_period: str
    od_period: str
    wave: str
    clock_source: str
    master_source: str
    master_clock: str
    attribute: str
    occ: str = "N"
    define_clk_field: str = ""
    node_type: str = ""

    @property
    def is_comment(self) -> bool:
        """A non-empty define_clk_field marks the row as a comment/annotation
        that is shown and exported but excluded from diagram generation."""
        return bool((self.define_clk_field or "").strip())

    @property
    def div_label(self) -> str:
        match = re.search(r"-div\s+([0-9]+(?:\.[0-9]+)?)", self.wave or "")
        if match:
            return f"div {match.group(1)}"
        return ""

    @property
    def period_label(self) -> str:
        parts = []
        if self.nod_period:
            parts.append(f"NOD {self.nod_period}")
        if self.od_period and self.od_period != self.nod_period:
            parts.append(f"OD {self.od_period}")
        elif self.od_period:
            parts.append(f"OD {self.od_period}")
        return " / ".join(parts)

    @property
    def has_occ(self) -> bool:
        return self.occ.lower() in {"1", "y", "yes", "true", "occ"}

    @property
    def has_div(self) -> bool:
        return bool(self.div_label)


@dataclass
class HierNode:
    name: str
    path: tuple[str, ...]
    children: dict[str, "HierNode"] = field(default_factory=dict)
    input_pins: set[str] = field(default_factory=set)
    output_pins: set[str] = field(default_factory=set)
    width: float = 0
    height: float = 0
    x: float = 0
    y: float = 0
    is_pll: bool = False
    is_occ: bool = False
    is_div: bool = False
    is_signal: bool = False
    is_mux: bool = False
    signal_names: list[str] = field(default_factory=list)
    display_label: str = ""
    input_pin_ys: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class PhysicalEdge:
    start: str
    end: str
    label: str
    label_key: str
    color_key: str
    kind: str


def clean(value: object) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.endswith(".0") and re.fullmatch(r"-?\d+\.0", text):
        return text[:-2]
    return text


def normalize_header(value: object) -> str:
    return clean(value).lower()


def normalize_occ(value: object) -> str:
    text = clean(value)
    if not text:
        return "N"
    lower = text.lower()
    if lower in {"1", "y", "yes", "true", "occ"}:
        return "Y"
    if lower in {"0", "n", "no", "false"}:
        return "N"
    return text


def read_csv(path: Path) -> list[ClockRow]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        return rows_from_dicts(reader)


def read_xlsx(path: Path) -> list[ClockRow]:
    with zipfile.ZipFile(path) as archive:
        shared_strings = read_shared_strings(archive)
        sheet_path = first_sheet_path(archive)
        root = ET.fromstring(archive.read(sheet_path))

    rows: list[list[str]] = []
    for row_elem in root.findall(".//{*}sheetData/{*}row"):
        values: dict[int, str] = {}
        for cell in row_elem.findall("{*}c"):
            ref = cell.attrib.get("r", "")
            column_index = column_index_from_ref(ref)
            values[column_index] = read_cell_value(cell, shared_strings)
        if values:
            max_col = max(values)
            rows.append([values.get(index, "") for index in range(max_col + 1)])

    if not rows:
        return []

    headers = [normalize_header(value) for value in rows[0]]
    dict_rows = []
    for row_values in rows[1:]:
        row = {headers[index]: clean(value) for index, value in enumerate(row_values)}
        if any(row.values()):
            dict_rows.append(row)
    return rows_from_dicts(dict_rows)


def read_shared_strings(archive: zipfile.ZipFile) -> list[str]:
    try:
        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    except KeyError:
        return []

    strings = []
    for item in root.findall("{*}si"):
        text_parts = [text.text or "" for text in item.findall(".//{*}t")]
        strings.append("".join(text_parts))
    return strings


def first_sheet_path(archive: zipfile.ZipFile) -> str:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    first_sheet = workbook.find(".//{*}sheet")
    if first_sheet is None:
        raise SystemExit("No worksheet found in workbook.")

    rel_id = first_sheet.attrib.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
    for rel in rels.findall("{*}Relationship"):
        if rel.attrib.get("Id") == rel_id:
            target = rel.attrib["Target"].lstrip("/")
            if not target.startswith("xl/"):
                target = f"xl/{target}"
            return target
    raise SystemExit("Could not resolve the first worksheet path.")


def column_index_from_ref(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref.upper())
    if not letters:
        return 0
    index = 0
    for char in letters.group(0):
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def read_cell_value(cell: ET.Element, shared_strings: list[str]) -> str:
    cell_type = cell.attrib.get("t", "")
    if cell_type == "inlineStr":
        return "".join(text.text or "" for text in cell.findall(".//{*}t"))

    value_elem = cell.find("{*}v")
    if value_elem is None or value_elem.text is None:
        return ""

    value = value_elem.text
    if cell_type == "s":
        return shared_strings[int(value)] if value else ""
    if cell_type == "b":
        return "TRUE" if value == "1" else "FALSE"
    return value


def rows_from_dicts(dict_rows: Iterable[dict[str, object]]) -> list[ClockRow]:
    rows: list[ClockRow] = []
    missing = set(REQUIRED_HEADERS)
    normalized_rows = []

    for raw_row in dict_rows:
        row = {normalize_header(key): clean(value) for key, value in raw_row.items()}
        normalized_rows.append(row)
        missing &= set(REQUIRED_HEADERS) - set(row.keys())

    if missing:
        raise SystemExit(f"Missing required column(s): {', '.join(sorted(missing))}")

    for row in normalized_rows:
        # Keep rows that have a clock name, or comment rows marked via
        # define_clk_field even if they have no clk_name.
        if not row.get("clk_name") and not row.get("define_clk_field"):
            continue
        rows.append(
            ClockRow(
                clk_name=row.get("clk_name", ""),
                nod_period=row.get("nod_period", ""),
                od_period=row.get("od_period", ""),
                wave=row.get("wave", ""),
                clock_source=row.get("clock_source", ""),
                master_source=row.get("master_source", ""),
                master_clock=row.get("master_clock", ""),
                attribute=row.get("attribute", ""),
                occ=normalize_occ(row.get("occ")),
                define_clk_field=row.get("define_clk_field", ""),
                node_type=row.get("node_type", ""),
            )
        )
    return rows


def read_rows(path: Path) -> list[ClockRow]:
    suffix = path.suffix.lower()
    if suffix in {".xlsx", ".xlsm"}:
        return read_xlsx(path)
    if suffix in {".csv", ".tsv"}:
        return read_csv(path)
    raise SystemExit(f"Unsupported input format: {path.suffix}")


def build_graph(rows: list[ClockRow]) -> tuple[dict[str, ClockRow], list[tuple[str, str]]]:
    by_name = {}
    for row in rows:
        if row.clk_name in by_name:
            raise SystemExit(f"Duplicate clk_name found: {row.clk_name}")
        by_name[row.clk_name] = row

    edges = []
    for row in rows:
        if row.master_clock and row.master_clock in by_name:
            edges.append((row.master_clock, row.clk_name))
    return by_name, edges


def mermaid_id(name: str) -> str:
    return "clk_" + re.sub(r"[^0-9A-Za-z_]", "_", name)


def compact_path(path: str, max_chars: int = 48) -> str:
    if len(path) <= max_chars:
        return path
    parts = [part for part in path.split("/") if part]
    if len(parts) <= 2:
        return "..." + path[-(max_chars - 3) :]
    compact = f"{parts[0]}/.../{parts[-2]}/{parts[-1]}"
    if len(compact) <= max_chars:
        return compact
    return "..." + path[-(max_chars - 3) :]


def wrap_path(path: str, max_chars: int = 34, max_lines: int = 3) -> list[str]:
    if not path:
        return []
    parts = path.split("/")
    lines: list[str] = []
    current = ""
    for part in parts:
        candidate = part if not current else f"{current}/{part}"
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            lines.append(current)
        current = part
    if current:
        lines.append(current)

    if len(lines) <= max_lines:
        return lines
    kept = lines[: max_lines - 1]
    kept.append(".../" + lines[-1])
    return kept


def write_mermaid(path: Path, by_name: dict[str, ClockRow], edges: list[tuple[str, str]]) -> None:
    lines = ["```mermaid", "flowchart LR"]
    for name, row in by_name.items():
        source = compact_path(row.clock_source)
        label_parts = [name, row.attribute or "clock", row.period_label]
        if source:
            label_parts.append(source)
        label = "<br/>".join(label_parts)
        lines.append(f'  {mermaid_id(name)}["{label}"]')

    for parent, child in edges:
        child_row = by_name[child]
        edge_label = child_row.div_label
        if edge_label:
            lines.append(f"  {mermaid_id(parent)} -->|{edge_label}| {mermaid_id(child)}")
        else:
            lines.append(f"  {mermaid_id(parent)} --> {mermaid_id(child)}")

    for name, row in by_name.items():
        attr = (row.attribute or "generated").lower()
        _, stroke = ATTRIBUTE_COLORS.get(attr, ("#f3f4f6", "#4b5563"))
        fill, _ = ATTRIBUTE_COLORS.get(attr, ("#f3f4f6", "#4b5563"))
        lines.append(f"  style {mermaid_id(name)} fill:{fill},stroke:{stroke},stroke-width:2px")

    lines.append("```")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def dot_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def write_dot(path: Path, by_name: dict[str, ClockRow], edges: list[tuple[str, str]]) -> None:
    lines = [
        "digraph clock_tree {",
        '  graph [rankdir=LR, bgcolor="white", pad="0.3", nodesep="0.6", ranksep="0.9"];',
        '  node [shape=box, style="rounded,filled", fontname="Arial", fontsize=10];',
        '  edge [fontname="Arial", fontsize=9, color="#475569"];',
    ]
    for name, row in by_name.items():
        attr = (row.attribute or "generated").lower()
        fill, stroke = ATTRIBUTE_COLORS.get(attr, ("#f3f4f6", "#4b5563"))
        label_parts = [name, row.attribute or "clock", row.period_label]
        if row.clock_source:
            label_parts.append(f"src: {compact_path(row.clock_source)}")
        label = "\\n".join(label_parts)
        tooltip = f"clock_source: {row.clock_source}\\nmaster_source: {row.master_source}"
        lines.append(
            f'  "{dot_escape(name)}" [label="{dot_escape(label)}", '
            f'fillcolor="{fill}", color="{stroke}", tooltip="{dot_escape(tooltip)}"];'
        )
    for parent, child in edges:
        label = by_name[child].div_label
        if label:
            lines.append(f'  "{dot_escape(parent)}" -> "{dot_escape(child)}" [label="{label}"];')
        else:
            lines.append(f'  "{dot_escape(parent)}" -> "{dot_escape(child)}";')
    lines.append("}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def compute_levels(by_name: dict[str, ClockRow], edges: list[tuple[str, str]]) -> dict[str, int]:
    children = defaultdict(list)
    indegree = {name: 0 for name in by_name}
    for parent, child in edges:
        children[parent].append(child)
        indegree[child] += 1

    roots = [name for name, degree in indegree.items() if degree == 0]
    levels = {name: 0 for name in roots}
    queue = deque(roots)
    while queue:
        node = queue.popleft()
        for child in children[node]:
            levels[child] = max(levels.get(child, 0), levels[node] + 1)
            queue.append(child)

    for name in by_name:
        levels.setdefault(name, 0)
    return levels


def split_point_path(path: str) -> tuple[tuple[str, ...], str]:
    parts = [part for part in path.split("/") if part]
    if not parts:
        return (("__external__",), "")
    if len(parts) == 1:
        return (("__external__",), parts[0])

    return (tuple(parts[:-1]), parts[-1])


def point_key(path: str) -> str:
    modules, pin = split_point_path(path)
    return "/".join(modules + ((pin,) if pin else ()))


def generated_chain_parent(modules: tuple[str, ...]) -> tuple[str, ...]:
    if len(modules) <= 3:
        return modules[:-1] or modules
    return modules[:-2]


def occ_module_path(row: ClockRow) -> tuple[str, ...]:
    modules, _ = split_point_path(row.clock_source)
    source_key = "_".join(part for part in (div_module_path(row) if row.has_div else modules) if part)
    occ_name = "occ_" + re.sub(r"[^0-9A-Za-z_]+", "_", source_key).strip("_")[-48:]
    return generated_chain_parent(modules) + (occ_name,)


def div_module_path(row: ClockRow) -> tuple[str, ...]:
    modules, _ = split_point_path(row.clock_source)
    div_name = row.div_label.replace(" ", "_") or "div"
    source_key = "_".join(point_key(row.clock_source).split("/"))
    div_name = f"{div_name}_{re.sub(r'[^0-9A-Za-z_]+', '_', source_key).strip('_')[-48:]}"
    return generated_chain_parent(modules) + (div_name,)


def signal_module_path(row: ClockRow) -> tuple[str, ...]:
    modules, _ = split_point_path(row.clock_source)
    signal_name = "sig_" + re.sub(r"[^0-9A-Za-z_]+", "_", pre_signal_output_key(row)).strip("_")[-64:]
    return generated_chain_parent(modules) + (signal_name,)


def div_input_key(row: ClockRow) -> str:
    return "/".join(div_module_path(row) + ("IN",))


def div_output_key(row: ClockRow) -> str:
    return "/".join(div_module_path(row) + ("OUT",))


def occ_input_key(row: ClockRow) -> str:
    return "/".join(occ_module_path(row) + ("IN",))


def occ_output_key(row: ClockRow) -> str:
    return "/".join(occ_module_path(row) + ("OUT",))


def signal_input_key(row: ClockRow) -> str:
    return "/".join(signal_module_path(row) + ("IN",))


def signal_output_key(row: ClockRow) -> str:
    return "/".join(signal_module_path(row) + ("OUT",))


def pre_signal_output_key(row: ClockRow) -> str:
    if row.has_occ:
        return occ_output_key(row)
    if row.has_div:
        return div_output_key(row)
    return point_key(row.clock_source)


def effective_output_key(row: ClockRow) -> str:
    return signal_output_key(row)


def inferred_input_point(output_path: str) -> str:
    modules, _ = split_point_path(output_path)
    return "/".join(modules + ("IN",))


def row_mux_module(row: "ClockRow") -> tuple[str, ...] | None:
    """Module drawn as a mux for this row, or None.

    A ``mux`` clock is produced at the mux, so its clock_source is the mux.
    A ``mux_end`` clock is the endpoint downstream of the last mux -- its own
    clock_source is not a mux; the mux sits at its master_source instead.
    ``mux_start`` / ``mux_internal`` are not mux modules.
    """
    node_type = (row.node_type or "").strip().lower()
    if node_type == "mux":
        return split_point_path(row.clock_source)[0]
    if node_type == "mux_end" and row.master_source:
        return split_point_path(row.master_source)[0]
    return None


def mux_module_paths(rows: Iterable["ClockRow"]) -> set[tuple[str, ...]]:
    paths: set[tuple[str, ...]] = set()
    for row in rows:
        path = row_mux_module(row)
        if path is not None:
            paths.add(path)
    return paths


def mark_mux_nodes(root: HierNode, rows: Iterable["ClockRow"]) -> None:
    for path in mux_module_paths(rows):
        node = find_hier_node(root, path)
        if node is not None:
            node.is_mux = True


def net_start_key(row: "ClockRow", by_name: dict[str, "ClockRow"]) -> str:
    master_row = by_name.get(row.master_clock)
    return effective_output_key(master_row) if master_row else point_key(row.master_source)


def assign_input_pins(
    rows: Iterable["ClockRow"], by_name: dict[str, "ClockRow"]
) -> dict[tuple[str, ...], dict[str, str]]:
    """Map each destination module's incoming sources to input pin names.

    A module fed by a single source keeps the plain ``IN`` pin. A module fed by
    several distinct sources gets ``IN0``, ``IN1`` ... one per source, so the
    nets land on separate connection points spread along the module edge instead
    of merging into one.
    """
    module_sources: dict[tuple[str, ...], list[str]] = {}
    for row in rows:
        if not row.master_source:
            continue
        dest, _ = split_point_path(row.clock_source)
        start_key = net_start_key(row, by_name)
        sources = module_sources.setdefault(dest, [])
        if start_key not in sources:
            sources.append(start_key)
    assignments: dict[tuple[str, ...], dict[str, str]] = {}
    for dest, sources in module_sources.items():
        ordered = sorted(sources)
        if len(ordered) == 1:
            assignments[dest] = {ordered[0]: "IN"}
        else:
            assignments[dest] = {key: f"IN{index}" for index, key in enumerate(ordered)}
    return assignments


def row_input_point(
    row: "ClockRow",
    by_name: dict[str, "ClockRow"],
    assignments: dict[tuple[str, ...], dict[str, str]],
) -> str:
    dest, _ = split_point_path(row.clock_source)
    pin = assignments.get(dest, {}).get(net_start_key(row, by_name), "IN")
    return "/".join(dest + (pin,))


def input_pin_order(pin: str) -> int:
    if pin.startswith("IN") and pin[2:].isdigit():
        return int(pin[2:])
    return 0


def output_like_pin(pin: str) -> bool:
    return pin.upper() in {"OUT", "Q", "Y", "Z", "CLKOUT", "CLK_OUT"} or pin.upper().endswith("_OUT")


def add_hier_parts(
    root: HierNode,
    modules: tuple[str, ...],
    pin: str,
    is_pll: bool = False,
    is_occ: bool = False,
    is_div: bool = False,
    is_signal: bool = False,
    signal_name: str = "",
    display_label: str = "",
    side: str | None = None,
) -> None:
    node = root
    for module in modules:
        node = node.children.setdefault(module, HierNode(module, node.path + (module,)))
        if "pll" in module.lower():
            node.is_pll = True
        if module.startswith("occ_"):
            node.is_occ = True
        if module.startswith("div_"):
            node.is_div = True
        if module.startswith("sig_"):
            node.is_signal = True
    if pin:
        pin_side = side or ("output" if output_like_pin(pin) or node.path == ("__external__",) else "input")
        if pin_side == "input":
            node.input_pins.add(pin)
        else:
            node.output_pins.add(pin)
        if is_pll:
            node.is_pll = True
        if is_occ:
            node.is_occ = True
        if is_div:
            node.is_div = True
        if is_signal:
            node.is_signal = True
    if is_signal and signal_name and signal_name not in node.signal_names:
        node.signal_names.append(signal_name)
    if display_label:
        node.display_label = display_label


def add_hier_point(
    root: HierNode,
    point_path: str,
    is_pll: bool = False,
    side: str | None = None,
    display_label: str = "",
) -> None:
    modules, pin = split_point_path(point_path)
    add_hier_parts(root, modules, pin, is_pll=is_pll, side=side, display_label=display_label)


def estimate_text_width(text: str, char_px: int = 7) -> int:
    return max(42, len(text) * char_px)


def div_label_from_name(name: str) -> str:
    """Recover the divider label (e.g. "div 2") from a div module name.

    div_module_path() builds names like "div_2_<source>", so the leading
    "div_<factor>" carries the division coefficient parsed from "-div N".
    """
    match = re.match(r"div_([0-9]+(?:\.[0-9]+)?)", name)
    return f"div {match.group(1)}" if match else "div"


def display_node_label(node: HierNode) -> str:
    if node.display_label:
        if node.is_pll:
            return node.name
        return node.display_label
    if node.is_div:
        return div_label_from_name(node.name)
    if node.is_occ:
        return "occ"
    if node.is_signal:
        if node.signal_names:
            return "\n".join(node.signal_names)
        return node.name[4:] if node.name.startswith("sig_") else node.name
    if node.name == "__external__":
        return "external"
    return node.name


def all_hier_nodes(root: HierNode) -> list[HierNode]:
    nodes = [root]
    for child in root.children.values():
        nodes.extend(all_hier_nodes(child))
    return nodes


def find_hier_node(root: HierNode, path: tuple[str, ...]) -> HierNode | None:
    node = root
    for part in path:
        node = node.children.get(part)
        if node is None:
            return None
    return node


# Fan-out branch point: a clock driving several loads forks at a single trunk
# placed just to the right of the source output (in the empty channel before the
# destination column), so every load branches horizontally off one near-source
# bus instead of each net choosing its own midpoint.
FANOUT_BUS_OFFSET = 54.0


def leaf_clock_nodes(root: HierNode) -> list[HierNode]:
    return [
        node
        for node in all_hier_nodes(root)
        if node.name != "__root__" and (node.input_pins or node.output_pins)
    ]


def node_pin_rows(node: HierNode) -> int:
    return max(len(node.input_pins), len(node.output_pins), 1)


def measure_leaf_node(node: HierNode) -> None:
    if node.is_div:
        node.width = 58
        node.height = 30
        return
    if node.is_occ:
        node.width = 46
        node.height = 30
        return
    if node.is_signal:
        label = display_node_label(node)
        lines = label.splitlines() or [label]
        node.width = max(92, max(estimate_text_width(line) for line in lines) + 28)
        node.height = max(34, 18 * len(lines) + 16)
        return
    title_h = 30
    pad = 18
    pin_h = 22
    all_pins = node.input_pins | node.output_pins
    pin_width = max((estimate_text_width(pin) + 82 for pin in all_pins), default=0)
    node.width = max(190, pin_width + pad * 2)
    node.height = title_h + pad + node_pin_rows(node) * pin_h + pad
    if node.is_mux:
        # A mux is drawn as a compact trapezoid: just the label with roughly one
        # character of padding on each side (pin names are not shown inside).
        char_px = 7
        label = display_node_label(node)
        node.width = max(52, len(label) * char_px + char_px * 2)


def module_dependency_ranks(rows: Iterable[ClockRow]) -> dict[tuple[str, ...], int]:
    rows = list(rows)
    by_clock = {row.clk_name: row for row in rows}
    ranks: dict[tuple[str, ...], int] = {("__external__",): 0}
    module_edges = []
    for row in rows:
        dest_module, _ = split_point_path(row.clock_source)
        ranks.setdefault(dest_module, 0)
        if row.master_source:
            master_row = by_clock.get(row.master_clock)
            source_module = signal_module_path(master_row) if master_row else split_point_path(row.master_source)[0]
            ranks.setdefault(source_module, 0)
            module_edges.append((source_module, dest_module))
        if row.has_div:
            div_module = div_module_path(row)
            ranks.setdefault(div_module, 0)
            module_edges.append((dest_module, div_module))
        if row.has_occ:
            occ_module = occ_module_path(row)
            ranks.setdefault(occ_module, 0)
            module_edges.append((div_module_path(row) if row.has_div else dest_module, occ_module))
        signal_module = signal_module_path(row)
        ranks.setdefault(signal_module, 0)
        if row.has_occ:
            module_edges.append((occ_module_path(row), signal_module))
        elif row.has_div:
            module_edges.append((div_module_path(row), signal_module))
        else:
            module_edges.append((dest_module, signal_module))

    for _ in range(max(1, len(module_edges))):
        changed = False
        for source, dest in module_edges:
            next_rank = ranks.get(source, 0) + 1
            if next_rank > ranks.get(dest, 0):
                ranks[dest] = next_rank
                changed = True
        if not changed:
            break
    return ranks


def input_pin_layout(node: HierNode, title_h: float = 30) -> list[tuple[str, float]]:
    """Return ``(pin, y)`` for a module's input pins on its left edge.

    A single input keeps its historical position near the top. When a module is
    fed by several nets the connection points are spread evenly across the left
    boundary so the incoming nets land on distinct, balanced points instead of
    collapsing onto one.
    """
    pins = sorted(node.input_pins, key=input_pin_order)
    if node.input_pin_ys:
        return [(pin, node.input_pin_ys[pin]) for pin in pins if pin in node.input_pin_ys]
    if len(pins) <= 1:
        return [(pin, node.y + title_h + 18 + 11) for pin in pins]
    body_top = node.y + title_h
    body_height = node.height - title_h
    return [
        (pin, body_top + body_height * (index + 1) / (len(pins) + 1))
        for index, pin in enumerate(pins)
    ]


def layout_by_dependency(root: HierNode, rows: Iterable[ClockRow]) -> dict[str, tuple[float, float]]:
    rows = list(rows)
    margin = 42
    rank_gap = 210
    row_gap = 120
    title_h = 30
    pad = 28
    nodes = leaf_clock_nodes(root)
    ranks = module_dependency_ranks(rows)

    for node in nodes:
        measure_leaf_node(node)

    by_rank: dict[int, list[HierNode]] = defaultdict(list)
    for node in nodes:
        by_rank[ranks.get(node.path, 0)].append(node)

    x_by_rank: dict[int, float] = {}
    cursor_x = margin
    for rank in sorted(by_rank):
        x_by_rank[rank] = cursor_x
        max_width = max(node.width for node in by_rank[rank])
        cursor_x += max_width + rank_gap

    # Module-level predecessors: which upstream module feeds each module. Used to
    # place a module at the vertical barycenter of its drivers instead of always
    # stacking from the top, so a downstream merge module (e.g. a ClkSwitch that
    # consumes a divider output) sits next to the modules feeding it rather than
    # floating to the top of its rank and stretching the parent container.
    by_clock = {row.clk_name: row for row in rows}
    module_predecessors: dict[tuple[str, ...], list[tuple[str, ...]]] = defaultdict(list)
    module_successors: dict[tuple[str, ...], set[tuple[str, ...]]] = defaultdict(set)
    for row in rows:
        dest_module, _ = split_point_path(row.clock_source)
        master_row = by_clock.get(row.master_clock)
        if master_row is not None:
            source_module, _ = split_point_path(master_row.clock_source)
        elif row.master_source:
            source_module, _ = split_point_path(row.master_source)
        else:
            continue
        if source_module != dest_module:
            module_predecessors[dest_module].append(source_module)
            module_successors[source_module].add(dest_module)

    # Process ranks left to right so a module's predecessors are already placed.
    for rank in sorted(by_rank):
        rank_nodes = by_rank[rank]
        desired: dict[tuple[str, ...], float] = {}
        for node in rank_nodes:
            centers = [
                pred.y + pred.height / 2
                for path in module_predecessors.get(node.path, [])
                for pred in (find_hier_node(root, path),)
                if pred is not None and ranks.get(path, 0) < rank
            ]
            desired[node.path] = sum(centers) / len(centers) if centers else margin

        # Cluster rank-mates that fan out to a common destination so they stay
        # vertically adjacent. Otherwise two dividers feeding the same switch can
        # be stacked far apart, forcing one of their nets to cross unrelated
        # containers. Union-find groups any nodes sharing a downstream module.
        cluster_root = {node.path: node.path for node in rank_nodes}

        def find(path: tuple[str, ...]) -> tuple[str, ...]:
            while cluster_root[path] != path:
                cluster_root[path] = cluster_root[cluster_root[path]]
                path = cluster_root[path]
            return path

        in_rank = set(cluster_root)
        feeders_by_sink: dict[tuple[str, ...], list[tuple[str, ...]]] = defaultdict(list)
        for node in rank_nodes:
            for sink in module_successors.get(node.path, ()):
                feeders_by_sink[sink].append(node.path)
        for feeders in feeders_by_sink.values():
            for other in feeders[1:]:
                cluster_root[find(other)] = find(feeders[0])

        clusters: dict[tuple[str, ...], list[HierNode]] = defaultdict(list)
        for node in rank_nodes:
            clusters[find(node.path)].append(node)

        def cluster_key(members: list[HierNode]) -> tuple[float, str]:
            avg = sum(desired[member.path] for member in members) / len(members)
            return (avg, min("/".join(member.path) for member in members))

        cursor_y = margin
        for members in sorted(clusters.values(), key=cluster_key):
            for node in sorted(members, key=lambda item: (desired[item.path], "/".join(item.path))):
                node.x = x_by_rank[rank]
                node.y = max(desired[node.path] - node.height / 2, cursor_y)
                cursor_y = node.y + node.height + row_gap

    chain_lanes: dict[tuple[tuple[str, ...], str], int] = defaultdict(int)
    positioned_signal_paths: set[tuple[str, ...]] = set()
    chain_gap = 42
    for row in rows:
        source_modules, source_pin = split_point_path(row.clock_source)
        source_node = find_hier_node(root, source_modules)
        if source_node is None:
            continue
        output_pins = sorted(source_node.output_pins)
        try:
            pin_index = output_pins.index(source_pin)
        except ValueError:
            pin_index = 0
        lane_key = (source_modules, source_pin)
        lane_index = chain_lanes[lane_key]
        signal_path = signal_module_path(row)
        if signal_path in positioned_signal_paths:
            continue
        positioned_signal_paths.add(signal_path)
        chain_lanes[lane_key] += 1
        source_pin_y = source_node.y + title_h + 18 + pin_index * 22 + 11 + lane_index * chain_gap
        previous_node = source_node
        if row.has_div:
            div_node = find_hier_node(root, div_module_path(row))
            if div_node is not None:
                div_node.x = previous_node.x + previous_node.width + 44
                div_node.y = source_pin_y - div_node.height / 2
                previous_node = div_node
        if row.has_occ:
            occ_node = find_hier_node(root, occ_module_path(row))
            if occ_node is not None:
                occ_node.x = previous_node.x + previous_node.width + 28
                occ_node.y = source_pin_y - occ_node.height / 2
                previous_node = occ_node
        signal_node = find_hier_node(root, signal_path)
        if signal_node is not None:
            signal_node.x = previous_node.x + previous_node.width + 34
            signal_node.y = source_pin_y - signal_node.height / 2

    for node in sorted(all_hier_nodes(root), key=lambda item: len(item.path), reverse=True):
        if node.name == "__root__" or not node.children:
            continue
        children = list(node.children.values())
        min_x = min(child.x for child in children) - pad
        min_y = min(child.y for child in children) - title_h - pad
        max_x = max(child.x + child.width for child in children) + pad
        max_y = max(child.y + child.height for child in children) + pad
        node.x = min_x
        node.y = min_y
        node.width = max(190, max_x - min_x)
        node.height = max_y - min_y

    resolve_sibling_overlaps(root, gap=32, title_h=title_h, pad=pad)
    place_external_left_of_top(root)

    pin_positions: dict[str, tuple[float, float]] = {}
    for node in all_hier_nodes(root):
        if node.name == "__root__":
            continue
        if node.is_occ or node.is_div or node.is_signal:
            pin_positions["/".join(node.path + ("IN",))] = (node.x, node.y + node.height / 2)
            pin_positions["/".join(node.path + ("OUT",))] = (node.x + node.width, node.y + node.height / 2)
            continue
        for pin, py in input_pin_layout(node, title_h):
            pin_positions["/".join(node.path + (pin,))] = (node.x, py)
        cursor_y = node.y + title_h + 18
        for pin in sorted(node.output_pins):
            pin_positions["/".join(node.path + (pin,))] = (node.x + node.width, cursor_y + 11)
            if node.path == ("__external__",):
                pin_positions[pin] = (node.x + node.width, cursor_y + 11)
            cursor_y += 22

    order_input_points_by_source(root, rows, pin_positions)
    return pin_positions


def order_input_points_by_source(
    root: HierNode,
    rows: list[ClockRow],
    pin_positions: dict[str, tuple[float, float]],
) -> None:
    """Pair multi-input connection points with their sources by height.

    The connection points themselves are at fixed slots on the module edge, but
    which net lands on which slot is otherwise arbitrary. Assign the net coming
    from the highest source to the highest slot (and so on) so the incoming nets
    do not cross or overlap at the module entrance.
    """
    by_name = {row.clk_name: row for row in rows}
    assignments = assign_input_pins(rows, by_name)
    for dest, mapping in assignments.items():
        if len(mapping) <= 1:
            continue
        node = find_hier_node(root, dest)
        if node is None:
            continue
        pin_keys = ["/".join(dest + (pin,)) for pin in mapping.values()]
        if not all(key in pin_positions for key in pin_keys):
            continue
        slot_ys = sorted(pin_positions[key][1] for key in pin_keys)
        source_of_pin = {pin: start for start, pin in mapping.items()}

        def source_y(pin: str) -> float:
            start = source_of_pin[pin]
            return pin_positions.get(start, (0.0, node.y))[1]

        ordered_pins = sorted(mapping.values(), key=source_y)
        node.input_pin_ys = {}
        for slot_y, pin in zip(slot_ys, ordered_pins):
            pin_positions["/".join(dest + (pin,))] = (node.x, slot_y)
            node.input_pin_ys[pin] = slot_y


def boxes_overlap(left: HierNode, right: HierNode) -> bool:
    return (
        left.x < right.x + right.width
        and left.x + left.width > right.x
        and left.y < right.y + right.height
        and left.y + left.height > right.y
    )


def shift_subtree(node: HierNode, dx: float, dy: float) -> None:
    node.x += dx
    node.y += dy
    for child in node.children.values():
        shift_subtree(child, dx, dy)


def place_external_left_of_top(root: HierNode) -> None:
    external = root.children.get("__external__")
    top_candidates = [child for name, child in root.children.items() if name != "__external__"]
    if external is None or not top_candidates:
        return
    top = min(top_candidates, key=lambda item: (item.x, item.y, item.name))
    target_x = top.x - external.width - 96
    target_y = top.y + 42
    shift_subtree(external, target_x - external.x, target_y - external.y)


def recompute_container_bounds(node: HierNode, title_h: float, pad: float) -> None:
    if node.name == "__root__" or not node.children:
        return
    children = list(node.children.values())
    min_x = min(child.x for child in children) - pad
    min_y = min(child.y for child in children) - title_h - pad
    max_x = max(child.x + child.width for child in children) + pad
    max_y = max(child.y + child.height for child in children) + pad
    node.x = min_x
    node.y = min_y
    node.width = max(190, max_x - min_x)
    node.height = max_y - min_y


def resolve_sibling_overlaps(node: HierNode, gap: float, title_h: float, pad: float) -> None:
    for child in node.children.values():
        resolve_sibling_overlaps(child, gap, title_h, pad)

    # Sweep top to bottom (by y) so overlaps are pushed downward while the
    # vertical order produced by the rank layout is preserved. Sorting by x
    # first would let a wide container placed earlier shove a narrower sibling
    # that merely shares its x-span far below, splitting groups that the rank
    # layout intentionally placed next to each other.
    placed: list[HierNode] = []
    for child in sorted(node.children.values(), key=lambda item: (item.y, item.x, "/".join(item.path))):
        while True:
            blockers = [placed_child for placed_child in placed if boxes_overlap(child, placed_child)]
            if not blockers:
                break
            next_y = max(blocker.y + blocker.height + gap for blocker in blockers)
            shift_subtree(child, 0, next_y - child.y)
        placed.append(child)

    recompute_container_bounds(node, title_h, pad)


def measure_hierarchy(node: HierNode) -> None:
    title_h = 30
    pad = 18
    pin_h = 22
    child_gap = 20
    min_w = 190 if node.name != "__root__" else 0

    for child in node.children.values():
        measure_hierarchy(child)

    all_pins = node.input_pins | node.output_pins
    pin_width = max((estimate_text_width(pin) + 60 for pin in all_pins), default=0)
    child_width = max((child.width for child in node.children.values()), default=0)
    child_height = sum(child.height for child in node.children.values())
    if node.children:
        child_height += child_gap * (len(node.children) - 1)

    node.width = max(min_w, pin_width + pad * 2, child_width + pad * 2)
    pin_rows = max(len(node.input_pins), len(node.output_pins))
    content_h = pin_rows * pin_h + child_height
    if all_pins and node.children:
        content_h += child_gap
    node.height = title_h + pad + content_h + pad


def place_hierarchy(node: HierNode, x: float, y: float) -> dict[str, tuple[float, float]]:
    node.x = x
    node.y = y
    pin_positions: dict[str, tuple[float, float]] = {}
    title_h = 30
    pad = 18
    pin_h = 22
    child_gap = 20

    cursor_y = y + title_h + pad
    for pin in sorted(node.input_pins):
        px = x
        py = cursor_y + pin_h / 2
        pin_positions["/".join(node.path + (pin,))] = (px, py)
        cursor_y += pin_h

    cursor_y = y + title_h + pad
    for pin in sorted(node.output_pins):
        px = x + node.width
        py = cursor_y + pin_h / 2
        pin_positions["/".join(node.path + (pin,))] = (px, py)
        if node.path == ("__external__",):
            pin_positions[pin] = (px, py)
        cursor_y += pin_h

    all_pins = node.input_pins | node.output_pins
    pin_rows = max(len(node.input_pins), len(node.output_pins))
    cursor_y = y + title_h + pad + pin_rows * pin_h

    if all_pins and node.children:
        cursor_y += child_gap

    for child in sorted(node.children.values(), key=lambda item: item.name):
        child_x = x + pad
        pin_positions.update(place_hierarchy(child, child_x, cursor_y))
        cursor_y += child.height + child_gap

    return pin_positions


def node_colors(node: HierNode) -> tuple[str, str]:
    if node.is_mux:
        return MUX_FILL, MUX_STROKE
    if node.is_div:
        return "#fefce8", "#a16207"
    if node.is_occ:
        return "#e2e8f0", "#475569"
    if node.is_signal:
        return "#f8fafc", "#334155"
    if node.is_pll:
        return PLL_FILL, PLL_STROKE
    if node.name == "__external__":
        return "#f8fafc", "#64748b"
    depth = max(0, len(node.path) - 1)
    index = depth % len(HIERARCHY_FILLS)
    return HIERARCHY_FILLS[index], HIERARCHY_STROKES[index]


def draw_hierarchy(svg: list[str], node: HierNode) -> None:
    if node.name != "__root__":
        label = display_node_label(node)
        fill, stroke = node_colors(node)
        dash = ' stroke-dasharray="6 4"' if node.is_signal else ""
        if node.is_mux:
            # Isosceles trapezoid: wide input edge on the left, narrow output
            # edge on the right.
            inset = min(node.height * 0.28, 26)
            points = (
                f"{node.x:.1f},{node.y:.1f} "
                f"{node.x + node.width:.1f},{node.y + inset:.1f} "
                f"{node.x + node.width:.1f},{node.y + node.height - inset:.1f} "
                f"{node.x:.1f},{node.y + node.height:.1f}"
            )
            svg.append(f'<polygon class="block" points="{points}" fill="{fill}" stroke="{stroke}"/>')
        else:
            svg.append(
                f'<rect class="block" x="{node.x:.1f}" y="{node.y:.1f}" width="{node.width:.1f}" height="{node.height:.1f}" rx="6" fill="{fill}" stroke="{stroke}"{dash}/>'
            )
        if node.is_occ or node.is_div or node.is_signal:
            svg.append(f'<text class="block-name" x="{node.x + node.width / 2:.1f}" y="{node.y + 20:.1f}" text-anchor="middle">occ</text>')
            if node.is_div:
                svg[-1] = f'<text class="block-name" x="{node.x + node.width / 2:.1f}" y="{node.y + 20:.1f}" text-anchor="middle">{html.escape(label)}</text>'
            if node.is_signal:
                svg[-1] = f'<text class="block-name" x="{node.x + node.width / 2:.1f}" y="{node.y + 21:.1f}" text-anchor="middle">{html.escape(label)}</text>'
            svg.append(f'<circle class="pin-dot" cx="{node.x:.1f}" cy="{node.y + node.height / 2:.1f}" r="3"/>')
            svg.append(f'<circle class="pin-dot" cx="{node.x + node.width:.1f}" cy="{node.y + node.height / 2:.1f}" r="3"/>')
            return
        if node.is_mux:
            svg.append(f'<text class="block-name" x="{node.x + node.width / 2:.1f}" y="{node.y + 21:.1f}" text-anchor="middle">{html.escape(label)}</text>')
        else:
            svg.append(f'<text class="block-name" x="{node.x + 12:.1f}" y="{node.y + 21:.1f}">{html.escape(label)}</text>')

        title_h = 30
        pad = 18
        pin_h = 22
        for pin, py in input_pin_layout(node, title_h):
            pin_class = "pll-pin-dot" if "pll" in pin.lower() or node.is_pll else "pin-dot"
            svg.append(f'<circle class="{pin_class}" cx="{node.x:.1f}" cy="{py:.1f}" r="4"/>')
            if not node.is_mux:
                svg.append(f'<text class="pin-name" x="{node.x + 10:.1f}" y="{py + 4:.1f}">{html.escape(pin)}</text>')

        cursor_y = node.y + title_h + pad
        for pin in sorted(node.output_pins):
            py = cursor_y + pin_h / 2
            pin_class = "pll-pin-dot" if "pll" in pin.lower() or node.is_pll else "pin-dot"
            svg.append(f'<circle class="{pin_class}" cx="{node.x + node.width:.1f}" cy="{py:.1f}" r="4"/>')
            if not node.is_mux:
                svg.append(f'<text class="pin-name" x="{node.x + node.width - 10:.1f}" y="{py + 4:.1f}" text-anchor="end">{html.escape(pin)}</text>')
            cursor_y += pin_h

    for child in sorted(node.children.values(), key=lambda item: item.name):
        draw_hierarchy(svg, child)


def edge_label(row: ClockRow) -> str:
    parts = [row.clk_name]
    if row.period_label:
        parts.append(row.period_label)
    return " | ".join(parts)


def clock_color_key(row: ClockRow | None, fallback: str = "") -> str:
    if row is None:
        return fallback or "unknown"
    if row.nod_period or row.od_period:
        return f"NOD={row.nod_period};OD={row.od_period}"
    return row.clk_name


def short_clock_label(row: ClockRow) -> str:
    parts = [row.clk_name]
    if row.div_label:
        parts.append(row.div_label)
    return " | ".join(parts)


def build_physical_edges(rows: Iterable[ClockRow], by_name: dict[str, ClockRow]) -> list[PhysicalEdge]:
    rows = list(rows)
    physical_edges: list[PhysicalEdge] = []
    internal_edge_keys: set[tuple[str, str, str]] = set()
    net_edge_keys: set[tuple[str, str]] = set()
    downstream_names = {row.master_clock for row in rows if row.master_clock}
    input_assignments = assign_input_pins(rows, by_name)

    def append_internal_edge(edge: PhysicalEdge) -> None:
        key = (edge.start, edge.end, edge.kind)
        if key in internal_edge_keys:
            return
        internal_edge_keys.add(key)
        physical_edges.append(edge)

    for row in rows:
        if not row.master_source:
            continue
        input_point = row_input_point(row, by_name, input_assignments)
        master_row = by_name.get(row.master_clock)
        incoming_label = row.master_clock
        if master_row:
            incoming_label = edge_label(master_row)

        start_key = net_start_key(row, by_name)
        net_key = (start_key, input_point)
        if net_key not in net_edge_keys:
            net_edge_keys.add(net_key)
            physical_edges.append(
                PhysicalEdge(
                    start=start_key,
                    end=input_point,
                    label=incoming_label,
                    label_key=row.master_clock,
                    color_key=clock_color_key(master_row, row.master_clock),
                    kind="net",
                )
        )
    for row in rows:
        source_modules, _ = split_point_path(row.clock_source)
        if source_modules == ("__external__",):
            continue
        if row.has_div:
            append_internal_edge(
                PhysicalEdge(
                    start=point_key(row.clock_source),
                    end=div_input_key(row),
                    label="",
                    label_key=f"{row.clk_name}:div_in",
                    color_key=clock_color_key(row),
                    kind="div",
                )
            )
        if not row.has_occ:
            pass
        else:
            occ_start = div_output_key(row) if row.has_div else point_key(row.clock_source)
            append_internal_edge(
                PhysicalEdge(
                    start=occ_start,
                    end=occ_input_key(row),
                    label="",
                    label_key=f"{row.clk_name}:occ_in",
                    color_key=clock_color_key(row),
                    kind="occ",
                )
            )
        append_internal_edge(
            PhysicalEdge(
                start=pre_signal_output_key(row),
                end=signal_input_key(row),
                label="",
                label_key=f"{row.clk_name}:signal_in",
                color_key=clock_color_key(row),
                kind="signal",
            )
        )
    return physical_edges


def hierarchy_sort_key(node: HierNode) -> tuple[int, str]:
    return (0 if node.name == "__external__" else 1, node.name)


def net_trunk_x(start: tuple[float, float], end: tuple[float, float]) -> float:
    sx, _ = start
    ex, _ = end
    if sx >= ex:
        mid_x = sx + 54
    else:
        mid_x = (sx + ex) / 2
    if abs(ex - sx) < 40:
        mid_x = max(sx, ex) + 54
    return mid_x


def net_path(
    start: tuple[float, float],
    end: tuple[float, float],
    style: str,
    trunk_x: float | None = None,
) -> str:
    sx, sy = start
    ex, ey = end
    if style == "straight":
        return f"M {sx:.1f} {sy:.1f} L {ex:.1f} {ey:.1f}"

    mid_x = trunk_x if trunk_x is not None else net_trunk_x(start, end)
    return f"M {sx:.1f} {sy:.1f} L {mid_x:.1f} {sy:.1f} L {mid_x:.1f} {ey:.1f} L {ex:.1f} {ey:.1f}"


def edge_text_position(
    start: tuple[float, float],
    end: tuple[float, float],
    style: str,
    trunk_x: float | None = None,
) -> tuple[float, float]:
    sx, sy = start
    ex, ey = end
    if style == "straight":
        return ((sx + ex) / 2, ((sy + ey) / 2) - 7)
    mid_x = trunk_x if trunk_x is not None else net_trunk_x(start, end)
    return (mid_x, ((sy + ey) / 2) - 7)


def label_lines(text: str) -> list[str]:
    parts = [part.strip() for part in text.split(" | ")]
    period_parts = [part for part in parts if part.startswith("NOD ") or part.startswith("OD ")]
    other_parts = [part for part in parts if part not in period_parts]
    lines = []
    lines.extend(other_parts)
    if period_parts:
        lines.append(" | ".join(period_parts))
    return lines or [text]


def append_label(svg: list[str], css_class: str, x: float, y: float, text: str, color: str) -> None:
    lines = label_lines(text)
    line_h = 13
    label_w = max(estimate_text_width(line, char_px=6) for line in lines) + 18
    label_h = line_h * len(lines) + 6
    top_y = y - label_h + 5
    svg.append(
        f'<rect class="label-bg" x="{x - label_w / 2:.1f}" y="{top_y:.1f}" width="{label_w:.1f}" height="{label_h:.1f}" rx="3"/>'
    )
    for index, line in enumerate(lines):
        svg.append(
            f'<text class="{css_class}" x="{x:.1f}" y="{top_y + 13 + index * line_h:.1f}" text-anchor="middle" fill="{color}">{html.escape(line)}</text>'
        )


def color_map_for_rows(rows: Iterable[ClockRow]) -> dict[str, str]:
    keys = []
    seen = set()
    for row in rows:
        key = clock_color_key(row)
        if key not in seen:
            seen.add(key)
            keys.append(key)
    return {key: NET_PALETTE[index % len(NET_PALETTE)] for index, key in enumerate(keys)}


def downstream_source_keys(rows: Iterable[ClockRow]) -> set[str]:
    rows = list(rows)
    by_clock = {row.clk_name: row for row in rows}
    keys = set()
    for row in rows:
        if not row.master_source:
            continue
        master_row = by_clock.get(row.master_clock)
        keys.add(effective_output_key(master_row) if master_row else point_key(row.master_source))
    return keys


def write_svg(path: Path, by_name: dict[str, ClockRow], edges: list[tuple[str, str]], edge_style: str) -> None:
    root = HierNode("__root__", ())
    input_assignments = assign_input_pins(by_name.values(), by_name)
    for row in by_name.values():
        is_pll = row.attribute.lower() == "pll"
        add_hier_point(root, row.clock_source, is_pll=is_pll, side="output")
        if row.has_div:
            add_hier_parts(root, div_module_path(row), "IN", is_div=True, side="input")
            add_hier_parts(root, div_module_path(row), "OUT", is_div=True, side="output")
        if row.has_occ:
            add_hier_parts(root, occ_module_path(row), "IN", is_occ=True, side="input")
            add_hier_parts(root, occ_module_path(row), "OUT", is_occ=True, side="output")
        add_hier_parts(root, signal_module_path(row), "IN", is_signal=True, signal_name=row.clk_name, side="input")
        add_hier_parts(root, signal_module_path(row), "OUT", is_signal=True, signal_name=row.clk_name, side="output")
        if row.master_source:
            if row.master_clock not in by_name:
                add_hier_point(root, row.master_source, side="output")
            add_hier_point(root, row_input_point(row, by_name, input_assignments), is_pll=is_pll, side="input")

    mark_mux_nodes(root, by_name.values())
    physical_edges = build_physical_edges(by_name.values(), by_name)
    consumed_outputs = downstream_source_keys(by_name.values())
    net_colors = color_map_for_rows(by_name.values())

    pin_positions = layout_by_dependency(root, by_name.values())
    visible_nodes = [node for node in all_hier_nodes(root) if node.name != "__root__"]
    margin = 42
    min_x = min((node.x for node in visible_nodes), default=0)
    min_y = min((node.y for node in visible_nodes), default=0)
    if min_x < margin or min_y < margin:
        dx = max(0, margin - min_x)
        dy = max(0, margin - min_y)
        for node in visible_nodes:
            node.x += dx
            node.y += dy
            if node.input_pin_ys:
                node.input_pin_ys = {pin: y + dy for pin, y in node.input_pin_ys.items()}
        pin_positions = {
            key: (value[0] + dx, value[1] + dy) for key, value in pin_positions.items()
        }
    width = max((node.x + node.width for node in visible_nodes), default=0) + margin
    width += 180
    height = max((node.y + node.height for node in visible_nodes), default=0) + margin
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{math.ceil(width)}" height="{math.ceil(height)}" viewBox="0 0 {math.ceil(width)} {math.ceil(height)}">',
        "<defs>",
        '<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">',
        '<path d="M 0 0 L 10 5 L 0 10 z" fill="context-stroke"/>',
        "</marker>",
        '<style>text{font-family:Arial,Helvetica,sans-serif}.block{stroke-width:1.5}.block-name{font-size:13px;font-weight:700;fill:#0f172a}.pin-name{font-size:10px;fill:#475569}.pin-dot{fill:#475569}.pll-pin-dot{fill:#b45309}.net{stroke-width:1.9;fill:none}.stub-net{stroke-width:1.9;fill:none;stroke-dasharray:4 3}.label-bg{fill:#fff;stroke:#bfdbfe;stroke-width:.8;opacity:.96}.net-label{font-size:11px;font-weight:700}.missing{stroke:#dc2626;stroke-dasharray:4 4}</style>',
        "</defs>",
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]

    for child in sorted(root.children.values(), key=hierarchy_sort_key):
        draw_hierarchy(svg, child)

    # A clock feeding several loads forks at one near-source bus so the branches
    # fan out from a single trunk instead of each net picking its own midpoint.
    edge_trunks: dict[int, float] = {}
    nets_by_start: dict[str, list[PhysicalEdge]] = defaultdict(list)
    for edge in physical_edges:
        if edge.kind == "net" and pin_positions.get(edge.start) and pin_positions.get(edge.end):
            nets_by_start[edge.start].append(edge)
    for group in nets_by_start.values():
        if len(group) <= 1:
            continue
        trunk = pin_positions[group[0].start][0] + FANOUT_BUS_OFFSET
        for edge in group:
            edge_trunks[id(edge)] = trunk

    rendered_net_labels: set[str] = set()
    for edge in physical_edges:
        start = pin_positions.get(edge.start)
        end = pin_positions.get(edge.end)
        if not start or not end:
            continue
        color = net_colors.get(edge.color_key, "#2563eb")
        trunk = edge_trunks.get(id(edge))
        svg.append(
            f'<path class="net" d="{net_path(start, end, edge_style, trunk)}" stroke="{color}" marker-end="url(#arrow)"/>'
        )
        if edge.label and edge.label_key not in rendered_net_labels:
            label_x, label_y = edge_text_position(start, end, edge_style, trunk)
            append_label(svg, "net-label", label_x, label_y, edge.label, color)
            rendered_net_labels.add(edge.label_key)

    for row in by_name.values():
        output_key = effective_output_key(row)
        if output_key in consumed_outputs:
            continue
        start = pin_positions.get(output_key)
        if not start:
            continue
        color = net_colors.get(clock_color_key(row), "#2563eb")
        sx, sy = start
        end = (sx + 86, sy)
        svg.append(f'<path class="stub-net" d="M {sx:.1f} {sy:.1f} L {end[0]:.1f} {end[1]:.1f}" stroke="{color}" marker-end="url(#arrow)"/>')
        append_label(svg, "net-label", sx + 94, sy - 7, edge_label(row), color)

    svg.append("</svg>")
    path.write_text("\n".join(svg) + "\n", encoding="utf-8")


def write_json(path: Path, by_name: dict[str, ClockRow], edges: list[tuple[str, str]]) -> None:
    payload = {
        "nodes": [
            {
                "clk_name": row.clk_name,
                "nod_period": row.nod_period,
                "od_period": row.od_period,
                "wave": row.wave,
                "div": row.div_label,
                "clock_source": row.clock_source,
                "master_source": row.master_source,
                "master_clock": row.master_clock,
                "attribute": row.attribute,
                "occ": row.occ,
            }
            for row in by_name.values()
        ],
        "edges": [{"from": parent, "to": child, "label": by_name[child].div_label} for parent, child in edges],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate clock tree diagrams from a clock table.")
    parser.add_argument("input", type=Path, help="Input .xlsx/.xlsm/.csv/.tsv file")
    parser.add_argument("-o", "--output-dir", type=Path, default=Path("out"), help="Output directory")
    parser.add_argument(
        "--edge-style",
        choices=["polyline", "straight"],
        default="polyline",
        help="SVG net style: orthogonal polyline or straight line",
    )
    args = parser.parse_args()

    rows = read_rows(args.input)
    if not rows:
        raise SystemExit("No clock rows found.")

    # Comment rows (non-empty define_clk_field) are excluded from the diagram.
    rows = [row for row in rows if not row.is_comment]
    by_name, edges = build_graph(rows)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_svg(args.output_dir / "clock_tree.svg", by_name, edges, args.edge_style)
    write_mermaid(args.output_dir / "clock_tree.md", by_name, edges)
    write_dot(args.output_dir / "clock_tree.dot", by_name, edges)
    write_json(args.output_dir / "clock_tree.json", by_name, edges)

    roots = sorted(set(by_name) - {child for _, child in edges})
    print(f"Read {len(by_name)} clocks, generated {len(edges)} edges.")
    print(f"Root clocks: {', '.join(roots)}")
    print(f"Outputs written to: {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
