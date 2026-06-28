from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from clock_tool.io.project_json import read_project
from clock_tool.io.table_reader import read_rows


ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample_clocks.csv"
CLI = ROOT / "clk_tool.py"


class PhaseTwoProjectTests(unittest.TestCase):
    def test_table_to_project_writes_clock_design_json(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir) / "sample.clockproj.json"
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

            payload = json.loads(project.read_text(encoding="utf-8"))
            self.assertEqual(payload["version"], 1)
            self.assertEqual(payload["top_module"], "PhyTop")
            self.assertEqual(len(payload["clocks"]), 35)
            self.assertGreater(len(payload["modules"]), 0)
            self.assertGreater(len(payload["pins"]), 0)
            self.assertGreater(len(payload["nets"]), 0)
            self.assertIn("nodes", payload["layout"])
            self.assertIn("edges", payload["layout"])

    def test_project_to_table_round_trips_clock_rows(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir) / "sample.clockproj.json"
            csv_out = Path(temp_dir) / "roundtrip.csv"
            xlsx_out = Path(temp_dir) / "roundtrip.xlsx"
            subprocess.run(
                [sys.executable, str(CLI), "table-to-project", str(SAMPLE), "-o", str(project)],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )
            subprocess.run(
                [sys.executable, str(CLI), "project-to-table", str(project), "-o", str(csv_out)],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )
            subprocess.run(
                [sys.executable, str(CLI), "project-to-table", str(project), "-o", str(xlsx_out)],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )

            original = read_rows(SAMPLE)
            csv_rows = read_rows(csv_out)
            xlsx_rows = read_rows(xlsx_out)
            self.assertEqual(original, csv_rows)
            self.assertEqual(original, xlsx_rows)

    def test_project_to_drawio_uses_project_top_module(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir) / "sample.clockproj.json"
            drawio = Path(temp_dir) / "clock_tree.drawio"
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

            design = read_project(project)
            self.assertEqual(len(design.clocks), 35)
            root = ET.parse(drawio).getroot()
            self.assertEqual(root.tag, "mxfile")
            self.assertEqual(root.find("diagram").attrib["name"], "PhyTop")

    def test_validate_accepts_project(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            project = Path(temp_dir) / "sample.clockproj.json"
            subprocess.run(
                [sys.executable, str(CLI), "table-to-project", str(SAMPLE), "-o", str(project)],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )
            result = subprocess.run(
                [sys.executable, str(CLI), "validate", str(project)],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=True,
            )

            self.assertIn("Valid project: 35 clocks, 32 edges.", result.stdout)


if __name__ == "__main__":
    unittest.main()
