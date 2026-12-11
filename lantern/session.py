"""The loaded results files and what is drawn from each of their runs, for the viewer and the exports."""

from __future__ import annotations

import json
import threading
from collections import Counter
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING, Any, TypedDict

import polars as pl

from lantern import data, figures, input_figures, prepare, results
from lantern.config import Config, Plot, load_config
from lantern.inputs import Inputs, InputsError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import plotly.graph_objects as go

    from lantern.input_figures import Input
    from lantern.inputs import Found, Row
    from lantern.results import Results


class PlotEntry(TypedDict):
    """A plot of the catalogue: whether any of the runs has data for it, and its views, [value, title]."""

    id: str
    title: str
    section: str
    available: bool
    views: list[list[str]]


class Session:
    """
    The results files at the sources and those added on the page, and what is drawn from each of their runs.

    Requests hold the lock, as the session is not thread-safe; a file loads within the request that adds or refreshes
    it, which holds up the other requests until it is loaded.
    """

    config: Config
    files: dict[str, Results]

    def __init__(self, sources: list[Path], deck: Path | None = None, assumptions: Path | None = None) -> None:
        """
        Read the configuration and load the results files at the sources.

        deck is the deck the runs were made from, whose inputs the page shows, with the assumptions folder its library
        files come from.
        """
        self.sources = sources
        self.deck = deck
        self.assumptions = assumptions
        self.uploads: dict[str, bytes] = {}
        self.lock = threading.Lock()
        self._cache: dict[tuple[str | None, ...], Any] = {}
        self._decks: dict[str, Inputs] = {}
        self.refresh()

    def add(self, content: bytes, name: str) -> None:
        """
        Load a results file added on the page, in place of a loaded one of the same name.

        Its run may be of a deck changed since it was read, so a deck is read again where it changed, as on a refresh.
        """
        self.files[name] = results.load(content, name, self.config.plots)
        self.uploads[name] = content
        self._cache.clear()
        self._forget_changed_decks()

    def refresh(self) -> None:
        """
        Read the configuration again and reload the results files at the sources and those added on the page.

        The files at the sources are read as they are on disk now and replace those loaded before; nothing changes if
        any is unreadable.
        """
        config = load_config()
        found = {name: path for path, name in data.results_files(self.sources)} | self.uploads
        files = {name: results.load(source, name, config.plots) for name, source in found.items()}
        self.config, self.files = config, files
        self._cache.clear()
        self._forget_changed_decks()

    def remove(self, name: str) -> None:
        """Unload a results file."""
        self.files.pop(name, None)
        self.uploads.pop(name, None)
        self._cache.clear()

    @property
    def runs(self) -> list[str]:
        """Every loaded run, in the order of the files."""
        return [run for f in self.files.values() for run in f.runs]

    def short_names(self, runs: list[str]) -> dict[str, str]:
        """Each run's name within its file, in the order given; the full id where two files have a run of that name."""
        short = {run: run.removeprefix(f"{f.name}/") for f in self.files.values() for run in f.runs}

        return _distinct({run: short[run] for run in runs})

    def state(self) -> dict[str, object]:
        """Return the files with their runs, and each run's display name, for the page."""
        files = [{"name": f.name, "compiled": f.compiled, "runs": f.runs} for f in self.files.values()]

        return {"files": files, "names": self._names(self.runs)}

    def catalogue(self, runs: list[str]) -> list[PlotEntry]:
        """List the plots, with whether any of the runs has data for each and its views, [value, title]."""

        def compute() -> list[PlotEntry]:
            entries: list[PlotEntry] = []

            for plot in self.config.plots:
                lines = self._lines(plot, runs)
                views = [[view, self.config.labels.get(view, view)] for view in _views(lines)]
                entries.append(
                    {
                        "id": plot.id,
                        "title": plot.title,
                        "section": plot.section,
                        "available": not lines.is_empty(),
                        "views": views,
                    }
                )

            return entries

        return self._cached(("catalogue", *runs), compute)

    def figure(self, plot_id: str, runs: list[str], view: str | None, panel: str | None = None) -> str:
        """
        Draw one figure of the runs as Plotly JSON, or one panel of it enlarged.

        A plot with views shows its first by default.
        """

        def compute() -> str:
            figure: str = self.draw(plot_id, runs, view, panel).to_json()

            return figure

        return self._cached((plot_id, *runs, view, panel), compute)

    def draw(self, plot_id: str, runs: list[str], view: str | None, panel: str | None = None) -> go.Figure:
        """One figure of the runs, or one panel of it enlarged; a plot with views shows its first by default."""
        plot = self.config.plot(plot_id)
        lines, _ = self._view(plot, runs, view)

        return figures.build(plot, lines, prepare.unit(plot, self._units()), self.config, self._names(runs), panel)

    def table(self, plot_id: str, runs: list[str], view: str | None, panel: str | None = None) -> tuple[str, str]:
        """Return the lines of a figure as CSV, with a file name: the plot's id, view and unit."""
        plot = self.config.plot(plot_id)
        lines, view = self._view(plot, runs, view)
        unit = prepare.unit(plot, self._units()).replace("/", " per ")
        parts = (plot_id, self.config.labels.get(view, view) if view else "", f"({unit})" if unit else "")
        name = " ".join(filter(None, parts))

        return figures.table(lines, self.config, self._names(runs), panel), f"{name}.csv"

    def panels(self, plot_id: str, runs: list[str], view: str | None = None) -> list[list[str]]:
        """List the panels of a figure, [value, title], in the order drawn."""
        lines, _ = self._view(self.config.plot(plot_id), runs, view)

        return [[p, self.config.labels.get(p, p)] for p in figures.panels_of(lines, self.config)]

    def _lines(self, plot: Plot, runs: list[str]) -> pl.DataFrame:
        """Return the prepared lines of a plot of the runs, over all its views."""
        lines = [f.plots[plot.id] for f in self.files.values() if plot.id in f.plots and not set(f.runs).isdisjoint(runs)]

        return pl.concat(lines).filter(pl.col("run").is_in(runs)) if lines else pl.DataFrame(schema=prepare.LINES)

    def _view(self, plot: Plot, runs: list[str], view: str | None) -> tuple[pl.DataFrame, str | None]:
        """Return the lines of a plot of the runs in one view, the given one or else the first, and that view."""
        lines = self._lines(plot, runs)
        view = view or next(iter(_views(lines)), None)

        return lines.filter(pl.col("view") == (view or "")), view

    def _names(self, runs: list[str]) -> dict[str, str]:
        """
        Return each run's display name, as plots.yaml names it, else its name within its file.

        plots.yaml names a run by its name within its file; the full id stands in where two display names are alike.
        """
        return _distinct({run: self.config.run_names.get(name, name) for run, name in self.short_names(runs).items()})

    def _units(self) -> dict[str, str]:
        return {k: v for f in self.files.values() for k, v in f.units.items()}

    def _cached[T](self, key: tuple[str | None, ...], compute: Callable[[], T]) -> T:
        if key not in self._cache:
            self._cache[key] = compute()

        value: T = self._cache[key]

        return value

    def inputs(self, runs: list[str]) -> dict[str, object]:
        """Return the top of the input tree of the one selected run and notes on how its deck was read, or why there is none."""
        try:
            file = self._run(runs)
            deck = self._deck(runs)
        except InputsError as e:
            return {"message": str(e), "notes": [], "roots": [], "types": {}}

        assert self.deck is not None  # as _run checked
        notes = _notes(self.deck, deck, file.provenance)
        return {"message": None, "notes": notes, "roots": deck.roots(), "types": deck.types()}

    def input_children(self, runs: list[str], row_id: str) -> list[Row]:
        """Return the rows an input of the run unfolds into."""
        return self._deck(runs).children(row_id)

    def input_search(self, runs: list[str], text: str, node_type: str | None) -> Found:
        """Find nodes and attributes of the run's deck by name, of a type of node if one is given."""
        return self._deck(runs).search(text, node_type or None)

    def input_figure(self, runs: list[str], ids: list[str], view: str | None) -> str:
        """Draw inputs of the run as Plotly JSON, one or several compared, in a view: a figure or a table."""

        def compute() -> str:
            figure: str = input_figures.build(self._inputs(runs, ids), self.config.style, view).to_json()

            return figure

        # runs and ids both vary in length: the key keeps them apart, and from an output figure's
        return self._cached(("input figure", json.dumps([runs, ids, view])), compute)

    def input_table(self, runs: list[str], ids: list[str]) -> tuple[str, str]:
        """Return the table view of inputs of the run as CSV, with a file name."""
        return input_figures.table(self._inputs(runs, ids))

    def _inputs(self, runs: list[str], ids: list[str]) -> list[Input]:
        """Find inputs of the run by id, each once, with what its figure needs if it has one."""
        deck = self._deck(runs)
        rows = [deck.row(row_id) for row_id in dict.fromkeys(ids)]

        return [(row, deck.leaf(row["id"]) if row["plottable"] else None) for row in rows]

    def _run(self, runs: list[str]) -> Results:
        """Find the file of the one selected run, if Lantern was given its deck and it is no Horizon study's."""
        if self.deck is None:
            raise InputsError("Start Lantern with --deck, the deck the runs were made from, to see a run's inputs")

        file = next((f for f in self.files.values() if len(runs) == 1 and runs[0] in f.runs), None)

        if file is None:
            raise InputsError("Select one run to see its inputs")

        if file.compiled:
            raise InputsError("The inputs of a Horizon study's runs are not shown yet")

        return file

    def _deck(self, runs: list[str]) -> Inputs:
        """
        Read the deck of the one selected run, once per values of its placeholders.

        The deck is the one Lantern was given, read as it is on disk now, which the run may predate.
        """
        params = self._run(runs).provenance.get("params") or {}
        key = json.dumps(params, sort_keys=True)

        if key not in self._decks:
            assert self.deck is not None  # as _run checked
            self._decks[key] = Inputs(self.deck, self.assumptions, params)

        return self._decks[key]

    def _forget_changed_decks(self) -> None:
        """Keep a deck read before only while it is as on disk now: while no file it read was written since or is gone."""
        self._decks = {key: deck for key, deck in self._decks.items() if not deck.changed()}


