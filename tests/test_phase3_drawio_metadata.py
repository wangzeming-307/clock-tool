from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from clock_tool.io.drawio_reader import read_drawio_metadata, read_drawio_project
from clock_tool.io.table_reader import read_rows


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample_clocks.csv"
CLI = ROOT / "clk_tool.py"


class PhaseThreeDrawioMetadataTests(unittest.TestCase):
    def test_drawio_cells_include_semantic_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            drawio = Path(temp_dir) / "clock_tree.drawio"
            subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "table-to-drawio",
                    str(SAMPLE),
                    "-o",
                    str(drawio),
                    "--top-module",
                    "PhyTop",
                ],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )

            root = ET.parse(drawio).getroot()
            diagram = root.find("diagram")
            self.assertIsNotNone(diagram)
            self.assertIn("clock_project", diagram.attrib)

            metadata = read_drawio_metadata(drawio)
            self.assertGreater(len(metadata["modules"]), 0)
            self.assertGreater(len(metadata["pins"]), 0)
            self.assertGreater(len(metadata["nets"]), 0)
            self.assertTrue(all("clock_id" in item for item in metadata["modules"]))
            self.assertTrue(all("clock_path" in item for item in metadata["pins"]))
            self.assertTrue(all("clock_source_pin" in item for item in metadata["nets"]))

    def test_drawio_to_project_round_trips_project_semantics(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir) / "sample.clockproj.json"
            drawio = Path(temp_dir) / "clock_tree.drawio"
            extracted = Path(temp_dir) / "extracted.clockproj.json"
            subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "table-to-project",
                    str(SAMPLE),
                    "-o",
                    str(project),
                    "--top-module",
                    "PhyTop",
                ],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )
            subprocess.run(
                [sys.executable, str(CLI), "project-to-drawio", str(project), "-o", str(drawio)],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )
            result = subprocess.run(
                [sys.executable, str(CLI), "drawio-to-project", str(drawio), "-o", str(extracted)],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )

            self.assertIn("Read 35 clocks from draw.io metadata.", result.stdout)
            original = project.read_text(encoding="utf-8")
            roundtrip = extracted.read_text(encoding="utf-8")
            self.assertEqual(original, roundtrip)

            design = read_drawio_project(drawio)
            self.assertEqual(design.top_module, "PhyTop")
            self.assertEqual(len(design.clocks), 35)
            self.assertEqual(len(design.modules), 75)
            # ClkSwitch/U_OR is fed by both pll0 and pll1, so its input splits
            # into two distinct connection points (IN0/IN1) -> one extra pin.
            self.assertEqual(len(design.pins), 112)
            self.assertEqual(len(design.nets), 52)

    def test_drawio_to_table_round_trips_clock_rows(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            drawio = Path(temp_dir) / "clock_tree.drawio"
            csv_out = Path(temp_dir) / "from_drawio.csv"
            subprocess.run(
                [
                    sys.executable,
                    str(CLI),
                    "table-to-drawio",
                    str(SAMPLE),
                    "-o",
                    str(drawio),
                    "--top-module",
                    "PhyTop",
                ],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )
            result = subprocess.run(
                [sys.executable, str(CLI), "drawio-to-table", str(drawio), "-o", str(csv_out)],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )

            self.assertIn("Read 35 clocks from draw.io metadata.", result.stdout)
            self.assertEqual(read_rows(SAMPLE), read_rows(csv_out))
            self.assertEqual("N", read_rows(csv_out)[0].occ)


if __name__ == "__main__":
    unittest.main()
