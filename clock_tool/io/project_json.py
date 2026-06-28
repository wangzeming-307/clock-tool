"""Read and write .clockproj.json files."""

from __future__ import annotations

import json
from pathlib import Path

from clock_tool.core.design import ClockDesign


def read_project(path: Path) -> ClockDesign:
    return ClockDesign.from_dict(json.loads(path.read_text(encoding="utf-8")))


def write_project(path: Path, design: ClockDesign) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(design.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

