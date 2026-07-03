#!/usr/bin/env python3
"""Generate an editable draw.io / diagrams.net clock structure diagram."""

from __future__ import annotations

import argparse
import html
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

from clock_tool.core.design import (
    build_design,
    clock_row_to_dict,
    module_id,
    pin_id as design_pin_id,
    route_points,
    source_leaf_label,
    stable_id,
)
from clock_tool.core.graph_builder import (
    ClockRow,
    HierNode,
    add_hier_parts,
    add_hier_point,
    all_hier_nodes,
    assign_input_pins,
    build_graph,
    row_input_point,
    build_physical_edges,
    clock_color_key,
    color_map_for_rows,
    div_module_path,
    downstream_source_keys,
    display_node_label,
    edge_label,
    edge_text_position,
    effective_output_key,
    estimate_text_width,
    FANOUT_BUS_OFFSET,
    hierarchy_sort_key,
    inferred_input_point,
    label_lines,
    layout_by_dependency,
    mark_mux_nodes,
    net_path,
    node_colors,
    occ_module_path,
    read_rows,
    signal_module_path,
    split_point_path,
)


def auto_top_module(rows: list[ClockRow]) -> str:
    for row in rows:
        for path in (row.clock_source, row.master_source):
            parts = [part for part in path.split("/") if part]
            if len(parts) > 1:
                return parts[0]
    for row in rows:
        for path in (row.clock_source, row.master_source):
            parts = [part for part in path.split("/") if part]
            if parts:
                return parts[0]
    return "Top"


def build_hierarchy(rows: list[ClockRow]) -> tuple[HierNode, dict[str, tuple[float, float]]]:
    root = HierNode("__root__", ())
    by_name = {row.clk_name: row for row in rows}
    by_clock = set(by_name)
    input_assignments = assign_input_pins(rows, by_name)
    for row in rows:
        is_pll = row.attribute.lower() == "pll"
        add_hier_point(
            root,
            row.clock_source,
            is_pll=is_pll,
            side="output",
            display_label=source_leaf_label(row.clock_source) if is_pll else "",
        )
        if row.has_div:
            add_hier_parts(root, div_module_path(row), "IN", is_div=True, side="input")
            add_hier_parts(root, div_module_path(row), "OUT", is_div=True, side="output")
        if row.has_occ:
            add_hier_parts(root, occ_module_path(row), "IN", is_occ=True, side="input")
            add_hier_parts(root, occ_module_path(row), "OUT", is_occ=True, side="output")
        add_hier_parts(root, signal_module_path(row), "IN", is_signal=True, signal_name=row.clk_name, side="input")
        add_hier_parts(root, signal_module_path(row), "OUT", is_signal=True, signal_name=row.clk_name, side="output")
        if row.master_source:
            if row.master_clock not in by_clock:
                add_hier_point(root, row.master_source, side="output")
            add_hier_point(root, row_input_point(row, by_name, input_assignments), is_pll=is_pll, side="input")
    mark_mux_nodes(root, rows)
    pin_positions = layout_by_dependency(root, rows)
    normalize_positions(root, pin_positions)
    return root, pin_positions


def normalize_positions(root: HierNode, pin_positions: dict[str, tuple[float, float]]) -> None:
    visible_nodes = [node for node in all_hier_nodes(root) if node.name != "__root__"]
    margin = 42
    min_x = min((node.x for node in visible_nodes), default=0)
    min_y = min((node.y for node in visible_nodes), default=0)
    dx = max(0, margin - min_x)
    dy = max(0, margin - min_y)
    if not dx and not dy:
        return
    for node in visible_nodes:
        node.x += dx
        node.y += dy
    for key, (x, y) in list(pin_positions.items()):
        pin_positions[key] = (x + dx, y + dy)


def cell_id(prefix: str, value: str) -> str:
    safe = "".join(char if char.isalnum() else "_" for char in value).strip("_")
    return f"{prefix}_{safe or 'item'}"


def add_cell(root: ET.Element, cell_id_value: str, **attrs: str) -> ET.Element:
    return ET.SubElement(root, "mxCell", {"id": cell_id_value, **attrs})


def add_geometry(cell: ET.Element, **attrs: str) -> ET.Element:
    return ET.SubElement(cell, "mxGeometry", {**attrs, "as": "geometry"})


def module_fill_from_settings(node: HierNode, settings: dict | None, default_fill: str) -> str:
    if not settings:
        return default_fill
    node_id = module_id(node.path)
    overrides = settings.get("module_color_overrides", {})
    if node_id in overrides:
        return str(overrides[node_id])
    if node.is_mux:
        kind = "mux"
    elif node.is_div:
        kind = "divider"
    elif node.is_occ:
        kind = "occ"
    elif node.is_pll:
        kind = "pll"
    elif node.is_signal:
        kind = "signal_node"
    elif node.name == "__external__":
        kind = "external_source"
    elif len(node.path) <= 2:
        kind = "container"
    else:
        kind = "leaf"
    return str(settings.get("module_colors", {}).get(kind, default_fill))


