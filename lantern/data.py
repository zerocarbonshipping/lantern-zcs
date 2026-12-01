"""
Open Navigate results files lazily and resolve plot specs into tidy lines.

A file holds a single run, or, compiled, several runs. It is never read whole: one scan of a run reads the rows of the
plotted series only, with text as categories, and each plot reduces them to a line per label. A Horizon study's file
holds, per scenario, the representative run and its summary over the samples as runs of their own, which its metadata
names under summaries; those give the scenario's lines their median and band. A band layer's lines are a band of their
own, their edges as low and high.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, replace
from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING, Any

import polars as pl

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from pathlib import Path

    from lantern.config import Layer, Plot

LABELS = ("kind", "node", "attribute", "key1", "key2")
COLUMNS = (*LABELS, "date", "value")
LINE = ("run", "view", "panel", "layer", "label")
_POINT = (*LINE, "date")
_TEXT = ("view", "panel", "label")
SUMMARY = ("median", "low", "high")
# a vessel's fleet, a column of its rows where a plot is split by it, from the vessels each fleet has
FLEET = "fleet"
_MEMBERS = ("fleet", "existing_vessels")
LINES = {
    "run": pl.String,
    "view": pl.String,
    "panel": pl.String,
    "layer": pl.Int32,
    "label": pl.String,
    "date": pl.Date,
    "value": pl.Float64,
    **dict.fromkeys(SUMMARY, pl.Float64),
}
_YEAR = 365.25
# the versions of the results file layout, its schema_version, this Lantern reads
SCHEMA_VERSIONS = (1,)
# the versions of the layout Horizon adds to a study file, its study_schema_version, this Lantern reads
STUDY_SCHEMA_VERSIONS = (1,)

_VALUE = pl.col("value")


class ResultsFileError(Exception):
    """A file that is not a readable Navigate results file."""


@dataclass(frozen=True)
class ResultsFile:
    """
    An opened results file, its table read lazily.

    It carries its name, the unit of each attribute, its runs, each run's summary runs by column, the length of each
    time step in years and the heating values, GJ/t, of its fuels and of each plant's fuel.
    """

    name: str
    units: dict[str, str]
    scan: pl.LazyFrame
    runs: list[str]
    summaries: dict[str, dict[str, str]]
    steps: pl.DataFrame
    heating_values: dict[str, float]
    plant_fuel: dict[str, str]
    compiled: bool

    def scan_runs(self, runs: list[str]) -> pl.LazyFrame:
        """Scan the rows of the runs lazily: run, labels, date and value; the row groups of other runs are skipped."""
        if not self.compiled:
            return self.scan.select(run_id(self.name, compiled=False), *COLUMNS)

        names = [run.removeprefix(f"{self.name}/") for run in runs]

        return self.scan.filter(pl.col("run").is_in(names)).select(run_id(self.name, compiled=True), *COLUMNS)


def open_file(source: Path | bytes, name: str) -> ResultsFile:
    """
    Open a results file: one run, or, compiled, several runs named '<file>/<run>'.

    A Horizon file's summary runs are listed under the runs they summarise, not as runs.
    """
    try:
        meta = json.loads(pl.read_parquet_metadata(_source(source))["navigate"])
        scan = pl.scan_parquet(_source(source))
        schema = scan.collect_schema()
        missing = [column for column in COLUMNS if column not in schema]

        if missing:
            raise ResultsFileError(f"'{name}' lacks the columns {', '.join(missing)}")

        _check_schema(meta, name)

        if "sample" in schema:
            raise ResultsFileError(f"'{name}' is a Horizon archive of every sample: open the study file instead")

        _check_types(schema, name)

        compiled = "run" in schema

        if compiled:
            _check_study_schema(meta, name)

        runs = _runs(scan, name) if compiled else [name]
        summaries = _summaries(meta, name)
        runs = [run for run in runs if run not in {r for summary in summaries.values() for r in summary.values()}]
        dates = scan.select(pl.col("date").unique()).collect(engine="streaming").sort("date")

    except (KeyError, ValueError, pl.exceptions.PolarsError) as e:
        raise ResultsFileError(f"'{name}' is not a Navigate results file") from e

    # the first step counts as a year, as in the run
    steps = dates.with_columns(step=(pl.col("date").diff().dt.total_days() / _YEAR).fill_null(1.0))
    constants = meta.get("constants", {})

    return ResultsFile(
        name,
        meta.get("units", {}),
        scan,
        runs,
        summaries,
        steps,
        constants.get("lower_heating_value", {}),
        meta.get("plant_fuel", {}),
        compiled,
    )


def _check_schema(meta: dict[str, Any], name: str) -> None:
    """Raise unless the file's schema version is one this Lantern reads, saying which tool to upgrade."""
    _check_version(meta, name, "schema_version", "results schema", SCHEMA_VERSIONS, "a newer Navigate or Horizon")


