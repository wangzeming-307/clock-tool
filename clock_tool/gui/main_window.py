"""Local GUI prototype for editing clock projects."""

from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

from clock_tool.core.design import ClockDesign, build_design, clock_row_from_dict, clock_row_to_dict
from clock_tool.core.frequency import compute_clock_frequencies, format_frequency_line
from clock_tool.core.graph_builder import REQUIRED_HEADERS, build_graph, div_label_from_name
from clock_tool.io.drawio_reader import read_drawio_project
from clock_tool.io.pdf_writer import write_pdf
from clock_tool.io.project_json import read_project, write_project
from clock_tool.io.table_reader import read_rows
from clock_tool.io.table_writer import TABLE_HEADERS, write_table


class ClockToolWindow(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Clock Tool")
        self.set_window_icon()
        self.geometry("1280x760")
        self.minsize(980, 560)
        self.design = ClockDesign()
        self.current_path: Path | None = None
        self.canvas_items: dict[int, str] = {}
        self.node_items: dict[str, int] = {}
        self.edge_items: dict[int, str] = {}
        self.node_tooltips: dict[str, str] = {}
        self.tooltip_window: tk.Toplevel | None = None
        self.tooltip_label: ttk.Label | None = None
        self.tooltip_node: str | None = None
        self.selected_node: str | None = None
        self.selected_nodes: set[str] = set()
        self.selected_edge: str | None = None
        self.edge_drag_index: int | None = None
        self.edge_drag_origin: list[list[float]] = []
        self.drag_start: tuple[float, float] | None = None
        self.drag_origin: dict[str, dict[str, float]] = {}
        self.resize_node: str | None = None
        self.resize_dir: str | None = None
        self.resize_origin: dict[str, float] | None = None
        self.pan_x = 40.0
        self.pan_y = 40.0
        self.zoom = 1.0
        self.pan_start: tuple[float, float] | None = None
        self.pan_origin: tuple[float, float] | None = None
        self.selection_start: tuple[float, float] | None = None
        self.selection_rect: int | None = None
        self.cell_editor: ttk.Entry | ttk.Combobox | None = None
        self.editor_cell: tuple[int, str] = (-1, "")
        self.editor_original: str = ""

        self._build_ui()
        self._set_status("Ready")

    def set_window_icon(self) -> None:
        icon_path = self.resource_path("assets/clock_tool_icon.ico")
        if not icon_path.exists():
            return
        try:
            self.iconbitmap(default=str(icon_path))
        except tk.TclError:
            pass

    def resource_path(self, relative_path: str) -> Path:
        bundle_root = getattr(sys, "_MEIPASS", None)
        if bundle_root:
            return Path(bundle_root) / relative_path
        return Path(__file__).resolve().parents[2] / relative_path

    def scaled_px(self, value: float, minimum: float = 1.0) -> float:
        return max(minimum, value * self.zoom)

    def scaled_font(self, value: float) -> int:
        return max(1, int(round(value * self.zoom)))

    def _build_ui(self) -> None:
        toolbar = ttk.Frame(self, padding=(6, 6, 6, 4))
        toolbar.pack(side=tk.TOP, fill=tk.X)
        for text, command in [
            ("New", self.new_project),
            ("Open", self.open_file),
            ("Save", self.save_project),
            ("Import", self.import_table),
            ("Add Row", self.add_clock_row),
            ("Delete Row", self.delete_clock_row),
            ("Export Table", self.export_table),
            ("Export PDF", self.export_pdf),
            ("Auto Layout", self.auto_layout),
            ("Colors", self.configure_colors),
            ("Fit", self.fit_canvas),
            ("100%", self.reset_view),
            ("Validate", self.validate_design),
        ]:
            ttk.Button(toolbar, text=text, command=command).pack(side=tk.LEFT, padx=(0, 6))

        self.details_button = ttk.Button(toolbar, text="Details ▸", command=self.toggle_side_panel)
        self.details_button.pack(side=tk.RIGHT)
        self.table_button = ttk.Button(toolbar, text="Table ▾", command=self.toggle_table_panel)
        self.table_button.pack(side=tk.RIGHT, padx=(0, 6))

        body = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True)

        table_frame = ttk.Frame(body)
        self.table = ttk.Treeview(table_frame, columns=TABLE_HEADERS, show="headings", selectmode="browse")
        for header in TABLE_HEADERS:
            self.table.heading(header, text=header)
            self.table.column(header, width=120, minwidth=70, stretch=True)
        self.table.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        table_scroll = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.table.yview)
        table_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.table.configure(yscrollcommand=table_scroll.set)
        self.table.bind("<ButtonRelease-1>", self.on_table_click)
        self.table.bind("<Double-1>", self.edit_table_cell)
        self.table.bind("<<TreeviewSelect>>", self.on_table_select)
        self.table.bind("<Insert>", lambda _event: self.add_clock_row())
        self.table.bind("<Delete>", lambda _event: self.delete_clock_row())

        diagram_frame = ttk.Frame(body)
        self.canvas = tk.Canvas(diagram_frame, bg="white", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<ButtonPress-1>", self.on_canvas_press)
        self.canvas.bind("<B1-Motion>", self.on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_canvas_release)
        self.canvas.bind("<ButtonPress-2>", self.on_pan_press)
        self.canvas.bind("<B2-Motion>", self.on_pan_drag)
        self.canvas.bind("<ButtonRelease-2>", self.on_pan_release)
        self.canvas.bind("<ButtonPress-3>", self.on_pan_press)
        self.canvas.bind("<B3-Motion>", self.on_pan_drag)
        self.canvas.bind("<ButtonRelease-3>", self.on_pan_release)
        self.canvas.bind("<MouseWheel>", self.on_canvas_zoom)
        self.canvas.bind("<Button-4>", self.on_canvas_zoom)
        self.canvas.bind("<Button-5>", self.on_canvas_zoom)
        self.canvas.bind("<Configure>", self.on_canvas_configure)
        self.canvas.bind("<Motion>", self.on_canvas_motion)
        self.canvas.bind("<Leave>", self.hide_tooltip)
        self.canvas.tag_bind("resize_handle", "<Enter>", lambda _event: self.canvas.config(cursor="sizing"))
        self.canvas.tag_bind("resize_handle", "<Leave>", lambda _event: self.canvas.config(cursor=""))

        side_frame = ttk.Frame(body, padding=6)
        ttk.Label(side_frame, text="Properties").pack(anchor=tk.W)
        self.properties = tk.Text(side_frame, height=12, width=34, wrap=tk.WORD)
        self.properties.pack(fill=tk.X, pady=(4, 10))
        ttk.Label(side_frame, text="Issues").pack(anchor=tk.W)
        self.issues = tk.Text(side_frame, width=34, wrap=tk.WORD)
        self.issues.pack(fill=tk.BOTH, expand=True, pady=(4, 0))

        body.add(table_frame, weight=2)
        body.add(diagram_frame, weight=4)

        # The table is a collapsible left panel (shown by default), and the
        # Properties/Issues panel is a collapsible right panel (hidden by
        # default); both are toggled from the toolbar to free up the diagram.
        self.body = body
        self.table_frame = table_frame
        self.table_visible = True
        self.side_frame = side_frame
        self.side_visible = False

        self.status = ttk.Label(self, anchor=tk.W, padding=(6, 4))
        self.status.pack(side=tk.BOTTOM, fill=tk.X)

    def new_project(self) -> None:
        self.design = ClockDesign()
        self.current_path = None
        self.reset_view(refresh=False)
        self.refresh_all()
        self._set_status("New project")

    def open_file(self) -> None:
        file_name = filedialog.askopenfilename(
            filetypes=[
                ("Clock files", "*.clockproj.json *.json *.csv *.tsv *.xlsx *.xlsm *.drawio"),
                ("All files", "*.*"),
            ]
        )
        if not file_name:
            return
        path = Path(file_name)
        try:
            if path.name.endswith(".clockproj.json") or path.suffix.lower() == ".json":
                self.design = read_project(path)
                self.current_path = path
            elif path.suffix.lower() == ".drawio":
                self.design = read_drawio_project(path)
                self.current_path = None
            else:
                self.design = build_design(read_rows(path))
                self.current_path = None
            self.reset_view(refresh=False)
        except Exception as exc:
            messagebox.showerror("Open failed", str(exc))
            return
        self.refresh_all()
        self._set_status(f"Opened {path}")

    def import_table(self) -> None:
        file_name = filedialog.askopenfilename(filetypes=[("Tables", "*.csv *.tsv *.xlsx *.xlsm"), ("All files", "*.*")])
        if not file_name:
            return
        try:
            self.design = build_design(read_rows(Path(file_name)), self.design.top_module if self.design.clocks else None)
        except Exception as exc:
            messagebox.showerror("Import failed", str(exc))
            return
        self.current_path = None
        self.reset_view(refresh=False)
        self.refresh_all()
        self._set_status(f"Imported {file_name}")

    def save_project(self) -> None:
        path = self.current_path
        if path is None:
            file_name = filedialog.asksaveasfilename(defaultextension=".clockproj.json", filetypes=[("Clock project", "*.clockproj.json")])
            if not file_name:
                return
            path = Path(file_name)
        write_project(path, self.design)
        self.current_path = path
        self._set_status(f"Saved {path}")

    def export_table(self) -> None:
        fmt = self._ask_table_format()
        if fmt is None:
            return
        file_name = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv"), ("Excel", "*.xlsx")])
        if file_name:
            write_table(Path(file_name), self.design, sta=(fmt == "sta"))
            label = "STA table" if fmt == "sta" else "table"
            self._set_status(f"Exported {label} {file_name}")

    def _ask_table_format(self) -> str | None:
        window = tk.Toplevel(self)
        window.title("Export Table")
        window.transient(self)
        window.resizable(False, False)
        choice: dict[str, str | None] = {"value": None}
        ttk.Label(window, text="Choose the table format to export:", padding=(14, 12, 14, 6)).pack(anchor=tk.W)
        buttons = ttk.Frame(window, padding=(14, 6, 14, 14))
        buttons.pack(fill=tk.X)

        def pick(value: str) -> None:
            choice["value"] = value
            window.destroy()

        ttk.Button(buttons, text="Original Table", command=lambda: pick("original")).pack(side=tk.LEFT)
        ttk.Button(buttons, text="STA Format", command=lambda: pick("sta")).pack(side=tk.LEFT, padx=(8, 0))
        window.bind("<Escape>", lambda _event: window.destroy())
        window.update_idletasks()
        window.grab_set()
        window.wait_window()
        return choice["value"]

    def export_pdf(self) -> None:
        file_name = filedialog.asksaveasfilename(defaultextension=".pdf", filetypes=[("PDF", "*.pdf")])
        if file_name:
            write_pdf(Path(file_name), self.design)
            self._set_status(f"Exported {file_name}")

    def auto_layout(self) -> None:
        if not self.design.clocks:
            return
        self.design = build_design(self.design.clocks, self.design.top_module)
        self.reset_view(refresh=False)
        self.refresh_all()
        self._set_status("Auto layout complete")

    def configure_colors(self) -> None:
        color_window = tk.Toplevel(self)
        color_window.title("Module Colors")
        color_window.transient(self)
        color_window.resizable(False, False)
        frame = ttk.Frame(color_window, padding=10)
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frame, text="Module type colors").grid(row=0, column=0, columnspan=3, sticky=tk.W, pady=(0, 6))
        kinds = ["top", "container", "leaf", "pll", "mux", "divider", "occ", "signal_node", "external_source", "selected"]
        for row_index, kind in enumerate(kinds, start=1):
            ttk.Label(frame, text=kind).grid(row=row_index, column=0, sticky=tk.W, padx=(0, 8), pady=2)
            preview = tk.Label(frame, width=8, relief=tk.SOLID, bg=self.module_fill_for_kind(kind))
            preview.grid(row=row_index, column=1, sticky=tk.W, padx=(0, 8))
            ttk.Button(
                frame,
                text="Choose",
                command=lambda item=kind, widget=preview: self.choose_kind_color(item, widget),
            ).grid(row=row_index, column=2, sticky=tk.W, pady=2)

        selected_row = len(kinds) + 1
        ttk.Separator(frame).grid(row=selected_row, column=0, columnspan=3, sticky=tk.EW, pady=8)
        ttk.Button(frame, text="Selected Module Color", command=self.choose_selected_node_color).grid(
            row=selected_row + 1, column=0, columnspan=3, sticky=tk.EW
        )
        ttk.Button(frame, text="Reset Colors", command=lambda: self.reset_colors(color_window)).grid(
            row=selected_row + 2, column=0, columnspan=3, sticky=tk.EW, pady=(6, 0)
        )

    def choose_kind_color(self, kind: str, preview: tk.Label) -> None:
        color = colorchooser.askcolor(color=self.module_fill_for_kind(kind), parent=self)[1]
        if not color:
            return
        self.design.settings.setdefault("module_colors", {})[kind] = color
        preview.configure(bg=color)
        self.refresh_canvas()

    def choose_selected_node_color(self) -> None:
        if not self.selected_node:
            messagebox.showinfo("Module color", "Select a module first.")
            return
        current = self.design.settings.setdefault("module_color_overrides", {}).get(self.selected_node, "#f8fafc")
        color = colorchooser.askcolor(color=current, parent=self)[1]
        if not color:
            return
        self.design.settings.setdefault("module_color_overrides", {})[self.selected_node] = color
        self.refresh_canvas()
        self.refresh_properties()

    def reset_colors(self, window: tk.Toplevel) -> None:
        self.design.settings.pop("module_colors", None)
        self.design.settings.pop("module_color_overrides", None)
        window.destroy()
        self.refresh_canvas()

    def toggle_table_panel(self) -> None:
        self.set_table_panel(not self.table_visible)

    def set_table_panel(self, visible: bool) -> None:
        if visible == self.table_visible:
            return
        if visible:
            self.body.insert(0, self.table_frame, weight=2)
            self.table_button.configure(text="Table ▾")
        else:
            self.commit_cell_editor()
            self.body.forget(self.table_frame)
            self.table_button.configure(text="Table ▸")
        self.table_visible = visible

    def toggle_side_panel(self) -> None:
        self.set_side_panel(not self.side_visible)

    def set_side_panel(self, visible: bool) -> None:
        if visible == self.side_visible:
            return
        if visible:
            self.body.add(self.side_frame, weight=1)
            self.details_button.configure(text="Details ▾")
        else:
            self.body.forget(self.side_frame)
            self.details_button.configure(text="Details ▸")
        self.side_visible = visible

    def validate_design(self) -> None:
        self.set_side_panel(True)
        self.issues.delete("1.0", tk.END)
        try:
            by_name, edges = build_graph(self.design.clocks)
        except Exception as exc:
            self.issues.insert(tk.END, f"Error: {exc}\n")
            return
        missing_master = [row.clk_name for row in self.design.clocks if row.master_clock and row.master_clock not in by_name]
        duplicate_modules = len(self.design.modules) - len({module.id for module in self.design.modules})
        self.issues.insert(tk.END, f"Info: {len(by_name)} clocks, {len(edges)} edges.\n")
        if missing_master:
            self.issues.insert(tk.END, f"Warning: missing master_clock for {', '.join(missing_master)}\n")
        if duplicate_modules:
            self.issues.insert(tk.END, f"Error: {duplicate_modules} duplicate module ids.\n")
        if not missing_master and not duplicate_modules:
            self.issues.insert(tk.END, "Info: no blocking issues found.\n")

    def row_dicts(self) -> list[dict[str, str]]:
        return [clock_row_to_dict(row) for row in self.design.clocks]

    def replace_clock_rows(self, rows: list[dict[str, str]]) -> None:
        settings = dict(self.design.settings)
        if rows:
            self.design = build_design([clock_row_from_dict(row) for row in rows], self.design.top_module)
        else:
            self.design = ClockDesign(top_module=self.design.top_module)
        self.design.settings = settings

    def next_clock_name(self) -> str:
        existing = {row.clk_name for row in self.design.clocks}
        index = 1
        while f"clk_new_{index}" in existing:
            index += 1
        return f"clk_new_{index}"

    def selected_table_index(self) -> int | None:
        selection = self.table.selection()
        if not selection:
            return None
        try:
            return int(selection[0])
        except ValueError:
            return None

    def add_clock_row(self) -> None:
        rows = self.row_dicts()
        new_name = self.next_clock_name()
        new_row = {header: "" for header in TABLE_HEADERS}
        new_row.update(
            {
                "clk_name": new_name,
                "clock_source": new_name,
                "attribute": "generated",
                "occ": "N",
            }
        )
        selected_index = self.selected_table_index()
        insert_at = len(rows) if selected_index is None else selected_index + 1
        rows.insert(insert_at, new_row)
        try:
            self.replace_clock_rows(rows)
        except (Exception, SystemExit) as exc:
            messagebox.showerror("Add row failed", str(exc))
            return
        self.refresh_all()
        row_id = str(insert_at)
        self.table.selection_set(row_id)
        self.table.focus(row_id)
        self.table.see(row_id)
        self._set_status(f"Added clock row {new_name}")

    def delete_clock_row(self) -> None:
        selected_index = self.selected_table_index()
        if selected_index is None:
            messagebox.showinfo("Delete row", "Select a clock row first.")
            return
        rows = self.row_dicts()
        if not (0 <= selected_index < len(rows)):
            return
        removed_name = rows[selected_index].get("clk_name", "")
        del rows[selected_index]
        try:
            self.replace_clock_rows(rows)
        except (Exception, SystemExit) as exc:
            messagebox.showerror("Delete row failed", str(exc))
            return
        self.refresh_all()
        if rows:
            next_index = min(selected_index, len(rows) - 1)
            row_id = str(next_index)
            self.table.selection_set(row_id)
            self.table.focus(row_id)
            self.table.see(row_id)
        self._set_status(f"Deleted clock row {removed_name or selected_index}")

    def refresh_all(self) -> None:
        self.refresh_table()
        self.refresh_canvas()
        self.refresh_properties()

    def refresh_table(self) -> None:
        self.table.delete(*self.table.get_children())
        self.table.tag_configure("comment", foreground="#94a3b8")
        for index, row in enumerate(self.design.clocks):
            data = clock_row_to_dict(row)
            tags = ("comment",) if row.is_comment else ()
            self.table.insert(
                "",
                tk.END,
                iid=str(index),
                values=[data.get(header, "") for header in TABLE_HEADERS],
                tags=tags,
            )

    def refresh_canvas(self) -> None:
        self.canvas.delete("all")
        self.canvas_items.clear()
        self.node_items.clear()
        self.edge_items.clear()
        self.node_tooltips.clear()
        self.hide_tooltip()
        nodes = self.design.layout.get("nodes", {})
        if not nodes:
            return
        module_by_id = {module.id: module for module in self.design.modules}
        frequencies = compute_clock_frequencies(self.design.clocks)
        container_ids = {module.parent for module in self.design.modules if module.parent}
        ordered_nodes = sorted(nodes.items(), key=lambda item: item[0])
        labels: list[tuple[float, float, float, float, str, str, bool]] = []
        def draw_node(node_id: str, box: dict) -> None:
            x, y = self.world_to_screen(float(box.get("x", 0)), float(box.get("y", 0)))
            w = float(box.get("width", 120)) * self.zoom
            h = float(box.get("height", 50)) * self.zoom
            module = module_by_id.get(node_id)
            is_container = node_id in container_ids
            kind = module.kind if module else "leaf"
            fill = self.module_fill(node_id, kind)
            stroke = "#2563eb" if node_id in self.selected_nodes else "#475569"
            if kind == "mux":
                # Isosceles trapezoid: wide input edge left, narrow output right.
                inset = min(h * 0.28, 26 * self.zoom)
                rect = self.canvas.create_polygon(
                    x, y,
                    x + w, y + inset,
                    x + w, y + h - inset,
                    x, y + h,
                    fill=fill,
                    outline=stroke,
                    width=2,
                    tags=("node", node_id),
                )
            else:
                dash = (max(2, int(round(6 * self.zoom))), max(1, int(round(4 * self.zoom)))) if module and module.kind == "signal_node" else None
                rect = self.canvas.create_rectangle(
                    x,
                    y,
                    x + w,
                    y + h,
                    fill=fill,
                    outline=stroke,
                    width=2,
                    dash=dash,
                    tags=("node", node_id),
                )
            label = self.module_label(module) if module else node_id.rsplit(".", 1)[-1]
            labels.append((x, y, w, h, label, node_id, is_container))
            self.canvas_items[rect] = node_id
            self.node_items[node_id] = rect

        for node_id, box in ordered_nodes:
            if node_id in container_ids:
                draw_node(node_id, box)
        edge_handles: list[tuple[str, list[list[float]]]] = []
        for edge_id, edge in self.design.layout.get("edges", {}).items():
            points = edge.get("points", [])
            if len(points) >= 2:
                flat = []
                for x, y in points:
                    flat.extend(self.world_to_screen(float(x), float(y)))
                is_selected = edge_id == self.selected_edge
                line = self.canvas.create_line(
                    *flat,
                    fill="#2563eb" if is_selected else edge.get("color") or "#334155",
                    width=max(2.0, (3.0 if is_selected else 2.0) * self.zoom),
                    arrow=tk.LAST,
                    tags=("edge", edge_id),
                )
                self.edge_items[line] = edge_id
                if is_selected:
                    edge_handles.append((edge_id, points))
        for node_id, box in ordered_nodes:
            if node_id not in container_ids:
                draw_node(node_id, box)
        for x, y, w, h, label, node_id, is_container in labels:
            module = module_by_id.get(node_id)
            if module and module.kind == "pll" and module.label:
                port_h = self.scaled_px(22)
                port_w = min(
                    max(self.scaled_px(90), self.scaled_px(len(module.label) * 7 + 18)),
                    max(1.0, w - self.scaled_px(24)),
                )
                port_x = x + (w - port_w) / 2
                port_y = y + (h - port_h) / 2
                self.canvas.create_rectangle(
                    port_x,
                    port_y,
                    port_x + port_w,
                    port_y + port_h,
                    fill="#dcfce7",
                    outline="#16a34a",
                    width=1,
                    tags=("node", node_id, "pll_port"),
                )
                self.canvas.create_text(
                    port_x + port_w / 2,
                    port_y + port_h / 2,
                    text=module.label,
                    anchor=tk.CENTER,
                    justify=tk.CENTER,
                    fill="#14532d",
                    font=("Segoe UI", self.scaled_font(9)),
                    width=max(1.0, port_w - self.scaled_px(10)),
                    tags=("node", node_id, "pll_port_label"),
                )
            if is_container or (module and module.kind == "pll"):
                label_x = x + w / 2
                label_y = y + self.scaled_px(8)
                label_anchor = tk.N
            else:
                label_x = x + w / 2
                label_y = y + h / 2
                label_anchor = tk.CENTER
            self.canvas.create_text(
                label_x,
                label_y,
                text=label,
                anchor=label_anchor,
                justify=tk.CENTER,
                fill="#0f172a",
                font=("Segoe UI", self.scaled_font(10)),
                width=max(1.0, w - self.scaled_px(16)),
                tags=("node", node_id, "node_label"),
            )
            if module and module.kind == "signal_node":
                names = [name for name in (module.label or module.name.removeprefix("sig_")).splitlines() if name]
                self.node_tooltips[node_id] = "\n".join(
                    format_frequency_line(name, frequencies.get(name)) for name in names
                )
        for node_id in self.selected_nodes:
            box = nodes.get(node_id)
            if not box:
                continue
            x, y = self.world_to_screen(float(box.get("x", 0)), float(box.get("y", 0)))
            w = float(box.get("width", 120)) * self.zoom
            h = float(box.get("height", 50)) * self.zoom
            self.canvas.create_rectangle(x, y, x + w, y + h, outline="#2563eb", width=3, tags=("node", node_id))
        # Resize handles are shown only for a single selected module.
        if len(self.selected_nodes) == 1:
            node_id = next(iter(self.selected_nodes))
            box = nodes.get(node_id)
            if box:
                self.draw_resize_handles(node_id, box)
        for edge_id, points in edge_handles:
            for index in range(1, max(1, len(points) - 1)):
                x, y = points[index]
                sx, sy = self.world_to_screen(float(x), float(y))
                size = max(4.0, 5.0 * self.zoom)
                self.canvas.create_rectangle(
                    sx - size,
                    sy - size,
                    sx + size,
                    sy + size,
                    fill="#ffffff",
                    outline="#2563eb",
                    width=2,
                    tags=("edge_handle", edge_id, f"edgepoint:{index}"),
                )

    def draw_resize_handles(self, node_id: str, box: dict) -> None:
        x, y = self.world_to_screen(float(box.get("x", 0)), float(box.get("y", 0)))
        w = float(box.get("width", 120)) * self.zoom
        h = float(box.get("height", 50)) * self.zoom
        size = max(3.0, 4.0 * self.zoom)
        positions = {
            "nw": (x, y),
            "n": (x + w / 2, y),
            "ne": (x + w, y),
            "e": (x + w, y + h / 2),
            "se": (x + w, y + h),
            "s": (x + w / 2, y + h),
            "sw": (x, y + h),
            "w": (x, y + h / 2),
        }
        for direction, (hx, hy) in positions.items():
            self.canvas.create_rectangle(
                hx - size,
                hy - size,
                hx + size,
                hy + size,
                fill="#ffffff",
                outline="#2563eb",
                width=2,
                tags=("resize_handle", node_id, f"resizedir:{direction}"),
            )

    def refresh_properties(self) -> None:
        self.properties.delete("1.0", tk.END)
        if self.selected_edge:
            edge = self.design.layout.get("edges", {}).get(self.selected_edge, {})
            net = next((item for item in self.design.nets if item.id == self.selected_edge), None)
            if net:
                self.properties.insert(
                    tk.END,
                    f"id: {net.id}\nkind: {net.kind}\nsource: {net.source}\ntarget: {net.target}\n",
                )
            if edge:
                self.properties.insert(tk.END, f"points: {edge.get('points')}\n")
            return
        if not self.selected_node:
            self.properties.insert(
                tk.END,
                f"top_module: {self.design.top_module}\nclocks: {len(self.design.clocks)}\nmodules: {len(self.design.modules)}\nselected: {len(self.selected_nodes)}\n",
            )
            return
        module = next((item for item in self.design.modules if item.id == self.selected_node), None)
        box = self.design.layout.get("nodes", {}).get(self.selected_node, {})
        if module:
            self.properties.insert(tk.END, f"id: {module.id}\nname: {module.name}\npath: {module.path}\nkind: {module.kind}\nparent: {module.parent}\n")
        if box:
            self.properties.insert(tk.END, f"x: {box.get('x')}\ny: {box.get('y')}\nwidth: {box.get('width')}\nheight: {box.get('height')}\n")
        color = self.design.settings.get("module_color_overrides", {}).get(self.selected_node)
        if color:
            self.properties.insert(tk.END, f"color: {color}\n")

    def edit_table_cell(self, event: tk.Event) -> None:
        # Kept for the double-click binding; single click already starts editing.
        self.on_table_click(event)

    def on_table_click(self, event: tk.Event) -> None:
        row_id = self.table.identify_row(event.y)
        column_id = self.table.identify_column(event.x)
        if not row_id or not column_id:
            self.commit_cell_editor()
            return
        if self.table.identify("region", event.x, event.y) != "cell":
            return
        self.begin_cell_edit(row_id, column_id)

    def commit_cell_editor(self, _event: tk.Event | None = None) -> None:
        editor = self.cell_editor
        if editor is None:
            return
        value = editor.get()
        row_index, field = self.editor_cell
        unchanged = value == self.editor_original
        self.cell_editor = None
        self.editor_cell = (-1, "")
        editor.destroy()
        # Skip the rebuild when the value did not change, so simply clicking
        # from cell to cell stays cheap.
        if not unchanged:
            self.update_clock_field(row_index, field, value)

    def cancel_cell_editor(self, _event: tk.Event | None = None) -> None:
        if self.cell_editor is None:
            return
        self.cell_editor.destroy()
        self.cell_editor = None
        self.editor_cell = (-1, "")

    def begin_cell_edit(self, row_id: str, column_id: str) -> None:
        col_index = int(column_id.removeprefix("#")) - 1
        if not (0 <= col_index < len(TABLE_HEADERS)):
            return
        field = TABLE_HEADERS[col_index]
        # Re-clicking the cell already being edited is a no-op.
        if self.cell_editor is not None and self.editor_cell == (int(row_id), field):
            return
        self.commit_cell_editor()
        bbox = self.table.bbox(row_id, column_id)
        if not bbox:
            return
        x, y, width, height = bbox
        current = self.table.set(row_id, field)
        dropdown_options = {
            "attribute": ["input", "PLL", "internal", "generated"],
            "occ": ["Y", "N"],
            "node_type": ["", "mux_start", "mux", "mux_internal", "mux_end"],
        }
        if field in dropdown_options:
            editor: ttk.Entry | ttk.Combobox = ttk.Combobox(self.table, values=dropdown_options[field])
            editor.set(current)
        else:
            editor = ttk.Entry(self.table)
            editor.insert(0, current)
            editor.select_range(0, tk.END)
        editor.place(x=x, y=y, width=width, height=height)
        editor.focus_set()
        self.cell_editor = editor
        self.editor_cell = (int(row_id), field)
        self.editor_original = current

        if isinstance(editor, ttk.Combobox):
            editor.bind("<<ComboboxSelected>>", self.commit_cell_editor)
        editor.bind("<Return>", self.commit_cell_editor)
        editor.bind("<FocusOut>", self.commit_cell_editor)
        editor.bind("<Escape>", self.cancel_cell_editor)

    def update_clock_field(self, row_index: int, field: str, value: str) -> None:
        rows = self.row_dicts()
        if not (0 <= row_index < len(rows)):
            return
        rows[row_index][field] = value
        try:
            self.replace_clock_rows(rows)
        except (Exception, SystemExit) as exc:
            messagebox.showerror("Edit failed", str(exc))
            return
        self.refresh_all()
        row_id = str(row_index)
        if self.table.exists(row_id):
            self.table.selection_set(row_id)
            self.table.focus(row_id)

    def on_table_select(self, _event: tk.Event) -> None:
        selection = self.table.selection()
        if not selection:
            return
        index = int(selection[0])
        if index < len(self.design.clocks):
            self._set_status(f"Selected clock {self.design.clocks[index].clk_name}")

    def on_canvas_press(self, event: tk.Event) -> None:
        self.hide_tooltip()
        item = self.canvas.find_withtag("current")
        if not item:
            self.start_selection(event)
            return
        tags = self.canvas.gettags(item[0])
        resize_tag = next((tag for tag in tags if tag.startswith("resizedir:")), None)
        if resize_tag and "resize_handle" in tags:
            node_id = next((tag for tag in tags if tag.startswith("mod.")), None)
            box = self.design.layout.get("nodes", {}).get(node_id, {})
            self.resize_node = node_id
            self.resize_dir = resize_tag.split(":", 1)[1]
            self.resize_origin = {
                "x": float(box.get("x", 0)),
                "y": float(box.get("y", 0)),
                "width": float(box.get("width", 120)),
                "height": float(box.get("height", 50)),
            }
            self.drag_start = (event.x, event.y)
            return
        edge_id = next((tag for tag in tags if tag.startswith("net.")), None)
        point_tag = next((tag for tag in tags if tag.startswith("edgepoint:")), None)
        if edge_id:
            self.selected_edge = edge_id
            self.selected_node = None
            self.selected_nodes = set()
            self.drag_start = (event.x, event.y)
            self.edge_drag_origin = [
                [float(point[0]), float(point[1])]
                for point in self.design.layout.get("edges", {}).get(edge_id, {}).get("points", [])
            ]
            self.edge_drag_index = int(point_tag.split(":", 1)[1]) if point_tag else None
            self.refresh_canvas()
            self.refresh_properties()
            return
        node_id = next((tag for tag in tags if tag.startswith("mod.")), None)
        if not node_id:
            self.start_selection(event)
            return
        self.selected_edge = None
        self.edge_drag_index = None
        self.edge_drag_origin = []
        self.selected_node = node_id
        if node_id not in self.selected_nodes:
            self.selected_nodes = {node_id}
        self.drag_start = (event.x, event.y)
        self.drag_origin = {}
        for selected in self.selected_nodes:
            box = self.design.layout.get("nodes", {}).get(selected, {})
            self.drag_origin[selected] = {"x": float(box.get("x", 0)), "y": float(box.get("y", 0))}
        self.refresh_canvas()
        self.refresh_properties()

    def on_canvas_drag(self, event: tk.Event) -> None:
        if self.selection_start:
            self.update_selection_rect(event.x, event.y)
            return
        if self.resize_node and self.resize_dir and self.drag_start and self.resize_origin:
            self.update_node_size(event.x, event.y)
            return
        if self.selected_edge and self.edge_drag_index is not None and self.edge_drag_origin:
            self.update_edge_point(event.x, event.y)
            return
        if not self.selected_node or not self.drag_start or not self.drag_origin:
            return
        dx = (event.x - self.drag_start[0]) / self.zoom
        dy = (event.y - self.drag_start[1]) / self.zoom
        for node_id, origin in self.drag_origin.items():
            node = self.design.layout.setdefault("nodes", {}).setdefault(node_id, {})
            node["x"] = origin["x"] + dx
            node["y"] = origin["y"] + dy
            node["locked"] = True
        self.refresh_canvas()
        self.refresh_properties()

    def on_canvas_release(self, event: tk.Event) -> None:
        if self.selection_start:
            self.finish_selection(event.x, event.y)
        self.drag_start = None
        self.drag_origin = {}
        self.edge_drag_index = None
        self.edge_drag_origin = []
        self.resize_node = None
        self.resize_dir = None
        self.resize_origin = None
        self.selection_start = None
        self.selection_rect = None

    def update_node_size(self, screen_x: float, screen_y: float) -> None:
        if not (self.resize_node and self.resize_dir and self.drag_start and self.resize_origin):
            return
        node = self.design.layout.setdefault("nodes", {}).setdefault(self.resize_node, {})
        origin = self.resize_origin
        direction = self.resize_dir
        dx = (screen_x - self.drag_start[0]) / self.zoom
        dy = (screen_y - self.drag_start[1]) / self.zoom
        min_w, min_h = 30.0, 24.0
        x, y = origin["x"], origin["y"]
        w, h = origin["width"], origin["height"]
        if "e" in direction:
            w = max(min_w, origin["width"] + dx)
        if "s" in direction:
            h = max(min_h, origin["height"] + dy)
        if "w" in direction:
            w = max(min_w, origin["width"] - dx)
            x = origin["x"] + origin["width"] - w
        if "n" in direction:
            h = max(min_h, origin["height"] - dy)
            y = origin["y"] + origin["height"] - h
        node["x"], node["y"], node["width"], node["height"] = x, y, w, h
        node["locked"] = True
        self.refresh_canvas()
        self.refresh_properties()

    def update_edge_point(self, screen_x: float, screen_y: float) -> None:
        if self.selected_edge is None or self.edge_drag_index is None:
            return
        edge = self.design.layout.setdefault("edges", {}).setdefault(self.selected_edge, {})
        points = [point[:] for point in self.edge_drag_origin]
        if not (0 <= self.edge_drag_index < len(points)):
            return
        world_x, world_y = self.screen_to_world(screen_x, screen_y)
        if len(points) == 4 and self.edge_drag_index in {1, 2}:
            points[1][0] = world_x
            points[2][0] = world_x
        else:
            points[self.edge_drag_index] = [world_x, world_y]
        edge["points"] = points
        edge["edited"] = True
        self.refresh_canvas()
        self.refresh_properties()

    def on_canvas_zoom(self, event: tk.Event) -> None:
        if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
            factor = 1.12
        else:
            factor = 1 / 1.12
        old_zoom = self.zoom
        new_zoom = min(3.0, max(0.2, old_zoom * factor))
        if new_zoom == old_zoom:
            return
        world_x, world_y = self.screen_to_world(event.x, event.y)
        self.zoom = new_zoom
        self.pan_x = event.x - world_x * self.zoom
        self.pan_y = event.y - world_y * self.zoom
        self.refresh_canvas()
        self._set_status(f"Zoom {self.zoom:.0%}")

    def on_canvas_configure(self, _event: tk.Event) -> None:
        if self.design.clocks and self.zoom == 1.0 and self.pan_x == 40.0 and self.pan_y == 40.0:
            self.fit_canvas()

    def on_canvas_motion(self, event: tk.Event) -> None:
        item = self.canvas.find_withtag("current")
        if not item:
            self.hide_tooltip()
            return
        tags = self.canvas.gettags(item[0])
        node_id = next((tag for tag in tags if tag.startswith("mod.")), "")
        text = self.node_tooltips.get(node_id)
        if not text:
            self.hide_tooltip()
            return
        self.show_tooltip(node_id, text, event.x_root + 12, event.y_root + 12)

    def show_tooltip(self, node_id: str, text: str, x: int, y: int) -> None:
        if self.tooltip_window is None:
            self.tooltip_window = tk.Toplevel(self)
            self.tooltip_window.withdraw()
            self.tooltip_window.overrideredirect(True)
            self.tooltip_label = ttk.Label(
                self.tooltip_window,
                text=text,
                justify=tk.LEFT,
                padding=(8, 5),
                relief=tk.SOLID,
                borderwidth=1,
                background="#f8fafc",
            )
            self.tooltip_label.pack()
        if self.tooltip_label is not None:
            self.tooltip_label.configure(text=text)
        self.tooltip_node = node_id
        self.tooltip_window.geometry(f"+{x}+{y}")
        self.tooltip_window.deiconify()

    def hide_tooltip(self, _event: tk.Event | None = None) -> None:
        self.tooltip_node = None
        if self.tooltip_window is not None:
            self.tooltip_window.withdraw()

    def start_selection(self, event: tk.Event) -> None:
        self.selected_node = None
        self.selected_nodes = set()
        self.selected_edge = None
        self.selection_start = (event.x, event.y)
        self.selection_rect = self.canvas.create_rectangle(
            event.x,
            event.y,
            event.x,
            event.y,
            outline="#2563eb",
            dash=(4, 3),
            width=1,
            fill="",
        )
        self.refresh_properties()

    def update_selection_rect(self, x: float, y: float) -> None:
        if self.selection_rect is None or self.selection_start is None:
            return
        self.canvas.coords(self.selection_rect, self.selection_start[0], self.selection_start[1], x, y)

    def finish_selection(self, x: float, y: float) -> None:
        if not self.selection_start:
            return
        sx, sy = self.selection_start
        x1, x2 = sorted((sx, x))
        y1, y2 = sorted((sy, y))
        wx1, wy1 = self.screen_to_world(x1, y1)
        wx2, wy2 = self.screen_to_world(x2, y2)
        selected = set()
        for node_id, box in self.design.layout.get("nodes", {}).items():
            nx1 = float(box.get("x", 0))
            ny1 = float(box.get("y", 0))
            nx2 = nx1 + float(box.get("width", 0))
            ny2 = ny1 + float(box.get("height", 0))
            if nx1 <= wx2 and nx2 >= wx1 and ny1 <= wy2 and ny2 >= wy1:
                selected.add(node_id)
        self.selected_nodes = selected
        self.selected_node = next(iter(selected), None)
        self.selected_edge = None
        self.refresh_canvas()
        self.refresh_properties()
        self._set_status(f"Selected {len(selected)} module(s)")

    def on_pan_press(self, event: tk.Event) -> None:
        self.pan_start = (event.x, event.y)
        self.pan_origin = (self.pan_x, self.pan_y)

    def on_pan_drag(self, event: tk.Event) -> None:
        if not self.pan_start or not self.pan_origin:
            return
        self.pan_x = self.pan_origin[0] + event.x - self.pan_start[0]
        self.pan_y = self.pan_origin[1] + event.y - self.pan_start[1]
        self.refresh_canvas()

    def on_pan_release(self, _event: tk.Event) -> None:
        self.pan_start = None
        self.pan_origin = None

    def world_to_screen(self, x: float, y: float) -> tuple[float, float]:
        return (x * self.zoom + self.pan_x, y * self.zoom + self.pan_y)

    def screen_to_world(self, x: float, y: float) -> tuple[float, float]:
        return ((x - self.pan_x) / self.zoom, (y - self.pan_y) / self.zoom)

    def reset_view(self, refresh: bool = True) -> None:
        self.zoom = 1.0
        self.pan_x = 40.0
        self.pan_y = 40.0
        if refresh:
            self.refresh_canvas()
            self._set_status("Zoom 100%")

    def fit_canvas(self) -> None:
        nodes = self.design.layout.get("nodes", {})
        if not nodes:
            return
        min_x = min(float(node.get("x", 0)) for node in nodes.values())
        min_y = min(float(node.get("y", 0)) for node in nodes.values())
        max_x = max(float(node.get("x", 0)) + float(node.get("width", 0)) for node in nodes.values())
        max_y = max(float(node.get("y", 0)) + float(node.get("height", 0)) for node in nodes.values())
        canvas_w = max(1, self.canvas.winfo_width() - 80)
        canvas_h = max(1, self.canvas.winfo_height() - 80)
        world_w = max(1.0, max_x - min_x)
        world_h = max(1.0, max_y - min_y)
        self.zoom = min(2.5, max(0.2, min(canvas_w / world_w, canvas_h / world_h)))
        self.pan_x = 40 - min_x * self.zoom
        self.pan_y = 40 - min_y * self.zoom
        self.refresh_canvas()
        self._set_status(f"Fit view, zoom {self.zoom:.0%}")

    def module_fill_for_kind(self, kind: str) -> str:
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
            "selected": "#bfdbfe",
        }
        return self.design.settings.get("module_colors", {}).get(kind, defaults.get(kind, "#f8fafc"))

    def module_fill(self, node_id: str, kind: str) -> str:
        overrides = self.design.settings.get("module_color_overrides", {})
        if node_id in overrides:
            return overrides[node_id]
        if node_id in self.selected_nodes:
            return self.module_fill_for_kind("selected")
        return self.module_fill_for_kind(kind)

    def module_label(self, module) -> str:
        if getattr(module, "label", ""):
            if module.kind == "pll":
                return module.name
            return module.label
        if module.kind == "divider":
            return div_label_from_name(module.name)
        if module.kind == "occ":
            return "occ"
        if module.kind == "signal_node":
            return module.name[4:] if module.name.startswith("sig_") else module.name
        return module.name

    def _set_status(self, text: str) -> None:
        self.status.configure(text=text)


def main() -> None:
    app = ClockToolWindow()
    app.mainloop()