def html_label(label: str) -> str:
    return "<br>".join(html.escape(line) for line in label.splitlines()) if "\n" in label else html.escape(label)


def add_vertex(root: ET.Element, node: HierNode, settings: dict | None = None) -> str:
    fill, stroke = node_colors(node)
    fill = module_fill_from_settings(node, settings, fill)
    node_id = cell_id("block", "/".join(node.path))
    if node.name == "__external__":
        label = "<br>".join(html.escape(pin) for pin in sorted(node.output_pins)) or "source"
    else:
        label = display_node_label(node)
    is_leaf = not node.children
    style_parts = [
        "rounded=0",
        "whiteSpace=wrap",
        "html=1",
        f"fillColor={fill}",
        f"strokeColor={stroke}",
        "fontStyle=1",
        "align=center",
        "verticalAlign=middle" if is_leaf else "verticalAlign=top",
        "spacing=4" if is_leaf else "spacingTop=8",
    ]
    if node.is_occ or node.is_div or node.is_signal:
        style_parts = [
            "rounded=0",
            "whiteSpace=wrap",
            "html=1",
            f"fillColor={fill}",
            f"strokeColor={stroke}",
            "fontStyle=1",
            "fontSize=12",
            "align=center",
            "verticalAlign=middle",
            "spacing=0",
        ]
    if node.is_signal:
        style_parts.append("dashed=1")
    if node.is_mux:
        # Isosceles trapezoid, wide input edge on the left, narrow output on the
        # right (direction=south rotates the default wide-bottom trapezoid).
        style_parts = [
            "shape=trapezoid",
            "direction=south",
            "size=0.25",
            "rounded=0",
            "whiteSpace=wrap",
            "html=1",
            f"fillColor={fill}",
            f"strokeColor={stroke}",
            "fontStyle=1",
            "align=center",
            "verticalAlign=middle",
            "spacing=4",
        ]
    cell = add_cell(
        root,
        node_id,
        value=label if node.name == "__external__" else html_label(label),
        style=";".join(style_parts) + ";",
        vertex="1",
        parent="1",
        clock_kind="module",
        clock_id=module_id(node.path),
        clock_path="/".join(node.path),
        clock_name=node.name,
    )
    add_geometry(
        cell,
        x=f"{node.x:.1f}",
        y=f"{node.y:.1f}",
        width=f"{node.width:.1f}",
        height=f"{node.height:.1f}",
    )
    if node.is_pll and node.display_label:
        port_width = min(max(96, estimate_text_width(node.display_label) + 18), max(60, node.width - 24))
        port_height = 24
        port_x = node.x + (node.width - port_width) / 2
        port_y = node.y + (node.height - port_height) / 2
        port = add_cell(
            root,
            cell_id("pll_port", "/".join(node.path)),
            value=html.escape(node.display_label),
            style=(
                "rounded=0;whiteSpace=wrap;html=1;"
                "fillColor=#dcfce7;strokeColor=#16a34a;fontColor=#14532d;"
                "fontSize=11;align=center;verticalAlign=middle;spacing=2;"
            ),
            vertex="1",
            parent="1",
            clock_kind="pll_port_label",
            clock_parent_id=module_id(node.path),
            clock_parent_path="/".join(node.path),
        )
        add_geometry(
            port,
            x=f"{port_x:.1f}",
            y=f"{port_y:.1f}",
            width=f"{port_width:.1f}",
            height=f"{port_height:.1f}",
        )
    return node_id


def add_pin(root: ET.Element, key: str, point: tuple[float, float], color: str = "#475569") -> str:
    pin_id = cell_id("pin", key)
    x, y = point
    parts = [part for part in key.split("/") if part]
    pin_name = parts[-1] if parts else ""
    module_path = "/".join(parts[:-1])
    cell = add_cell(
        root,
        pin_id,
        value="",
        style=f"ellipse;html=1;fillColor={color};strokeColor={color};",
        vertex="1",
        parent="1",
        clock_kind="pin",
        clock_id=design_pin_id(key),
        clock_path=key,
        clock_module=module_id(tuple(parts[:-1])) if parts[:-1] else "",
        clock_module_path=module_path,
        clock_pin=pin_name,
    )
    add_geometry(cell, x=f"{x - 3:.1f}", y=f"{y - 3:.1f}", width="6", height="6")
    return pin_id


def drawio_edge_points(start: tuple[float, float], end: tuple[float, float]) -> list[tuple[float, float]]:
    sx, sy = start
    ex, ey = end
    if sx >= ex:
        mid_x = sx + 54
    else:
        mid_x = (sx + ex) / 2
    if abs(ex - sx) < 40:
        mid_x = max(sx, ex) + 54
    return [(mid_x, sy), (mid_x, ey)]


