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
    build_graph,
    build_physical_edges,
    div_module_path,
    effective_output_key,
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
        if tuple(path) == div_module_path(row):
            return "divider"
        if tuple(path) == occ_module_path(row):
            return "occ"
        if tuple(path) == signal_module_path(row):
            return "signal_node"
        source_module, _ = split_point_path(row.clock_source)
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
    top = top_module or auto_top_module(rows)
    by_name, _ = build_graph(rows)

    module_paths: set[tuple[str, ...]] = set()
    pin_defs: dict[str, Pin] = {}

    def add_point(path: str, direction: str) -> None:
        modules, pin = split_point_path(path)
        for index in range(1, len(modules) + 1):
            module_paths.add(modules[:index])
        if pin:
            key = "/".join(modules + (pin,))
            pin_defs[key] = Pin(pin_id(key), module_id(modules), pin, direction)

    for row in rows:
        add_point(row.clock_source, "output")
        if row.master_source:
            if row.master_clock not in by_name:
                add_point(row.master_source, "output")
            add_point(inferred_input_point(row.clock_source), "input")
        if row.has_div:
            for point in ("/".join(div_module_path(row) + ("IN",)), "/".join(div_module_path(row) + ("OUT",))):
                add_point(point, "input" if point.endswith("/IN") else "output")
        if row.has_occ:
            for point in ("/".join(occ_module_path(row) + ("IN",)), "/".join(occ_module_path(row) + ("OUT",))):
                add_point(point, "input" if point.endswith("/IN") else "output")
        for point in ("/".join(signal_module_path(row) + ("IN",)), "/".join(signal_module_path(row) + ("OUT",))):
            add_point(point, "input" if point.endswith("/IN") else "output")

    signal_labels = signal_module_labels(rows)
    pll_labels = pll_module_labels(rows)
    modules = [
        Module(
            id=module_id(path),
            name=path[-1],
            path="/".join(path),
            parent=module_id(path[:-1]) if len(path) > 1 else "",
            kind=module_kind(path, rows, top),
            label=signal_labels.get(path, pll_labels.get(path, "")),
        )
        for path in sorted(module_paths)
    ]

    physical_edges = build_physical_edges(rows, by_name)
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

    signal_nodes = build_signal_nodes(rows, nets)
    layout = build_layout(rows, nets)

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
            if row.master_clock not in {clock.clk_name for clock in rows}:
                add_hier_point(root, row.master_source, side="output")
            add_hier_point(root, inferred_input_point(row.clock_source), is_pll=is_pll, side="input")

    pin_positions = layout_by_dependency(root, rows)
    nodes = {
        module_id(node.path): asdict(LayoutNode(node.x, node.y, node.width, node.height))
        for node in all_hier_nodes(root)
        if node.name != "__root__"
    }
    edges = {}
    net_points: dict[str, tuple[tuple[float, float], tuple[float, float]]] = {}
    for net in nets:
        source_key = net.source.removeprefix("pin.").replace(".", "/")
        target_key = net.target.removeprefix("pin.").replace(".", "/")
        start = pin_positions.get(source_key)
        end = pin_positions.get(target_key)
        if start and end:
            net_points[net.id] = (start, end)
    source_trunks: dict[str, float] = {}
    for source in {net.source for net in nets}:
        target_xs = [net_points[net.id][1][0] for net in nets if net.source == source and net.id in net_points]
        starts = [net_points[net.id][0] for net in nets if net.source == source and net.id in net_points]
        if len(target_xs) > 1 and starts:
            sx = starts[0][0]
            source_trunks[source] = max(sx + 48, min(target_xs) - 42)
    for net in nets:
        if net.id in net_points:
            start, end = net_points[net.id]
            points = route_points(start, end, source_trunks.get(net.source))
            edges[net.id] = asdict(LayoutEdge(points=points))
    return {"nodes": nodes, "edges": edges}