def _check_study_schema(meta: dict[str, Any], name: str) -> None:
    """Raise unless a study file's own schema version is one this Lantern reads, saying which tool to upgrade."""
    _check_version(meta, name, "study_schema_version", "study schema", STUDY_SCHEMA_VERSIONS, "a newer Horizon")


def _check_version(meta: dict[str, Any], name: str, key: str, schema: str, readable: tuple[int, ...], writer: str) -> None:
    """
    Raise unless the version under the key is one this Lantern reads.

    A newer version than Lantern reads asks for a newer Lantern, an older or missing one for the file written again by
    the writer. The message ends with the tools that wrote and read the file.
    """
    found = meta.get(key)
    if found in readable:
        return

    newer = isinstance(found, int) and found > max(readable)
    remedy = "upgrade Lantern" if newer else f"write it again with {writer}"
    written = f"{schema} {found}" if found is not None else f"no {schema}"
    versions = ", ".join(str(number) for number in readable)
    tools = [f"Navigate {meta['navigate_version']}"] if "navigate_version" in meta else []
    tools += [f"Horizon {meta['horizon_version']}"] if "horizon_version" in meta else []
    origin = f"written by {' and '.join(tools)}, " if tools else ""

    raise ResultsFileError(
        f"'{name}' has {written}; this Lantern reads schema {versions}: {remedy} ({origin}read by Lantern {lantern_version()})"
    )


def _check_types(schema: pl.Schema, name: str) -> None:
    """Raise unless the file holds its dates as dates and its values as numbers."""
    if schema["date"] != pl.Date:
        raise ResultsFileError(f"'{name}' holds its dates as {schema['date']}, not as dates")

    if not schema["value"].is_numeric():
        raise ResultsFileError(f"'{name}' holds its values as {schema['value']}, not as numbers")


def lantern_version() -> str:
    """Return the version of the installed Lantern, or 'unknown' where it runs from a source tree not installed."""
    try:
        return version("lantern-zcs")
    except PackageNotFoundError:
        return "unknown"


def _source(source: Path | bytes) -> Path | io.BytesIO:
    """Return a file's path, or its content as a file to read."""
    return io.BytesIO(source) if isinstance(source, bytes) else source


def run_id(name: str, compiled: bool) -> pl.Expr:
    """Return the run column of a file's rows: the file's name, or '<file>/<run>' in a compiled file."""
    return (pl.lit(f"{name}/") + pl.col("run") if compiled else pl.lit(name)).alias("run")


def _runs(scan: pl.LazyFrame, name: str) -> list[str]:
    """List the runs of a compiled file, named '<file>/<run>', in name order."""
    runs = scan.select(run_id(name, compiled=True)).unique().collect(engine="streaming")

    return runs.get_column("run").sort().to_list()


def _summaries(meta: dict[str, Any], name: str) -> dict[str, dict[str, str]]:
    """Each run's summary runs, by column, as a Horizon file's metadata names them, all named '<file>/<run>'."""
    return {
        f"{name}/{run}": {column: f"{name}/{other}" for column, other in summary.items()}
        for run, summary in meta.get("summaries", {}).items()
    }