def add_edge(
    root: ET.Element,
    edge_id: str,
    source_id: str,
    target_id: str,
    label: str,
    color: str,
    start: tuple[float, float],
    end: tuple[float, float],
    waypoints: list[list[float]] | None = None,
    arrow: bool = True,
    metadata: dict[str, str] | None = None,
) -> None:
    value = "<br>".join(html.escape(line) for line in label_lines(label)) if label else ""
    arrow_style = "endArrow=block;" if arrow else "endArrow=none;endFill=0;"
    clock_attrs = metadata or {}
    cell = add_cell(
        root,
        edge_id,
        value=value,
        style=(
            "edgeStyle=orthogonalEdgeStyle;rounded=0;orthogonalLoop=1;"
            f"jettySize=auto;html=1;{arrow_style}strokeWidth=2;strokeColor={color};fontColor={color};"
            "labelBackgroundColor=#ffffff;"
        ),
        edge="1",
        parent="1",
        source=source_id,
        target=target_id,
        **clock_attrs,
    )
    geom = add_geometry(cell, relative="1")
    point_array = ET.SubElement(geom, "Array", {"as": "points"})
    route = waypoints if waypoints is not None else [list(point) for point in drawio_edge_points(start, end)]
    for x, y in route:
        ET.SubElement(point_array, "mxPoint", {"x": f"{x:.1f}", "y": f"{y:.1f}"})


