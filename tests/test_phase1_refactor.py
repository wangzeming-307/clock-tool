from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from clock_tool.core.model import ClockRow, HierNode, PhysicalEdge
from clock_tool.io.table_reader import read_rows


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample_clocks.csv"


class PhaseOneRefactorTests(unittest.TestCase):
    def test_public_library_imports_and_table_reader(self) -> None:
        self.assertIsNotNone(ClockRow)
        self.assertIsNotNone(HierNode)
        self.assertIsNotNone(PhysicalEdge)

        rows = read_rows(SAMPLE)

        self.assertEqual(len(rows), 35)
        self.assertEqual(rows[0].clk_name, "clk_pll_in")

    def test_legacy_cli_still_generates_expected_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "clk_tree.py"),
                    str(SAMPLE),
                    "-o",
                    str(output_dir),
                ],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )

            self.assertIn("Read 35 clocks, generated 32 edges.", result.stdout)
            payload = json.loads((output_dir / "clock_tree.json").read_text(encoding="utf-8"))
            self.assertEqual(len(payload["nodes"]), 35)
            self.assertEqual(len(payload["edges"]), 32)
            self.assertTrue((output_dir / "clock_tree.svg").exists())
            self.assertTrue((output_dir / "clock_tree.md").exists())
            self.assertTrue((output_dir / "clock_tree.dot").exists())

    def test_drawio_legacy_cli_generates_parseable_mxfile(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "clock_tree.drawio"
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "clk_tree_drawio.py"),
                    str(SAMPLE),
                    "-o",
                    str(output),
                    "--top-module",
                    "PhyTop",
                ],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )

            self.assertIn("Read 35 clocks.", result.stdout)
            root = ET.parse(output).getroot()
            diagram = root.find("diagram")
            self.assertEqual(root.tag, "mxfile")
            self.assertIsNotNone(diagram)
            self.assertEqual(diagram.attrib["name"], "PhyTop")
            self.assertGreater(len(root.findall(".//mxCell")), 50)


if __name__ == "__main__":
    unittest.main()
