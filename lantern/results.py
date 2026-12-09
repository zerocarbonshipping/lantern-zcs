"""Load a results file: read each run once and prepare every plot of it."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import polars as pl

from lantern import data, prepare

if TYPE_CHECKING:
    from pathlib import Path

    from lantern.config import Plot

# runs read and prepared together; a query takes about as long for one run as for many
_BATCH = 20


@dataclass(frozen=True)
class Results:
    """
    A loaded results file: its name, units and runs, and the prepared lines of every plot with data, by plot id.

    It keeps how its run was made, as data.PROVENANCE names it, but not the file itself.
    """

    name: str
    units: dict[str, str]
    runs: list[str]
    compiled: bool
    plots: dict[str, pl.DataFrame]
    provenance: dict[str, Any] = field(default_factory=dict)


def load(source: Path | bytes, name: str, plots: tuple[Plot, ...]) -> Results:
    """Load a results file: open it, read each run and prepare every plot of it, keeping the plots with data."""
    file = data.open_file(source, name)
    lines: dict[str, list[pl.DataFrame]] = {plot.id: [] for plot in plots}

    for batch in itertools.batched(file.runs, _BATCH, strict=False):
        runs = prepare.read_runs(file, batch, plots)

        for plot in plots:
            frame = prepare.prepare(plot, runs)

            if not frame.is_empty():
                lines[plot.id].append(frame)

    prepared = {plot_id: pl.concat(frames) for plot_id, frames in lines.items() if frames}
    print(f"Loaded {name}: {len(file.runs)} run(s), {len(prepared)} of {len(plots)} plots with data", flush=True)

    return Results(name, file.units, file.runs, file.compiled, prepared, file.provenance)