def write_drawio(
    path: Path,
    rows: list[ClockRow],
    top_module: str,
    settings: dict | None = None,
    layout: dict | None = None,
) -> None:
    design = build_design(rows, top_module)
    if settings:
        design.settings.update(settings)
    # Comment rows stay in the project metadata (design.clocks) but are not drawn.
    active = [row for row in rows if not row.is_comment]
    root_node, pin_positions = build_hierarchy(active)
    by_name, _ = build_graph(active)
    physical_edges = build_physical_edges(active, by_name)
    consumed_outputs = downstream_source_keys(active)
    net_colors = color_map_for_rows(active)

    visible_nodes = [node for node in all_hier_nodes(root_node) if node.name != "__root__"]
    width = max((node.x + node.width for node in visible_nodes), default=1000) + 260
    height = max((node.y + node.height for node in visible_nodes), default=800) + 80

    mxfile = ET.Element(
        "mxfile",
        {
            "host": "app.diagrams.net",
            "agent": "Codex",
            "version": "24.0.0",
            "type": "device",
        },
    )
    diagram = ET.SubElement(
        mxfile,
        "diagram",
        {
            "id": "clock-tree",
            "name": top_module,
            "clock_tool_version": "1",
            "clock_project": json.dumps(design.to_dict(), ensure_ascii=False, separators=(",", ":")),
        },
    )
    graph = ET.SubElement(
        diagram,
        "mxGraphModel",
        {
            "dx": str(math.ceil(width)),
            "dy": str(math.ceil(height)),
            "grid": "1",
            "gridSize": "10",
            "guides": "1",
            "tooltips": "1",
            "connect": "1",
            "arrows": "1",
            "fold": "1",
            "page": "1",
            "pageScale": "1",
            "pageWidth": str(math.ceil(width)),
            "pageHeight": str(math.ceil(height)),
            "math": "0",
            "shadow": "0",
        },
    )
    mxroot = ET.SubElement(graph, "root")
    add_cell(mxroot, "0")
    add_cell(mxroot, "1", parent="0")

    container_nodes = [node for node in visible_nodes if node.children]
    leaf_nodes = [node for node in visible_nodes if not node.children]

    # Parent hierarchy boundaries stay at the back. Leaf modules are added later
    # so short div/occ connector lines do not visibly cut through the modules.
    for node in sorted(container_nodes, key=lambda item: len(item.path)):
        add_vertex(mxroot, node, design.settings)

    pin_ids = {key: cell_id("pin", key) for key in pin_positions}

    rendered_net_labels: set[str] = set()
    pending_edges = []
    for edge in physical_edges:
        start = pin_positions.get(edge.start)
        end = pin_positions.get(edge.end)
        if not start or not end:
            continue
        color = net_colors.get(edge.color_key, "#2563eb")
        label = ""
        if edge.label and edge.label_key not in rendered_net_labels:
            label = edge.label
            rendered_net_labels.add(edge.label_key)
        clock_id = stable_id("net", f"{edge.start}_to_{edge.end}_{len(pending_edges)}")
        pending_edges.append(
            (
                bool(label),
                edge.kind not in {"div", "occ"},
                pin_ids[edge.start],
                pin_ids[edge.end],
                label,
                color,
                start,
                end,
                clock_id,
                {
                    "clock_kind": "net",
                    "clock_id": clock_id,
                    "clock_source_pin": design_pin_id(edge.start),
                    "clock_target_pin": design_pin_id(edge.end),
                    "clock_source_path": edge.start,
                    "clock_target_path": edge.end,
                    "clock_names": edge.label_key,
                    "clock_net_kind": "clock_net" if edge.kind == "net" else edge.kind,
                },
            )
        )

    for row in active:
        output_key = effective_output_key(row)
        if output_key in consumed_outputs or output_key not in pin_positions:
            continue
        source_modules, _ = split_point_path(row.clock_source)
        if source_modules == ("__external__",):
            continue
        start = pin_positions[output_key]
        end = (start[0] + 86, start[1])
        terminal_key = f"{output_key}/terminal"
        pin_ids[terminal_key] = add_pin(mxroot, terminal_key, end, color="#ffffff")
        color = net_colors.get(clock_color_key(row), "#2563eb")
        clock_id = stable_id("net", f"{output_key}_to_{terminal_key}")
        pending_edges.append(
            (
                True,
                True,
                pin_ids[output_key],
                pin_ids[terminal_key],
                edge_label(row),
                color,
                start,
                end,
                clock_id,
                {
                    "clock_kind": "net",
                    "clock_id": clock_id,
                    "clock_source_pin": design_pin_id(output_key),
                    "clock_target_pin": design_pin_id(terminal_key),
                    "clock_source_path": output_key,
                    "clock_target_path": terminal_key,
                    "clock_names": row.clk_name,
                    "clock_net_kind": "terminal",
                },
            )
        )

    for key, point in pin_positions.items():
        add_pin(mxroot, key, point)

    # Branch fan-out trunks: a clock feeding several loads forks at one bus just
    # right of the source output, so every branch fans off a single near-source
    # trunk instead of hugging each individual target pin.
    edge_trunks: dict[str, float] = {}
    for source_id in {edge[2] for edge in pending_edges}:
        matching = [edge for edge in pending_edges if edge[2] == source_id]
        if len(matching) <= 1:
            continue
        trunk = matching[0][6][0] + FANOUT_BUS_OFFSET
        for edge in matching:
            edge_trunks[edge[8]] = trunk

    edge_index = 0
    layout_edges = (layout or {}).get("edges", {}) if isinstance(layout, dict) else {}

    for _, arrow, source_id, target_id, label, color, start, end, clock_id, metadata in sorted(
        [edge for edge in pending_edges if not edge[0]], key=lambda item: item[3]
    ):
        edited_points = layout_edges.get(clock_id, {}).get("points", [])
        route = edited_points[1:-1] if len(edited_points) >= 2 else route_points(start, end, edge_trunks.get(clock_id))[1:-1]
        add_edge(
            mxroot,
            f"edge_{edge_index}",
            source_id,
            target_id,
            label,
            color,
            start,
            end,
            waypoints=route,
            arrow=arrow,
            metadata=metadata,
        )
        edge_index += 1

    for _, arrow, source_id, target_id, label, color, start, end, clock_id, metadata in sorted(
        [edge for edge in pending_edges if edge[0]], key=lambda item: item[3]
    ):
        edited_points = layout_edges.get(clock_id, {}).get("points", [])
        route = edited_points[1:-1] if len(edited_points) >= 2 else route_points(start, end, edge_trunks.get(clock_id))[1:-1]
        add_edge(
            mxroot,
            f"edge_{edge_index}",
            source_id,
            target_id,
            label,
            color,
            start,
            end,
            waypoints=route,
            arrow=arrow,
            metadata=metadata,
        )
        edge_index += 1

    for node in sorted(leaf_nodes, key=lambda item: (len(item.path), "/".join(item.path))):
        add_vertex(mxroot, node, design.settings)

    ET.indent(mxfile, space="  ")
    path.write_text(
        ET.tostring(mxfile, encoding="unicode", short_empty_elements=True),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate editable draw.io clock tree diagram.")
    parser.add_argument("input", type=Path, help="Input .xlsx/.xlsm/.csv/.tsv file")
    parser.add_argument("-o", "--output", type=Path, default=Path("out/clock_tree.drawio"))
    parser.add_argument("--top-module", help="Top module name. Defaults to first hierarchy root.")
    args = parser.parse_args()

    rows = read_rows(args.input)
    if not rows:
        raise SystemExit("No clock rows found.")
    top_module = args.top_module or auto_top_module(rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_drawio(args.output, rows, top_module)
    ET.parse(args.output)
    print(f"Read {len(rows)} clocks.")
    print(f"Top module: {top_module}")
    print(f"Draw.io file written to: {args.output.resolve()}")


if __name__ == "__main__":
    main()
