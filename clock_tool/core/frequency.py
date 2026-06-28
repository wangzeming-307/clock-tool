"""Clock frequency propagation helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .graph_builder import ClockRow


@dataclass(frozen=True)
class ClockFrequency:
    nod: float | None = None
    od: float | None = None


def parse_frequency(value: str) -> float | None:
    match = re.search(r"-?\d+(?:\.\d+)?", value or "")
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def div_factor(row: ClockRow) -> float:
    match = re.search(r"-div\s+([0-9]+(?:\.[0-9]+)?)", row.wave or "")
    if not match:
        return 1.0
    try:
        value = float(match.group(1))
    except ValueError:
        return 1.0
    return value if value else 1.0


def compute_clock_frequencies(rows: list[ClockRow]) -> dict[str, ClockFrequency]:
    by_name = {row.clk_name: row for row in rows}
    explicit = {
        row.clk_name: ClockFrequency(parse_frequency(row.nod_period), parse_frequency(row.od_period))
        for row in rows
    }
    result: dict[str, ClockFrequency] = {}
    pending = set(by_name)

    for _ in range(max(1, len(rows))):
        progressed = False
        for name in list(pending):
            row = by_name[name]
            source = result.get(row.master_clock)
            current = explicit[name]
            if row.master_clock and row.master_clock in by_name and source is None:
                continue
            if row.has_div and source:
                factor = div_factor(row)
                nod = source.nod / factor if source.nod is not None else current.nod
                od = source.od / factor if source.od is not None else current.od
                result[name] = ClockFrequency(nod, od)
            elif current.nod is not None or current.od is not None:
                result[name] = current
            elif source:
                result[name] = source
            else:
                result[name] = current
            pending.remove(name)
            progressed = True
        if not pending or not progressed:
            break

    for name in pending:
        result[name] = explicit[name]
    return result


def format_frequency_value(value: float | None) -> str:
    if value is None:
        return "-"
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    return f"{value:.3f}".rstrip("0").rstrip(".")


def format_frequency_line(name: str, frequency: ClockFrequency | None) -> str:
    frequency = frequency or ClockFrequency()
    return (
        f"{name}: "
        f"NOD {format_frequency_value(frequency.nod)} / "
        f"OD {format_frequency_value(frequency.od)}"
    )
