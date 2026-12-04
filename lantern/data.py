"""
Open Navigate results files lazily.

A file holds a single run, or, compiled, several runs, and is never read whole. A Horizon study's file holds, per
scenario, the representative run and its summary over the samples as runs of their own, which its metadata names under
summaries.
"""

from __future__ import annotations

import io
import json
from collections import defaultdict
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING, Any

import polars as pl

if TYPE_CHECKING:
    from pathlib import Path

LABELS = ("kind", "node", "attribute", "key1", "key2")
COLUMNS = (*LABELS, "date", "value")
_YEAR = 365.25
# the versions of the results file layout, its schema_version, this Lantern reads
SCHEMA_VERSIONS = (1,)
# the versions of the layout Horizon adds to a study file, its study_schema_version, this Lantern reads
STUDY_SCHEMA_VERSIONS = (1,)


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


@dataclass
class _Found:
    """A results file found at a path, its name, and the folders above the name still unused, nearest last."""

    path: Path
    name: str
    above: list[str]


def results_files(paths: list[Path]) -> list[tuple[Path, str]]:
    """
    Results files with names: a file is named after itself, a file in a folder by its path in the folder.

    Files of one name are told apart by the nearest folder above them in which their paths differ, put before the name:
    section1/study/x.parquet and section2/study/x.parquet are named section1/x and section2/x. A file found twice is
    listed once.
    """
    found: dict[Path, _Found] = {}

    for path in paths:
        if path.is_dir():
            files = [f for f in sorted(path.rglob("*.parquet")) if not _is_archive(f)]
            for f in files:
                found.setdefault(f.resolve(), _Found(f, f.relative_to(path).with_suffix("").as_posix(), _folders(path)))

        elif path.is_file():
            found.setdefault(path.resolve(), _Found(path, path.stem, _folders(path.parent)))

        else:
            raise FileNotFoundError(f"no such file or folder: '{path}'")

    _distinguish(list(found.values()))

    return [(f.path, f.name) for f in found.values()]


def _folders(path: Path) -> list[str]:
    """List the names of the folder at the path and of those above it, the nearest last."""
    return list(path.resolve().parts[1:])


def _distinguish(found: list[_Found]) -> None:
    """
    Name apart the files of one name, by the nearest folder above each in which they differ, put before the name.

    A folder shared by all the files of a name is passed over. Where three or more files share a name and one folder
    tells only some apart, those still alike are told apart by a folder further up.
    """
    while True:
        names: dict[str, list[_Found]] = defaultdict(list)
        for f in found:
            names[f.name].append(f)

        clashes = [alike for alike in names.values() if len(alike) > 1 and any(f.above for f in alike)]
        if not clashes:
            return

        for alike in clashes:
            while all(f.above for f in alike) and len({f.above[-1] for f in alike}) == 1:
                for f in alike:
                    f.above.pop()

            for f in alike:
                if f.above:
                    f.name = f"{f.above.pop()}/{f.name}"


def _is_archive(path: Path) -> bool:
    """Whether a file in a folder is a Horizon archive, which a folder's files leave out; an unreadable file is not."""
    try:
        return "sample" in pl.read_parquet_schema(path)
    except (OSError, pl.exceptions.PolarsError):
        return False