def _notes(path: Path, deck: Inputs, made: dict[str, Any]) -> list[dict[str, object]]:
    """
    Say how a run's deck was read: from disk now, while the run was made when its metadata says, and as the run starts.

    The notes warn of files the deck read that were written after the run, of a deck of another name than the run's and
    of a run made by another Navigate.
    """
    created = str(made.get("created", ""))[:10]
    notes = [_note(f"Read from {path} as it is on disk now" + (f"; the run was made {created}" if created else ""))]

    if len(deck.dates) > 1:
        notes.append(
            _note(
                f"The inputs as the run starts, on {deck.dates[0]}, the deck's Start events applied; its events at "
                f"later dates, to {deck.dates[-1]}, are not applied here"
            )
        )

    written = _written_after(deck.files, made.get("created"))

    if written:
        newest = max(written, key=deck.files.__getitem__)
        date = datetime.fromtimestamp(deck.files[newest], UTC).date()
        notes.append(
            _note(
                f"{len(written)} of the {len(deck.files)} files the deck read were written after the run was made, "
                f"the newest {newest.name} on {date}: the run may have read other inputs than these",
                warning=True,
            )
        )

    if made.get("deck") and made["deck"] != path.stem:
        notes.append(_note(f"The run was made from a deck named {made['deck']}, not {path.name}", warning=True))

    if made.get("navigate_version") not in {None, "unknown", _navigate_version()}:
        notes.append(_note(f"The run was made by Navigate {made['navigate_version']}, read by {_navigate_version()}"))

    return notes


def _note(text: str, warning: bool = False) -> dict[str, object]:
    return {"text": text, "warning": warning}


def _written_after(files: dict[Path, float], created: object) -> list[Path]:
    """
    List the files last written after a run was made, by its metadata's created, an ISO 8601 time.

    A fresh checkout writes every file, so a run made before it finds them all written after; none is listed if created
    is missing or unreadable.
    """
    try:
        made = datetime.fromisoformat(str(created)).timestamp()
    except ValueError:
        return []

    return [path for path, written in files.items() if written > made]


def _navigate_version() -> str | None:
    try:
        return version("navigate-zcs")
    except PackageNotFoundError:
        return None


def _views(lines: pl.DataFrame) -> list[str]:
    """List the views of a plot's lines, in name order; a plot without select_view has none."""
    return sorted(view for view in lines.get_column("view").unique().to_list() if view)


def _distinct(names: dict[str, str]) -> dict[str, str]:
    """Return the names, with the key itself in place of a name two keys share."""
    counts = Counter(names.values())

    return {key: name if counts[name] == 1 else key for key, name in names.items()}