def results_files(paths: list[Path]) -> list[tuple[Path, str]]:
    """Results files with names: a file is named after itself, a file in a folder by its path in the folder."""
    found: list[tuple[Path, str]] = []

    for path in paths:
        if path.is_dir():
            files = [f for f in sorted(path.rglob("*.parquet")) if not _is_archive(f)]
            found.extend((f, f.relative_to(path).with_suffix("").as_posix()) for f in files)

        elif path.is_file():
            found.append((path, path.stem))

        else:
            raise FileNotFoundError(f"no such file or folder: '{path}'")

    return found


def _is_archive(path: Path) -> bool:
    """Whether a file in a folder is a Horizon archive, which a folder's files leave out; an unreadable file is not."""
    try:
        return "sample" in pl.read_parquet_schema(path)
    except (OSError, pl.exceptions.PolarsError):
        return False


@dataclass(frozen=True)
class Runs:
    """
    The rows of some runs and of their summary runs, of each plotted series, (kind, attribute), in memory.

    Text is held as categories. It also carries an empty frame of their columns, each run's summary runs by column and
    the runs' file.
    """

    rows: dict[tuple[str, str], pl.DataFrame]
    empty: pl.DataFrame
    summaries: dict[str, dict[str, str]]
    file: ResultsFile


def read_runs(file: ResultsFile, runs: Sequence[str], plots: tuple[Plot, ...]) -> Runs:
    """
    Read the rows of the runs and their summary runs, of every series the plots name, divide or bound by, in one scan.

    The vessels of each fleet are read too where a plot is split by fleet.
    """
    summaries = {run: file.summaries.get(run, {}) for run in runs}
    names = [*runs, *(other for summary in summaries.values() for other in summary.values())]
    wanted = {s for plot in plots for layer in plot.layers for s in (*layer.series, layer.per, layer.cap, layer.floor) if s}
    fleets = any(_by_fleet(plot, layer) for plot in plots for layer in plot.layers)
    series = sorted(wanted | ({_MEMBERS} if fleets else set()))
    rows = file.scan_runs(names).filter(_wanted(series))
    # files hold 32- or 64-bit floats; as 64-bit the lines of several files concatenate
    rows = rows.with_columns(
        pl.col("run", *LABELS).cast(pl.Categorical),
        value=pl.when(_VALUE.is_finite()).then(_VALUE).cast(pl.Float64),
    ).collect(engine="streaming")

    # split once, as filtering the rows for each layer would take longer than preparing it
    return Runs(rows.partition_by("kind", "attribute", as_dict=True), rows.clear(), summaries, file)


def prepare(plot: Plot, runs: Runs) -> pl.DataFrame:
    """
    Resolve every layer of a plot of the runs, in each of its views, into lines, the columns of LINES.

    A value is the sum of the series that share a label, missing where none has one, and the median, low and high are
    the values of a run's summary runs, missing without one. A band's low and high are its edges instead, its value and
    median missing; its summary runs are not drawn. All runs are resolved together, as a query takes about as long for
    one run as for many.
    """
    lines = _prepare(plot, runs)
    summary_runs = [other for summary in runs.summaries.values() for other in summary.values()]

    if not summary_runs:
        return lines

    bands = [i for i, layer in enumerate(plot.layers) if layer.draw == "band"]
    summarised = lines.filter(pl.col("run").is_in(summary_runs) & ~pl.col("layer").is_in(bands))
    lines = lines.filter(~pl.col("run").is_in(summary_runs))

    for column in SUMMARY:
        owners = {other: run for run, summary in runs.summaries.items() if (other := summary.get(column))}
        values = summarised.filter(pl.col("run").is_in(list(owners))).with_columns(pl.col("run").replace_strict(owners))
        values = values.select(*_POINT, summary=pl.col("value"))
        lines = lines.join(values, on=_POINT, how="left", maintain_order="left")
        lines = lines.with_columns(pl.coalesce(column, "summary").alias(column)).drop("summary")

    return lines


def _prepare(plot: Plot, runs: Runs) -> pl.DataFrame:
    layers = [_lines(index, layer, plot, runs) for index, layer in enumerate(plot.layers)]
    lines = pl.concat(layers).with_columns(pl.col("run", *_TEXT).cast(pl.String), median=pl.lit(None, pl.Float64))

    return lines.select(*LINES).sort(_POINT)


