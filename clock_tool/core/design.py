"""Clock project model and table-to-project conversion."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

from .graph_builder import (
    ClockRow,
    HierNode,
    add_hier_parts,
    add_hier_point,
    all_hier_nodes,
    assign_input_pins,
    build_graph,
    build_physical_edges,
    row_input_point,
    div_module_path,
    effective_output_key,
    FANOUT_BUS_OFFSET,
    mark_mux_nodes,
    row_mux_module,
    inferred_input_point,
    layout_by_dependency,
    normalize_occ,
    occ_module_path,
    point_key,
    signal_module_path,
    split_point_path,
)


PROJECT_VERSION = 1


@dataclass(frozen=True)
class Module:
    id: str
    name: str
    path: str
    parent: str
    kind: str
    label: str = ""


@dataclass(frozen=True)
class Pin:
    id: str
    module: str
    name: str
    direction: str


@dataclass(frozen=True)
class Net:
    id: str
    source: str
    target: str
    clock_names: list[str]
    master_clock: str
    kind: str


@dataclass(frozen=True)
class SignalNode:
    id: str
    clock_names: list[str]
    source_net: str
    target_module: str


@dataclass(frozen=True)
class LayoutNode:
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class LayoutEdge:
    points: list[list[float]]
    color: str = ""


@dataclass
class ClockDesign:
    version: int = PROJECT_VERSION
    top_module: str = "Top"
    clocks: list[ClockRow] = field(default_factory=list)
    modules: list[Module] = field(default_factory=list)
    pins: list[Pin] = field(default_factory=list)
    nets: list[Net] = field(default_factory=list)
    signal_nodes: list[SignalNode] = field(default_factory=list)
    layout: dict[str, Any] = field(default_factory=lambda: {"nodes": {}, "edges": {}})
    settings: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "top_module": self.top_module,
            "clocks": [clock_row_to_dict(row) for row in self.clocks],
            "modules": [asdict(module) for module in self.modules],
            "pins": [asdict(pin) for pin in self.pins],
            "nets": [asdict(net) for net in self.nets],
            "signal_nodes": [asdict(signal_node) for signal_node in self.signal_nodes],
            "layout": self.layout,
            "settings": self.settings,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ClockDesign":
        version = int(payload.get("version", PROJECT_VERSION))
        if version != PROJECT_VERSION:
            raise SystemExit(f"Unsupported clock project version: {version}")
        return cls(
            version=version,
            top_module=str(payload.get("top_module") or "Top"),
            clocks=[clock_row_from_dict(item) for item in payload.get("clocks", [])],
            modules=[Module(**item) for item in payload.get("modules", [])],
            pins=[Pin(**item) for item in payload.get("pins", [])],
            nets=[Net(**item) for item in payload.get("nets", [])],
            signal_nodes=[SignalNode(**item) for item in payload.get("signal_nodes", [])],
            layout=payload.get("layout") or {"nodes": {}, "edges": {}},
            settings=payload.get("settings") or {},
        )


def clock_row_to_dict(row: ClockRow) -> dict[str, str]:
    return {
        "clk_name": row.clk_name,
        "nod_period": row.nod_period,
        "od_period": row.od_period,
        "wave": row.wave,
        "clock_source": row.clock_source,
        "master_source": row.master_source,
        "master_clock": row.master_clock,
        "attribute": row.attribute,
        "occ": row.occ,
        "define_clk_field": row.define_clk_field,
        "node_type": row.node_type,
    }


def clock_row_from_dict(payload: dict[str, Any]) -> ClockRow:
    return ClockRow(
        clk_name=str(payload.get("clk_name", "")),
        nod_period=str(payload.get("nod_period", "")),
        od_period=str(payload.get("od_period", "")),
        wave=str(payload.get("wave", "")),
        clock_source=str(payload.get("clock_source", "")),
        master_source=str(payload.get("master_source", "")),
        master_clock=str(payload.get("master_clock", "")),
        attribute=str(payload.get("attribute", "")),
        occ=normalize_occ(payload.get("occ")),
        define_clk_field=str(payload.get("define_clk_field", "")),
        node_type=str(payload.get("node_type", "")),
    )


def auto_top_module(rows: Iterable[ClockRow]) -> str:
    rows = list(rows)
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


def stable_id(prefix: str, value: str) -> str:
    safe = ".".join(part for part in value.replace("/", ".").split(".") if part)
    safe = "".join(char if char.isalnum() or char in "._-" else "_" for char in safe)
    return f"{prefix}.{safe or 'root'}"


def module_kind(path: tuple[str, ...], rows: Iterable[ClockRow], top_module: str) -> str:
    if path == ("__external__",):
        return "external_source"
    if "/".join(path) == top_module:
        return "top"
    name = path[-1].lower()
    if name.startswith("div_"):
        return "divider"
    if name.startswith("occ_"):
        return "occ"
    if name.startswith("sig_"):
        return "signal_node"
    for row in rows:
        source_module, _ = split_point_path(row.clock_source)
        if tuple(path) == row_mux_module(row):
            return "mux"
        if tuple(path) == div_module_path(row):
            return "divider"
        if tuple(path) == occ_module_path(row):
            return "occ"
        if tuple(path) == signal_module_path(row):
            return "signal_node"
        if tuple(path) == source_module and row.attribute.lower() == "pll":
            return "pll"
    return "container" if len(path) < 3 else "leaf"


def pin_id(point: str) -> str:
    return stable_id("pin", point)


def module_id(path: tuple[str, ...]) -> str:
    return stable_id("mod", "/".join(path))


def signal_module_labels(rows: Iterable[ClockRow]) -> dict[tuple[str, ...], str]:
    labels: dict[tuple[str, ...], list[str]] = {}
    for row in rows:
        names = labels.setdefault(signal_module_path(row), [])
        if row.clk_name not in names:
            names.append(row.clk_name)
    return {path: "\n".join(names) for path, names in labels.items()}


def source_leaf_label(path: str) -> str:
    parts = [part for part in path.split("/") if part]
    return parts[-1] if parts else ""


def pll_module_labels(rows: Iterable[ClockRow]) -> dict[tuple[str, ...], str]:
    labels: dict[tuple[str, ...], str] = {}
    for row in rows:
        if row.attribute.lower() != "pll":
            continue
        modules, _ = split_point_path(row.clock_source)
        labels.setdefault(modules, source_leaf_label(row.clock_source))
    return labels


def route_points(
    start: tuple[float, float],
    end: tuple[float, float],
    trunk_x: float | None = None,
) -> list[list[float]]:
    sx, sy = start
    ex, ey = end
    if trunk_x is None:
        if sx < ex:
            trunk_x = max(sx + 48, ex - 42)
        else:
            trunk_x = sx + 54
    return [[sx, sy], [trunk_x, sy], [trunk_x, ey], [ex, ey]]


def build_design(rows: list[ClockRow], top_module: str | None = None) -> ClockDesign:
    if not rows:
        raise SystemExit("No clock rows found.")
    # Comment rows (non-empty define_clk_field) are kept in design.clocks for
    # display and export, but excluded from every structural computation below.
    active = [row for row in rows if not row.is_comment]
    top = top_module or auto_top_module(active)
    by_name, _ = build_graph(active)
    input_assignments = assign_input_pins(active, by_name)

    module_paths: set[tuple[str, ...]] = set()
    pin_defs: dict[str, Pin] = {}

    def add_point(path: str, direction: str) -> None:
        modules, pin = split_point_path(path)
        for index in range(1, len(modules) + 1):
            module_paths.add(modules[:index])
        if pin:
            key = "/".join(modules + (pin,))
            pin_defs[key] = Pin(pin_id(key), module_id(modules), pin, direction)

    for row in active:
        add_point(row.clock_source, "output")
        if row.master_source:
            if row.master_clock not in by_name:
                add_point(row.master_source, "output")
            add_point(row_input_point(row, by_name, input_assignments), "input")
        if row.has_div:
            for point in ("/".join(div_module_path(row) + ("IN",)), "/".join(div_module_path(row) + ("OUT",))):
                add_point(point, "input" if point.endswith("/IN") else "output")
        if row.has_occ:
            for point in ("/".join(occ_module_path(row) + ("IN",)), "/".join(occ_module_path(row) + ("OUT",))):
                add_point(point, "input" if point.endswith("/IN") else "output")
        for point in ("/".join(signal_module_path(row) + ("IN",)), "/".join(signal_module_path(row) + ("OUT",))):
            add_point(point, "input" if point.endswith("/IN") else "output")

    signal_labels = signal_module_labels(active)
    pll_labels = pll_module_labels(active)
    modules = [
        Module(
            id=module_id(path),
            name=path[-1],
            path="/".join(path),
            parent=module_id(path[:-1]) if len(path) > 1 else "",
            kind=module_kind(path, active, top),
            label=signal_labels.get(path, pll_labels.get(path, "")),
        )
        for path in sorted(module_paths)
    ]

    physical_edges = build_physical_edges(active, by_name)
    nets = [
        Net(
            id=stable_id("net", f"{edge.start}_to_{edge.end}_{index}"),
            source=pin_id(edge.start),
            target=pin_id(edge.end),
            clock_names=[name for name in [edge.label_key] if name],
            master_clock=edge.label_key,
            kind="clock_net" if edge.kind == "net" else edge.kind,
        )
        for index, edge in enumerate(physical_edges)
    ]

    signal_nodes = build_signal_nodes(active, nets)
    layout = build_layout(active, nets)

    return ClockDesign(
        top_module=top,
        clocks=rows,
        modules=modules,
        pins=sorted(pin_defs.values(), key=lambda item: item.id),
        nets=nets,
        signal_nodes=signal_nodes,
        layout=layout,
        settings={},
    )


def build_signal_nodes(rows: list[ClockRow], nets: list[Net]) -> list[SignalNode]:
    downstream_names = {row.master_clock for row in rows if row.master_clock}
    signals = []
    for row in rows:
        if row.clk_name not in downstream_names:
            continue
        source_pin = pin_id(effective_output_key(row))
        source_net = next((net.id for net in nets if net.source == source_pin), "")
        target_module, _ = split_point_path(row.clock_source)
        signals.append(
            SignalNode(
                id=stable_id("sig", row.clk_name),
                clock_names=[row.clk_name],
                source_net=source_net,
                target_module=module_id(target_module),
            )
        )
    return signals


def build_layout(rows: list[ClockRow], nets: list[Net]) -> dict[str, Any]:
    root = HierNode("__root__", ())
    by_name = {row.clk_name: row for row in rows}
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
            if row.master_clock not in by_name:
                add_hier_point(root, row.master_source, side="output")
            add_hier_point(root, row_input_point(row, by_name, input_assignments), is_pll=is_pll, side="input")

    mark_mux_nodes(root, rows)
    pin_positions = layout_by_dependency(root, rows)
    nodes = {
        module_id(node.path): asdict(LayoutNode(node.x, node.y, node.width, node.height))
        for node in all_hier_nodes(root)
        if node.name != "__root__"
    }
    edges = {}
    # Resolve nets back to layout pins through a reverse map of pin ids. The
    # naive "pin." + dot/slash surgery cannot be used because pin_id() sanitizes
    # characters such as "*" (e.g. ClkT* -> ClkT_), which would silently drop
    # every edge whose pin path contains them.
    key_by_pin = {pin_id(key): key for key in pin_positions}
    net_points: dict[str, tuple[tuple[float, float], tuple[float, float]]] = {}
    for net in nets:
        start = pin_positions.get(key_by_pin.get(net.source, ""))
        end = pin_positions.get(key_by_pin.get(net.target, ""))
        if start and end:
            net_points[net.id] = (start, end)
    net_trunks: dict[str, float] = {}
    nets_by_source: dict[str, list[Net]] = {}
    for net in nets:
        if net.id in net_points:
            nets_by_source.setdefault(net.source, []).append(net)
    for group in nets_by_source.values():
        if len(group) <= 1:
            continue
        trunk = net_points[group[0].id][0][0] + FANOUT_BUS_OFFSET
        for net in group:
            net_trunks[net.id] = trunk
    for net in nets:
        if net.id in net_points:
            start, end = net_points[net.id]
            points = route_points(start, end, net_trunks.get(net.id))
            edges[net.id] = asdict(LayoutEdge(points=points))
    return {"nodes": nodes, "edges": edges}
