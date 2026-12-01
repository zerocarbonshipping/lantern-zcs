"""Every plot of plots.yaml has data in Navigate's results, and draws in every view and panel, alone and with others."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import pytest

from lantern.session import Session

if TYPE_CHECKING:
    from pathlib import Path


def test_every_plot_has_data(single: Path) -> None:
    """Every plot has data in a run that touches every attribute, so a misspelled or renamed attribute shows."""
    session = Session([single])
    missing = [entry["id"] for entry in session.catalogue(session.runs) if not entry["available"]]

    assert not missing


@pytest.mark.parametrize("files", ["single", "compiled", "both"])
def test_every_plot_draws(files: str, single: Path, compiled: Path, subtests: pytest.Subtests) -> None:
    """Every plot with data draws, as a figure and as CSV, in every view and panel, of one run or several together."""
    session = Session({"single": [single], "compiled": [compiled], "both": [single, compiled]}[files])
    runs = session.runs

    for entry in session.catalogue(runs):
        if not entry["available"]:
            continue

        for view in [value for value, _ in entry["views"]] or [None]:
            panels = [value for value, _ in session.panels(entry["id"], runs, view)]

            for panel in [None, *panels]:
                with subtests.test(plot=entry["id"], view=view, panel=panel):
                    figure = json.loads(session.figure(entry["id"], runs, view, panel))
                    csv = session.table(entry["id"], runs, view, panel)[0]

                    assert figure["data"]
                    assert len(csv.splitlines()) > 1


def test_compiled_runs(compiled: Path) -> None:
    """A compiled file lists its runs by file and name, without the runs that summarise others."""
    assert Session([compiled]).runs == ["study/a", "study/b"]


def test_band(compiled: Path) -> None:
    """A run with a summary gets its band, low to high, and its median; a run without one only its line."""
    session = Session([compiled])
    both = json.loads(session.figure("main_emission_absolute", ["study/a", "study/b"], None))
    traces = {trace["name"]: trace for trace in both["data"]}
    a, b = (json.loads(session.figure("main_emission_absolute", [run], None))["data"] for run in ("study/a", "study/b"))

    assert [trace["fill"] for trace in a if "fill" in trace] == ["tonexty"]
    assert not [trace for trace in b if "fill" in trace]
    assert traces["a low"]["y"] == pytest.approx([0.8 * y for y in traces["a median"]["y"]])
    assert traces["a high"]["y"] == pytest.approx([1.2 * y for y in traces["a median"]["y"]])


def test_plot_without_data(single: Path) -> None:
    """A plot of no runs, or of a view the runs lack, draws empty instead of failing."""
    session = Session([single])

    assert json.loads(session.figure("main_emission_absolute", [], None))["data"] == []
    assert json.loads(session.figure("main_fuel_consumed", session.runs, "no_such_view"))["data"] == []
    assert session.table("main_emission_absolute", [], None)[0].count("\n") == 1


def _values(path: Path, kind: str, node: str, attribute: str) -> dict[str, float | None]:
    """Return a series of one node of the results file by date, as ISO text; NaN as missing, as Lantern reads it."""
    import polars as pl

    rows = pl.read_parquet(path).filter(kind=kind, node=node, attribute=attribute)
    value = pl.when(pl.col("value").is_finite()).then(pl.col("value").cast(pl.Float64))

    return dict(rows.select(pl.col("date").cast(pl.String), value).iter_rows())


def _traces(session: Session, plot_id: str, view: str | None, runs: list[str] | None = None) -> list[dict[str, Any]]:
    traces: list[dict[str, Any]] = json.loads(session.figure(plot_id, runs or session.runs, view))["data"]

    return traces


def test_band_layer(single: Path) -> None:
    """A band layer draws its low edge, then its high edge filled down to it, once in the legend, and no line."""
    session = Session([single])
    low, high = (_values(single, "fleet", "fleet_a", a) for a in ("lowest_speed", "highest_speed"))
    traces = [trace for trace in _traces(session, "fleet_speed", "fleet_a") if trace["name"] == "Lowest to highest"]
    dates = [date[:10] for date in traces[0]["x"]]

    assert [(trace.get("fill"), trace["showlegend"]) for trace in traces] == [(None, False), ("tonexty", True)]
    assert traces[0]["y"] == pytest.approx([low[date] for date in dates], nan_ok=True)
    assert traces[1]["y"] == pytest.approx([high[date] for date in dates], nan_ok=True)
    assert traces[1]["customdata"] == traces[0]["y"]


def test_fleet_view(single: Path) -> None:
    """A plot split by fleet shows one fleet at a time, with the vessels the fleet has."""
    session, plot = Session([single]), "fleet_investment_metric"
    views = [view for view, _ in next(e for e in session.catalogue(session.runs) if e["id"] == plot)["views"]]
    panels = {view: [panel for panel, _ in session.panels(plot, session.runs, view)] for view in views}

    assert panels == {"fleet_a": ["vessel_methane", "vessel_oil"], "fleet_b": ["vessel_ammonia", "vessel_methanol"]}


def test_cap_and_floor(single: Path) -> None:
    """The compliance is compliant up to the threshold and non-compliant above; a regulation without threshold has none."""
    session, plot = Session([single]), "regulation_compliance"
    compliance, threshold = (_values(single, "regulation", "reg_intensity", f"shared_{a}") for a in ("compliance", "threshold"))
    traces = {trace["name"]: trace for trace in _traces(session, plot, "reg_intensity") if trace["showlegend"]}
    dates = [date[:10] for date in traces["Compliant"]["x"]]
    views = next(entry for entry in session.catalogue(session.runs) if entry["id"] == plot)["views"]

    assert traces["Compliant"]["y"] == pytest.approx([min(compliance[d], threshold[d]) for d in dates])
    assert traces["Non-compliant"]["customdata"] == pytest.approx([threshold[d] for d in dates])
    assert traces["Non-compliant"]["y"] == pytest.approx([max(compliance[d], threshold[d]) for d in dates])
    assert [view for view, _ in views] == ["reg_intensity"]


def test_band_keeps_its_colour(compiled: Path) -> None:
    """Runs of a plot with a band get a column of panels each, in the label colours, not the run colours."""
    session = Session([compiled])
    traces = _traces(session, "regulation_compliance", "reg_intensity", ["study/a", "study/b"])
    bands = [trace for trace in traces if trace["name"] == "Non-compliant"]

    assert {trace["xaxis"] for trace in bands} == {"x", "x2"}
    assert {trace["line"]["color"] for trace in bands} == {"#b95747"}