def unit(plot: Plot, units: dict[str, str]) -> str:
    """Return the y unit of a plot: that of its first series, or its own with {currency} the currency of that one."""
    _, attribute = plot.layers[0].series[0]
    first = units.get(attribute, "")

    if plot.unit is None:
        return first

    # Navigate writes money in the deck's currency, ahead of the slash: EUR of EUR/t
    return plot.unit.replace("{currency}", first.partition("/")[0])


def _select(runs: Runs, series: tuple[tuple[str, str], ...]) -> pl.DataFrame:
    """Rows of the runs of any of the series, each (kind, attribute) over every node of the kind."""
    frames = [runs.rows[s] for s in series if s in runs.rows]

    return pl.concat(frames) if frames else runs.empty


def _wanted(series: Iterable[tuple[str, str]]) -> pl.Expr:
    return pl.any_horizontal([(pl.col("kind") == kind) & (pl.col("attribute") == attribute) for kind, attribute in series])


def _lines(index: int, layer: Layer, plot: Plot, runs: Runs) -> pl.DataFrame:
    """Resolve a layer into lines: the columns of _POINT, value, low and high, which only a band has."""
    if layer.draw == "band":
        return _band(index, layer, plot, runs)

    rows = _select(runs, layer.series)

    if _by_fleet(plot, layer):
        rows = _with_fleet(rows, runs)

    if layer.per_gj:
        rows = rows.with_columns(heating_value=_heating_value(runs.file)).filter(pl.col("heating_value").is_not_null())
        rows = rows.with_columns(value=_VALUE / pl.col("heating_value"))

    if layer.per:
        rows = _per(rows, layer.per, layer, plot, runs)

    view = pl.col(plot.select_view).fill_null("") if plot.select_view else pl.lit("")
    rows = rows.with_columns(label=_label(layer), panel=_panel(plot, layer), view=view, layer=pl.lit(index, pl.Int32))
    # a constant is text, not a category, so every text key is cast for the layers to concatenate
    rows = rows.with_columns(pl.col(*_TEXT).cast(pl.Categorical))

    values = rows.group_by(*_POINT).agg(pl.when(_VALUE.count() > 0).then(_VALUE.sum() * layer.scale))

    if layer.cumulative:
        values = _accumulate(values, runs.file.steps)

    for bound, bounded in ((layer.cap, pl.min_horizontal), (layer.floor, pl.max_horizontal)):
        if bound:
            values = _bound(values, bound, bounded, index, layer, plot, runs)

    return values.with_columns(low=pl.lit(None, pl.Float64), high=pl.lit(None, pl.Float64))


def _accumulate(values: pl.DataFrame, steps: pl.DataFrame) -> pl.DataFrame:
    """
    Sum each line over the time steps up to and including each date, as Navigate's report does.

    A value is a rate over the step ending at its date; a missing value adds nothing.
    """
    return (
        values.join(steps, on="date")
        .sort("date")
        .select(*_POINT, value=(_VALUE.fill_null(0.0) * pl.col("step")).cum_sum().over(*LINE))
    )


def _bound(
    values: pl.DataFrame,
    bound: tuple[str, str],
    bounded: Callable[..., pl.Expr],
    index: int,
    layer: Layer,
    plot: Plot,
    runs: Runs,
) -> pl.DataFrame:
    """
    Cap or floor each value at the bound series of its run, view and panel at its date.

    The bound is prepared as the layer's own series would be, scaled, divided and accumulated alike, and summed over the
    view and panel. A value without a bound at its date is missing, and a line without any is left out.
    """
    other = replace(layer, series=(bound,), draw="line", split_by=None, label="", cap=None, floor=None)
    limit = _lines(index, other, plot, runs).select("run", "view", "panel", "date", limit="value")
    within = _VALUE.is_not_null() & pl.col("limit").is_not_null()
    values = values.join(limit, on=["run", "view", "panel", "date"], how="left", maintain_order="left")
    values = values.with_columns(value=pl.when(within).then(bounded(_VALUE, "limit"))).drop("limit")

    return values.filter(_VALUE.is_not_null().any().over(*LINE))


