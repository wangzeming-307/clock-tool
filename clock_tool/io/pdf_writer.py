"""Minimal vector PDF export for clock diagrams."""

from __future__ import annotations

import math
from pathlib import Path

from clock_tool.core.design import ClockDesign, Module
from clock_tool.core.graph_builder import div_label_from_name


def write_pdf(path: Path, design: ClockDesign) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    nodes = design.layout.get("nodes", {})
    edges = design.layout.get("edges", {})
    if not nodes:
        raise ValueError("No layout is available for PDF export.")

    min_x = min(float(node.get("x", 0)) for node in nodes.values())
    min_y = min(float(node.get("y", 0)) for node in nodes.values())
    max_x = max(float(node.get("x", 0)) + float(node.get("width", 0)) for node in nodes.values())
    max_y = max(float(node.get("y", 0)) + float(node.get("height", 0)) for node in nodes.values())
    for edge in edges.values():
        for x, y in edge.get("points", []):
            min_x = min(min_x, float(x))
            min_y = min(min_y, float(y))
            max_x = max(max_x, float(x))
            max_y = max(max_y, float(y))

    margin = 36.0
    page_w = max(300.0, max_x - min_x + margin * 2)
    page_h = max(300.0, max_y - min_y + margin * 2)

    def tx(x: float) -> float:
        return x - min_x + margin

    def ty(y: float) -> float:
        return page_h - (y - min_y + margin)

    module_by_id = {module.id: module for module in design.modules}
    container_ids = {module.parent for module in design.modules if module.parent}
    content: list[str] = ["1 w", "1 1 1 rg 0 0 0 RG"]

    def draw_node(node_id: str, box: dict) -> None:
        module = module_by_id.get(node_id)
        x = float(box.get("x", 0))
        y = float(box.get("y", 0))
        w = float(box.get("width", 120))
        h = float(box.get("height", 50))
        fill = module_fill(design, node_id, module)
        stroke = "#475569"
        dashed = bool(module and module.kind == "signal_node")
        content.append("q")
        content.append(f"{pdf_color(fill, fill=True)} {pdf_color(stroke, fill=False)}")
        if module and module.kind == "mux":
            # Isosceles trapezoid: wide input edge left, narrow output right.
            inset = min(h * 0.28, 26.0)
            corners = [(x, y), (x + w, y + inset), (x + w, y + h - inset), (x, y + h)]
            path = f"{fmt(tx(corners[0][0]))} {fmt(ty(corners[0][1]))} m " + " ".join(
                f"{fmt(tx(cx))} {fmt(ty(cy))} l" for cx, cy in corners[1:]
            ) + " h B"
            content.append(path)
        else:
            if dashed:
                content.append("[6 4] 0 d")
            content.append(f"{fmt(tx(x))} {fmt(ty(y + h))} {fmt(w)} {fmt(h)} re B")
        content.append("Q")

        label = module_label(module, node_id)
        if module and module.kind == "pll" and module.label:
            port_w = min(max(96.0, len(module.label) * 7.0 + 18.0), max(60.0, w - 24.0))
            port_h = 24.0
            port_x = x + (w - port_w) / 2.0
            port_y = y + (h - port_h) / 2.0
            content.append("q")
            content.append(f"{pdf_color('#dcfce7', fill=True)} {pdf_color('#16a34a', fill=False)}")
            content.append(f"{fmt(tx(port_x))} {fmt(ty(port_y + port_h))} {fmt(port_w)} {fmt(port_h)} re B")
            content.append("Q")
            draw_text(module.label, port_x + port_w / 2.0, port_y + port_h / 2.0, 9, "#14532d", port_w - 8, center=True)

        if node_id in container_ids or (module and module.kind == "pll"):
            draw_text(label, x + w / 2.0, y + 10.0, 10, "#0f172a", w - 16, top=True)
        else:
            draw_text(label, x + w / 2.0, y + h / 2.0, 10, "#0f172a", w - 16, center=True)

    def draw_edge(edge: dict) -> None:
        points = [(float(x), float(y)) for x, y in edge.get("points", [])]
        if len(points) < 2:
            return
        color = edge.get("color") or "#334155"
        content.append("q")
        content.append(f"2 w {pdf_color(color, fill=False)}")
        first = points[0]
        content.append(f"{fmt(tx(first[0]))} {fmt(ty(first[1]))} m")
        for point in points[1:]:
            content.append(f"{fmt(tx(point[0]))} {fmt(ty(point[1]))} l")
        content.append("S")
        draw_arrow(points[-2], points[-1], color)
        content.append("Q")

    def draw_arrow(start: tuple[float, float], end: tuple[float, float], color: str) -> None:
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        length = math.hypot(dx, dy)
        if length <= 0:
            return
        ux, uy = dx / length, dy / length
        size = 7.0
        left = (end[0] - ux * size - uy * size * 0.45, end[1] - uy * size + ux * size * 0.45)
        right = (end[0] - ux * size + uy * size * 0.45, end[1] - uy * size - ux * size * 0.45)
        content.append(pdf_color(color, fill=True))
        content.append(
            f"{fmt(tx(end[0]))} {fmt(ty(end[1]))} m "
            f"{fmt(tx(left[0]))} {fmt(ty(left[1]))} l "
            f"{fmt(tx(right[0]))} {fmt(ty(right[1]))} l h f"
        )

    def draw_text(
        text: str,
        x: float,
        y: float,
        size: int,
        color: str,
        width: float,
        center: bool = False,
        top: bool = False,
    ) -> None:
        lines = text.splitlines() or [""]
        line_h = size * 1.18
        if top:
            start_y = y + size
        elif center:
            start_y = y - (len(lines) - 1) * line_h / 2.0 + size * 0.35
        else:
            start_y = y
        content.append("q")
        content.append(pdf_color(color, fill=True))
        content.append(f"/F1 {size} Tf")
        for index, line in enumerate(lines):
            clipped = fit_text(line, width, size)
            text_w = len(clipped) * size * 0.52
            line_x = x - text_w / 2.0
            line_y = start_y + index * line_h
            content.append(f"BT 1 0 0 1 {fmt(tx(line_x))} {fmt(ty(line_y))} Tm ({pdf_escape(clipped)}) Tj ET")
        content.append("Q")

    for node_id, box in sorted(nodes.items()):
        if node_id in container_ids:
            draw_node(node_id, box)
    for edge in edges.values():
        draw_edge(edge)
    for node_id, box in sorted(nodes.items()):
        if node_id not in container_ids:
            draw_node(node_id, box)

    pdf_bytes = build_pdf("\n".join(content).encode("latin-1", errors="replace"), page_w, page_h)
    path.write_bytes(pdf_bytes)


