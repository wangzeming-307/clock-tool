from __future__ import annotations

import py_compile
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from clock_tool.core.design import build_design
from clock_tool.core.frequency import compute_clock_frequencies
from clock_tool.core.graph_builder import HierNode, display_node_label
from clock_tool.io.drawio_writer import write_drawio
from clock_tool.io.pdf_writer import write_pdf
from clock_tool.io.table_reader import read_rows


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample_clocks.csv"
CLI = ROOT / "clk_tool.py"


class PhaseFourToSevenWorkflowTests(unittest.TestCase):
    def test_drawio_to_table_exports_xlsx(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            drawio = Path(temp_dir) / "clock_tree.drawio"
            xlsx_out = Path(temp_dir) / "from_drawio.xlsx"
            subprocess.run(
                [sys.executable, str(CLI), "table-to-drawio", str(SAMPLE), "-o", str(drawio), "--top-module", "PhyTop"],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )
            subprocess.run(
                [sys.executable, str(CLI), "drawio-to-table", str(drawio), "-o", str(xlsx_out)],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )

            self.assertEqual(read_rows(SAMPLE), read_rows(xlsx_out))

    def test_gui_and_packaging_sources_compile(self) -> None:
        for path in [
            ROOT / "clk_gui.py",
            ROOT / "clock_tool" / "app.py",
            ROOT / "clock_tool" / "gui" / "main_window.py",
        ]:
            py_compile.compile(str(path), doraise=True)

    def test_cli_help_lists_reverse_and_gui_related_commands(self) -> None:
        result = subprocess.run(
            [sys.executable, str(CLI), "--help"],
            cwd=ROOT,
            check=True,
            text=True,
            capture_output=True,
        )
        self.assertIn("drawio-to-table", result.stdout)
        self.assertIn("drawio-to-project", result.stdout)
        self.assertIn("table-to-pdf", result.stdout)

    def test_gui_exports_pdf_instead_of_drawio_button(self) -> None:
        source = (ROOT / "clock_tool" / "gui" / "main_window.py").read_text(encoding="utf-8")
        self.assertIn("Export PDF", source)
        self.assertNotIn("Export Draw.io", source)

    def test_clock_frequency_propagates_from_sources_and_dividers(self) -> None:
        frequencies = compute_clock_frequencies(read_rows(SAMPLE))
        self.assertEqual(3200, frequencies["phy_x2_clk"].nod)
        self.assertEqual(800, frequencies["dfi_clk"].nod)
        self.assertEqual(800, frequencies["dfi_lclk"].nod)

    def test_pdf_export_writes_pdf_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            pdf = Path(temp_dir) / "clock_tree.pdf"
            design = build_design(read_rows(SAMPLE), "PhyTop")
            write_pdf(pdf, design)
            data = pdf.read_bytes()
            self.assertTrue(data.startswith(b"%PDF-1.4"))
            self.assertIn(b"%%EOF", data)

    def test_project_module_colors_apply_to_drawio_export(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            drawio = Path(temp_dir) / "colored.drawio"
            design = build_design(read_rows(SAMPLE), "PhyTop")
            design.settings["module_colors"] = {"pll": "#123456"}
            write_drawio(drawio, design.clocks, design.top_module, settings=design.settings)

            root = ET.parse(drawio).getroot()
            pll_cells = [
                cell
                for cell in root.findall(".//mxCell")
                if cell.attrib.get("clock_kind") == "module"
                and cell.attrib.get("clock_path", "").endswith("pll0")
            ]
            self.assertTrue(any("fillColor=#123456" in cell.attrib.get("style", "") for cell in pll_cells))

    def test_auto_layout_has_no_overlapping_sibling_modules(self) -> None:
        design = build_design(read_rows(SAMPLE), "PhyTop")
        modules = {module.id: module for module in design.modules}
        nodes = design.layout["nodes"]
        by_parent: dict[str, list[str]] = {}
        for module_id, module in modules.items():
            if module_id in nodes and module.parent:
                by_parent.setdefault(module.parent, []).append(module_id)

        def overlaps(left_id: str, right_id: str) -> bool:
            left = nodes[left_id]
            right = nodes[right_id]
            left_x2 = left["x"] + left["width"]
            left_y2 = left["y"] + left["height"]
            right_x2 = right["x"] + right["width"]
            right_y2 = right["y"] + right["height"]
            return left["x"] < right_x2 and left_x2 > right["x"] and left["y"] < right_y2 and left_y2 > right["y"]

        collisions = []
        for siblings in by_parent.values():
            for index, left_id in enumerate(siblings):
                for right_id in siblings[index + 1 :]:
                    if overlaps(left_id, right_id):
                        collisions.append((left_id, right_id))
        self.assertEqual([], collisions)

    def test_external_source_is_placed_left_of_top_module(self) -> None:
        design = build_design(read_rows(SAMPLE), "PhyTop")
        nodes = design.layout["nodes"]
        external = nodes["mod.__external__"]
        top = nodes["mod.PhyTop"]
        self.assertLess(external["x"] + external["width"], top["x"])

    def test_signal_modules_merge_when_physical_path_matches(self) -> None:
        design = build_design(read_rows(SAMPLE), "PhyTop")
        signal_modules = [module for module in design.modules if module.kind == "signal_node"]
        self.assertEqual(17, len(signal_modules))
        self.assertTrue(any(module.label == "dfi_clk\npll1_dfi_clk" for module in signal_modules))

    def test_generated_chain_modules_are_lifted_above_physical_leaf_parent(self) -> None:
        design = build_design(read_rows(SAMPLE), "PhyTop")
        generated = [
            module
            for module in design.modules
            if module.kind in {"divider", "occ", "signal_node"}
            and module.path.startswith("PhyTop/ClkReset/ClkSwitchDfi/")
        ]
        self.assertTrue(generated)
        self.assertTrue(all(module.parent == "mod.PhyTop.ClkReset.ClkSwitchDfi" for module in generated))
        self.assertFalse(any("/ClkDiv/" in module.path or "/ClkDivByp/" in module.path for module in generated))

    def test_generated_chain_modules_have_internal_links(self) -> None:
        design = build_design(read_rows(SAMPLE), "PhyTop")
        links = {
            (net.kind, net.source, net.target)
            for net in design.nets
            if net.kind in {"div", "occ", "signal"}
        }
        self.assertIn(
            (
                "div",
                "pin.PhyTop.ClkReset.ClkSwitchDfi.ClkDiv.ClkT.Q",
                "pin.PhyTop.ClkReset.ClkSwitchDfi.div_4_PhyTop_ClkReset_ClkSwitchDfi_ClkDiv_ClkT_Q.IN",
            ),
            links,
        )
        self.assertIn(
            (
                "occ",
                "pin.PhyTop.ClkReset.ClkSwitchDfi.div_4_PhyTop_ClkReset_ClkSwitchDfi_ClkDiv_ClkT_Q.OUT",
                "pin.PhyTop.ClkReset.ClkSwitchDfi.occ_div_4_PhyTop_ClkReset_ClkSwitchDfi_ClkDiv_ClkT_Q.IN",
            ),
            links,
        )
        self.assertEqual(len(links), sum(1 for net in design.nets if net.kind in {"div", "occ", "signal"}))

    def test_unloaded_external_inputs_do_not_create_lines(self) -> None:
        design = build_design(read_rows(SAMPLE), "PhyTop")
        external_nets = [
            net for net in design.nets if "DFT_CLK" in net.source + net.target or "OCC_CLK" in net.source + net.target
        ]
        self.assertEqual([], external_nets)
        self.assertTrue(
            any(
                net.source == "pin.__external__.sig_external___clk_pll.OUT"
                and net.target == "pin.PhyTop.ClkReset.pll0.IN"
                for net in design.nets
            )
        )

    def test_pll_modules_display_source_output_pin(self) -> None:
        design = build_design(read_rows(SAMPLE), "PhyTop")
        pll_labels = {module.path: module.label for module in design.modules if module.kind == "pll"}
        self.assertEqual("PLL0_CLK_OUT", pll_labels["PhyTop/ClkReset/pll0"])
        self.assertEqual("PLL1_CLK_OUT", pll_labels["PhyTop/ClkReset/pll1"])
        self.assertFalse(any(module.path.endswith("/PLL0_CLK") for module in design.modules))
        node = HierNode("pll0", ("PhyTop", "ClkReset", "pll0"), is_pll=True, display_label="PLL0_CLK_OUT")
        self.assertEqual("pll0", display_node_label(node))

    def test_drawio_pll_port_label_uses_inner_green_box(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            drawio = Path(temp_dir) / "pll_port.drawio"
            design = build_design(read_rows(SAMPLE), "PhyTop")
            write_drawio(drawio, design.clocks, design.top_module)
            root = ET.parse(drawio).getroot()
            port_cells = [
                cell
                for cell in root.findall(".//mxCell")
                if cell.attrib.get("clock_kind") == "pll_port_label"
                and cell.attrib.get("value") == "PLL0_CLK_OUT"
            ]
            self.assertTrue(port_cells)
            self.assertTrue(any("fillColor=#dcfce7" in cell.attrib.get("style", "") for cell in port_cells))

    def test_layout_edges_use_orthogonal_fanout_routes(self) -> None:
        design = build_design(read_rows(SAMPLE), "PhyTop")
        source = "pin.PhyTop.ClkReset.sig_PhyTop_ClkReset_div_1_PhyTop_ClkReset_ClkSwitch_U_OR_OUT_OUT.OUT"
        fanout = {
            net.target: design.layout["edges"][net.id]["points"]
            for net in design.nets
            if net.source == source
        }
        self.assertGreater(len(fanout), 1)
        self.assertTrue(all(len(points) == 4 for points in fanout.values()))

        # The whole fan-out forks at one shared trunk (a single bus)...
        routes = list(fanout.values())
        trunks = {points[1][0] for points in routes}
        self.assertEqual(1, len(trunks))
        trunk_x = next(iter(trunks))
        # ...placed next to the source output, not next to the far-spread
        # targets: the trunk hugs the source x and stays left of every target.
        source_x = routes[0][0][0]
        self.assertLess(trunk_x - source_x, 60)
        self.assertTrue(all(trunk_x < points[3][0] for points in routes))

    def test_layout_keeps_edges_with_sanitized_pin_chars(self) -> None:
        # Pin paths containing characters that pin_id() sanitizes (e.g. "*" in
        # ClkT*) must still resolve back to layout pins; a naive string round
        # trip drops every such edge, leaving the fan-out unconnected.
        table = "\n".join(
            [
                "clk_name,nod_period,od_period,wave,clock_source,master_source,master_clock,attribute,occ",
                "ref_in,1250,1250,,CLK_IN,,,input,",
                "pll_clk,3000,3000,,Top/Pll/PLL_CLK_OUT,CLK_IN,ref_in,PLL,",
                "x2_clk,,,-div 1 -comb,Top/ClkSwitch/U_OR/Z,Top/Pll/PLL_CLK_OUT,pll_clk,internal,",
                "a_clk,,,-div 4,Top/ClkDivA/ClkT*/Q,Top/ClkSwitch/U_OR/Z,x2_clk,internal,",
                "b_clk,,,-div 2,Top/ClkDivB/ClkT*/Q,Top/ClkSwitch/U_OR/Z,x2_clk,internal,",
            ]
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "star.csv"
            csv_path.write_text(table + "\n", encoding="utf-8")
            design = build_design(read_rows(csv_path), "Top")
        edges = design.layout["edges"]
        clock_nets = [net for net in design.nets if net.kind == "clock_net"]
        self.assertTrue(clock_nets)
        # Every clock net (including the two into ClkT* dividers) is laid out.
        self.assertTrue(all(net.id in edges for net in clock_nets))

    def test_sta_table_export_drops_attribute_occ_and_adds_define_column(self) -> None:
        import csv as _csv
        from clock_tool.io.table_writer import write_table

        design = build_design(read_rows(SAMPLE), "PhyTop")
        with tempfile.TemporaryDirectory() as temp_dir:
            sta_path = Path(temp_dir) / "sta.csv"
            write_table(sta_path, design, sta=True)
            rows = list(_csv.reader(sta_path.open(encoding="utf-8")))

        header = rows[0]
        self.assertEqual(header[0], "define_clk_field")
        self.assertEqual(header[-1], "USER_GROUP")
        self.assertNotIn("attribute", header)
        self.assertNotIn("occ", header)
        self.assertEqual(
            header[1:-1],
            ["clk_name", "nod_period", "od_period", "wave", "clock_source", "master_source", "master_clock"],
        )
        # The leading define column and trailing USER_GROUP column are blank.
        self.assertTrue(all(row[0] == "" for row in rows[1:]))
        self.assertTrue(all(row[-1] == "" for row in rows[1:]))
        self.assertTrue(all(len(row) == len(header) for row in rows[1:]))

        # PLL rows have their master_clock / master_source cleared.
        master_clock_idx = header.index("master_clock")
        master_source_idx = header.index("master_source")
        clk_name_idx = header.index("clk_name")
        pll_names = {row.clk_name for row in design.clocks if row.attribute.lower() == "pll"}
        self.assertTrue(pll_names)
        for data_row in rows[1:]:
            if data_row[clk_name_idx] in pll_names:
                self.assertEqual(data_row[master_clock_idx], "")
                self.assertEqual(data_row[master_source_idx], "")

    def test_sta_export_collapses_mux_chains(self) -> None:
        import csv as _csv
        from clock_tool.io.table_writer import write_table

        table = "\n".join(
            [
                "define_clk_field,clk_name,nod_period,od_period,wave,clock_source,master_source,master_clock,attribute,occ,node_type",
                ",ref,1000,1000,,CLK_IN,,,input,,",
                ",src_clk,,,,Top/Src/OUT,CLK_IN,ref,internal,,mux_start",
                ",muxA_out,,,,Top/MuxA/U_OR/Z,Top/Src/OUT,src_clk,internal,,mux",
                ",div_clk,,,-div 2,Top/Div/ClkT*/Q,Top/MuxA/U_OR/Z,muxA_out,internal,,mux_internal",
                ",muxB_out,,,,Top/MuxB/U_OR/Z,Top/Div/ClkT*/Q,div_clk,internal,,mux",
                ",final_clk,,,,Top/Out/Z,Top/MuxB/U_OR/Z,muxB_out,internal,,mux_end",
            ]
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "mux.csv"
            csv_path.write_text(table + "\n", encoding="utf-8")
            design = build_design(read_rows(csv_path), "Top")
            # The diagram ignores node_type: mux modules are still built.
            self.assertIn("Top/MuxA/U_OR", {module.path for module in design.modules})

            sta_path = Path(temp_dir) / "mux_sta.csv"
            write_table(sta_path, design, sta=True)
            rows = list(_csv.DictReader(sta_path.open(encoding="utf-8")))

        self.assertNotIn("node_type", rows[0].keys())
        names = [row["clk_name"] for row in rows]
        # mux clocks are dropped; the rest remain.
        self.assertEqual(names, ["ref", "src_clk", "div_clk", "final_clk"])
        by_name = {row["clk_name"]: row for row in rows}
        # div_clk traces past muxA_out to the mux_start.
        self.assertEqual(by_name["div_clk"]["master_clock"], "src_clk")
        self.assertEqual(by_name["div_clk"]["master_source"], "Top/Src/OUT")
        # final_clk (mux_end) traces past muxB_out and stops at the mux_internal.
        self.assertEqual(by_name["final_clk"]["master_clock"], "div_clk")
        self.assertEqual(by_name["final_clk"]["master_source"], "Top/Div/ClkT*/Q")

    def test_mux_modules_use_trapezoid_and_distinct_kind(self) -> None:
        table = "\n".join(
            [
                "clk_name,nod_period,od_period,wave,clock_source,master_source,master_clock,attribute,occ,node_type",
                "ref,1000,1000,,CLK_IN,,,input,,",
                "src_clk,,,,Top/Src/OUT,CLK_IN,ref,internal,,mux_start",
                "mux_out,,,,Top/CKMUX/U_OR/Z,Top/Src/OUT,src_clk,internal,,mux",
                "final_clk,,,,Top/FinalBlk/Buf/OUT,Top/CKMUX/U_OR/Z,mux_out,internal,,mux_end",
            ]
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "mux.csv"
            csv_path.write_text(table + "\n", encoding="utf-8")
            design = build_design(read_rows(csv_path), "Top")
            kinds = {module.path: module.kind for module in design.modules}
            # The mux module is CKMUX (the mux row's source, and also the
            # mux_end's master_source).
            self.assertEqual(kinds.get("Top/CKMUX/U_OR"), "mux")
            # mux_end's own clock_source is the endpoint, not a mux.
            self.assertNotEqual(kinds.get("Top/FinalBlk/Buf"), "mux")
            self.assertNotEqual(kinds.get("Top/Src"), "mux")

            drawio = Path(temp_dir) / "mux.drawio"
            write_drawio(drawio, design.clocks, design.top_module)
            root = ET.parse(drawio).getroot()
            trapezoids = [
                cell
                for cell in root.findall(".//mxCell")
                if cell.attrib.get("clock_kind") == "module"
                and "shape=trapezoid" in cell.attrib.get("style", "")
            ]
            self.assertEqual(
                {cell.attrib.get("clock_path") for cell in trapezoids},
                {"Top/CKMUX/U_OR"},
            )

    def test_comment_rows_excluded_from_diagram_but_kept_in_clocks(self) -> None:
        table = "\n".join(
            [
                "define_clk_field,clk_name,nod_period,od_period,wave,clock_source,master_source,master_clock,attribute,occ",
                ",ref_in,1250,1250,,CLK_IN,,,input,",
                ",pll_clk,3000,3000,,Top/Pll/PLL_CLK_OUT,CLK_IN,ref_in,PLL,",
                ",a_clk,,,-div 4,Top/ClkDivA/ClkT*/Q,Top/Pll/PLL_CLK_OUT,pll_clk,internal,",
                "skip this,b_clk,,,-div 2,Top/ClkDivB/ClkT*/Q,Top/Pll/PLL_CLK_OUT,pll_clk,internal,",
            ]
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "comment.csv"
            csv_path.write_text(table + "\n", encoding="utf-8")
            rows = read_rows(csv_path)
            design = build_design(rows, "Top")

        # The comment row is read, kept in design.clocks, and flagged.
        self.assertEqual(len(design.clocks), 4)
        self.assertTrue(any(row.is_comment and row.clk_name == "b_clk" for row in design.clocks))
        # ...but contributes no module/net to the diagram.
        module_paths = {module.path for module in design.modules}
        self.assertNotIn("Top/ClkDivB/ClkT*", module_paths)
        self.assertIn("Top/ClkDivA/ClkT*", module_paths)
        self.assertFalse(any("b_clk" in net.clock_names for net in design.nets))

    def test_drawio_export_preserves_edited_edge_points(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            drawio = Path(temp_dir) / "edited_edges.drawio"
            design = build_design(read_rows(SAMPLE), "PhyTop")
            edge_id = next(iter(design.layout["edges"]))
            design.layout["edges"][edge_id]["points"] = [[1, 2], [333, 2], [333, 44], [9, 44]]
            write_drawio(drawio, design.clocks, design.top_module, layout=design.layout)

            root = ET.parse(drawio).getroot()
            edge = next(cell for cell in root.findall(".//mxCell") if cell.attrib.get("clock_id") == edge_id)
            points = edge.findall(".//mxPoint")
            self.assertTrue(any(point.attrib.get("x") == "333.0" for point in points))

    def test_drawio_internal_edges_are_rendered_below_leaf_modules(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            drawio = Path(temp_dir) / "edges.drawio"
            design = build_design(read_rows(SAMPLE), "PhyTop")
            write_drawio(drawio, design.clocks, design.top_module)
            cells = ET.parse(drawio).getroot().findall(".//mxCell")
            div_module_indexes = [
                index
                for index, cell in enumerate(cells)
                if cell.attrib.get("clock_kind") == "module"
                and "/div_" in cell.attrib.get("clock_path", "")
            ]
            div_edge_indexes = [
                index
                for index, cell in enumerate(cells)
                if cell.attrib.get("clock_kind") == "net"
                and cell.attrib.get("clock_net_kind") == "div"
            ]
            self.assertTrue(div_module_indexes)
            self.assertTrue(div_edge_indexes)
            self.assertLess(max(div_edge_indexes), min(div_module_indexes))

    def test_drawio_module_labels_hide_internal_div_occ_names(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            drawio = Path(temp_dir) / "labels.drawio"
            design = build_design(read_rows(SAMPLE), "PhyTop")
            write_drawio(drawio, design.clocks, design.top_module)
            root = ET.parse(drawio).getroot()
            modules = [cell for cell in root.findall(".//mxCell") if cell.attrib.get("clock_kind") == "module"]
            div_values = {
                cell.attrib.get("value")
                for cell in modules
                if "/div_" in cell.attrib.get("clock_path", "")
            }
            occ_values = {
                cell.attrib.get("value")
                for cell in modules
                if "/occ_" in cell.attrib.get("clock_path", "")
            }
            signal_values = {
                cell.attrib.get("value")
                for cell in modules
                if "/sig_" in cell.attrib.get("clock_path", "")
            }
            # Divider modules show the division coefficient ("div N") rather than
            # their raw internal name, and never the source-path suffix.
            self.assertEqual({"div 1", "div 2", "div 4"}, div_values)
            self.assertEqual({"occ"}, occ_values)
            self.assertIn("dfi_clk<br>pll1_dfi_clk", signal_values)
            self.assertNotIn("sig_dfi_clk", signal_values)

    def test_drawio_signal_clock_modules_use_dashed_boxes(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            drawio = Path(temp_dir) / "signal_dash.drawio"
            design = build_design(read_rows(SAMPLE), "PhyTop")
            write_drawio(drawio, design.clocks, design.top_module)
            root = ET.parse(drawio).getroot()
            signal_modules = [
                cell
                for cell in root.findall(".//mxCell")
                if cell.attrib.get("clock_kind") == "module"
                and "/sig_" in cell.attrib.get("clock_path", "")
            ]
            self.assertTrue(signal_modules)
            self.assertTrue(all("dashed=1" in cell.attrib.get("style", "") for cell in signal_modules))


if __name__ == "__main__":
    unittest.main()