def _band(index: int, layer: Layer, plot: Plot, runs: Runs) -> pl.DataFrame:
    """
    Return a band's lines, its edges as low and high and its value missing.

    Each edge is resolved as a line of its own series, under the band's label, else its first series. A date where either
    edge is missing has neither, and a band without width at any date is left out.
    """
    label = layer.label or (layer.series[0][1] if layer.split_by is None else "")
    low, high = (
        _lines(index, replace(layer, series=(series,), draw="line", label=label), plot, runs).select(*_POINT, **{edge: "value"})
        for series, edge in zip(layer.series, ("low", "high"), strict=True)
    )
    edges = low.join(high, on=list(_POINT), how="full", coalesce=True)
    both = pl.col("low").is_not_null() & pl.col("high").is_not_null()
    edges = edges.with_columns(value=pl.lit(None, pl.Float64), low=pl.when(both).then("low"), high=pl.when(both).then("high"))

    width = (pl.col("high") - pl.col("low")).abs().max().over(*LINE)

    return edges.filter(width > 0).select(*_POINT, "value", "low", "high")


def _by_fleet(plot: Plot, layer: Layer) -> bool:
    """Whether a layer's lines, panels or views are split by fleet."""
    return FLEET in (plot.panels, plot.select_view, layer.split_by)


def _with_fleet(rows: pl.DataFrame, runs: Runs) -> pl.DataFrame:
    """
    Add the fleet of each row: a vessel's, as fleet.existing_vessels of its run has it, a fleet's own node, else none.

    A vessel the run never had in service has no existing_vessels, so no fleet.
    """
    members = runs.rows.get(_MEMBERS, runs.empty).select("run", node="key1", fleet="node").unique()
    rows = rows.join(members, on=["run", "node"], how="left")

    return rows.with_columns(fleet=pl.when(pl.col("kind") == "fleet").then(pl.col("node")).otherwise(pl.col(FLEET)))


def _per(rows: pl.DataFrame, per: tuple[str, str], layer: Layer, plot: Plot, runs: Runs) -> pl.DataFrame:
    """
    Divide the rows by the layer's per series, (kind, attribute), of their run at their date.

    The divisor is summed over all its rows but for the columns the lines, panels or views are split by: node by node
    within its own kind, and key by key where it has the key. The divisor of every row of a line is then the same, so a
    line is the ratio of the sums, and the lines of a stack split otherwise add up to the total's. A row without a
    divisor at its date, or with zero, is left out.
    """
    kind, _ = per
    divisor = runs.rows.get(per, runs.empty)
    split = {plot.panels, plot.select_view, layer.split_by}
    on = [
        column
        for column in ("node", "key1", "key2")
        if column in split
        and (all(k == kind for k, _ in layer.series) if column == "node" else divisor.get_column(column).count() > 0)
    ]
    divisor = divisor.group_by("run", "date", *on).agg(per=_VALUE.sum()).filter(pl.col("per") != 0)

    return rows.join(divisor, on=["run", "date", *on]).with_columns(value=_VALUE / pl.col("per"))


def _heating_value(file: ResultsFile) -> pl.Expr:
    """
    Return the heating value, GJ/t, of a row's fuel: a plant's own fuel, else the fuel in key1, if the file gives it.

    A row whose fuel the file gives no heating value for has none.
    """
    plant_fuel = pl.col("node").replace_strict(file.plant_fuel, default=None, return_dtype=pl.String)
    fuel = pl.when(pl.col("kind") == "plant").then(plant_fuel).otherwise(pl.col("key1"))

    return fuel.replace_strict(file.heating_values, default=None, return_dtype=pl.Float32)


def _panel(plot: Plot, layer: Layer) -> pl.Expr:
    if plot.panels == "label":
        return _label(layer)

    return pl.col(plot.panels).fill_null("") if plot.panels else pl.lit("")


def _label(layer: Layer) -> pl.Expr:
    if layer.split_by is None:
        return pl.lit(layer.label) if layer.label else pl.col("attribute")

    return pl.col(layer.split_by).fill_null(layer.label or "total")