def module_fill(design: ClockDesign, node_id: str, module: Module | None) -> str:
    overrides = design.settings.get("module_color_overrides", {})
    if node_id in overrides:
        return str(overrides[node_id])
    kind = module.kind if module else "leaf"
    defaults = {
        "top": "#dbeafe",
        "container": "#eef2ff",
        "leaf": "#f8fafc",
        "pll": "#fef3c7",
        "mux": "#ede9fe",
        "divider": "#fefce8",
        "occ": "#e2e8f0",
        "signal_node": "#f8fafc",
        "external_source": "#f1f5f9",
    }
    return str(design.settings.get("module_colors", {}).get(kind, defaults.get(kind, "#f8fafc")))


def module_label(module: Module | None, node_id: str) -> str:
    if module is None:
        return node_id.rsplit(".", 1)[-1]
    if module.kind == "divider":
        return div_label_from_name(module.name)
    if module.kind == "occ":
        return "occ"
    if module.kind == "signal_node":
        return module.label or module.name.removeprefix("sig_")
    return module.name


def fit_text(text: str, width: float, size: int) -> str:
    max_chars = max(1, int(width / max(1.0, size * 0.52)))
    if len(text) <= max_chars:
        return text
    if max_chars <= 1:
        return text[:1]
    return text[: max_chars - 1] + "~"


def pdf_color(color: str, fill: bool) -> str:
    color = (color or "#000000").lstrip("#")
    if len(color) != 6:
        color = "000000"
    r = int(color[0:2], 16) / 255.0
    g = int(color[2:4], 16) / 255.0
    b = int(color[4:6], 16) / 255.0
    op = "rg" if fill else "RG"
    return f"{fmt(r)} {fmt(g)} {fmt(b)} {op}"


def pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def fmt(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".")


def build_pdf(content: bytes, width: float, height: float) -> bytes:
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {fmt(width)} {fmt(height)}] "
            f"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ).encode("ascii"),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(content)).encode("ascii") + b" >>\nstream\n" + content + b"\nendstream",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode("ascii"))
        output.extend(obj)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(output)
