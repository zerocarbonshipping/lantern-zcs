"""The figure and table of an input, drawn from its row and its calculator's data as lantern.inputs gives them."""

from __future__ import annotations

import pytest

from lantern import input_figures
from lantern.config import load_config
from lantern.inputs import Row

STYLE = load_config().style


def row(row_id: str, label: str, kind: str, node_type: str | None = None, preview: str | None = None) -> Row:
    plottable = kind == "calculator" or (kind == "node" and node_type in {"Curve", "Forecast", "Surface", "Timetable"})
    return Row(id=row_id, label=label, kind=kind, node_type=node_type, preview=preview, expandable=False, plottable=plottable)


TRADE_GROWTH = row("Fleet:fleet_a/TradeGrowth", "TradeGrowth", "calculator", "Forecast", "fc_trade_growth")
FORECAST = {
    "id": "Forecast:fc_trade_growth",
    "node_type": "Forecast",
    "name": "fc_trade_growth",
    "multiplier": 1.0,
    "addition": 0.0,
    "bounds": [0.0, 1.0],
    "x": [1.0, 6.0, 11.0],
    "y": [0.03, 0.04, 0.05],
    "interpolate": "PREVIOUS",
    "dates": ["2025-01-01", "2030-01-01", "2035-01-01"],
}
LOAD = row("Vessel:vessel_oil/PropulsionLoad", "PropulsionLoad", "calculator", "Surface", "surface_load")
SURFACE = {
    "id": "Surface:surface_load",
    "node_type": "Surface",
    "name": "surface_load",
    "multiplier": 1.0,
    "addition": 0.0,
    "bounds": [0.0, None],
    "x": [6.5, 10.5],
    "y": [0.0, 1.0],
    "z_applied": [[0.5, 1.6], [0.8, 2.3]],
}


@pytest.mark.parametrize(
    ("input_row", "views"),
    [
        (TRADE_GROWTH, ["figure", "table"]),
        (row("Vessel:vessel_oil/LeadTime", "LeadTime", "number", preview="2"), ["figure", "table"]),
        (row("Fleet:fleet_a/SpeedAlignment", "SpeedAlignment", "choice", preview="FLEET"), ["table"]),
    ],
)
def test_views(input_row: Row, views: list[str]) -> None:
    """A calculator or a number is drawn and tabled; any other input is tabled."""
    assert [value for value, _ in input_figures.views(input_row)] == views


def test_a_forecast_is_its_values_over_time() -> None:
    figure = input_figures.build(TRADE_GROWTH, FORECAST, STYLE)
    trace = figure.data[0]

    assert (trace.type, list(trace.x), list(trace.y)) == ("scatter", FORECAST["dates"], FORECAST["y"])
    assert trace.line.shape == "hv"  # PREVIOUS holds a value until the next point
    assert figure.layout.yaxis.title.text == "TradeGrowth"
    assert figure.layout.meta["title"] == "TradeGrowth of Fleet fleet_a · Forecast fc_trade_growth"
    assert figure.layout.meta["note"] == "Navigate applies bounds 0.0 to 1.0"


def test_a_surface_is_a_heatmap_of_its_values_as_navigate_applies_them() -> None:
    figure = input_figures.build(LOAD, SURFACE, STYLE)

    assert figure.data[0].type == "heatmap"
    assert [list(line) for line in figure.data[0].z] == SURFACE["z_applied"]
    assert figure.layout.meta["note"] == "Values read through the calculator: its multiplier, addition and bounds applied"


def test_a_number_shows_its_value() -> None:
    figure = input_figures.build(row("Vessel:vessel_oil/LeadTime", "LeadTime", "number", preview="2"), None, STYLE)

    assert (figure.data[0].type, figure.data[0].value) == ("indicator", 2.0)


def test_the_table_view_of_a_surface_has_a_column_per_x() -> None:
    figure = input_figures.build(LOAD, SURFACE, STYLE, "table")
    table = figure.data[0]

    assert list(table.header["values"]) == ["y \\ x", "6.5", "10.5"]
    assert [list(column) for column in table.cells["values"]] == [[0.0, 1.0], [0.5, 0.8], [1.6, 2.3]]


@pytest.mark.parametrize(
    ("input_row", "value"),
    [
        (row("Process:methanol_synthesis/Feeds/0", "water", "reference", "Feedstock"), "Feedstock water"),
        (row("Plant:plant_methanol/set_feed_transport/0", "water", "reference", "Transport", "truck"), "Transport truck"),
        (row("Fleet:fleet_a/SpeedAlignment", "SpeedAlignment", "choice", preview="FLEET"), "FLEET"),
    ],
)
def test_the_table_of_an_input_with_no_figure_names_its_value(input_row: Row, value: str) -> None:
    """A reference to a node the deck sets nothing on is a leaf: its table names the node, by type and name."""
    table = input_figures.build(input_row, None, STYLE).data[0]

    assert [list(column) for column in table.cells["values"]] == [[input_row["label"]], [value]]


def test_a_view_an_input_lacks_falls_back_to_its_first() -> None:
    choice = row("Fleet:fleet_a/SpeedAlignment", "SpeedAlignment", "choice", preview="FLEET")

    assert input_figures.build(choice, None, STYLE, "figure").layout.meta["view"] == "table"


def test_the_csv_of_a_forecast() -> None:
    csv, name = input_figures.table(TRADE_GROWTH, FORECAST)

    assert csv == "Date,TradeGrowth\n2025-01-01,0.03\n2030-01-01,0.04\n2035-01-01,0.05\n"
    assert name == "TradeGrowth of Fleet fleet_a Forecast fc_trade_growth.csv"


CAPEX = Row(
    id="Vessel:mainline_oil/Capex",
    label="Capex",
    kind="expression",
    node_type=None,
    preview='Forecast("a") + Forecast("b")',
    expandable=True,
    plottable=True,
)
TEXT = 'Forecast("a") + Forecast("b")'


def test_an_expression_over_time_is_its_value_at_each_time_step() -> None:
    leaf = {"node_type": "Expression", "text": TEXT, "x": [1.0, 2.0], "y": [3.0, 4.0], "dates": ["2026-01-01", "2027-01-01"]}
    figure = input_figures.build(CAPEX, leaf, STYLE)
    csv, name = input_figures.table(CAPEX, leaf)

    assert (figure.data[0].type, list(figure.data[0].x), figure.data[0].line.shape) == (
        "scatter",
        ["2026-01-01", "2027-01-01"],
        "hv",
    )
    assert figure.layout.meta["title"] == "Capex of Vessel mainline_oil"
    assert figure.layout.meta["note"] == f"<{TEXT}>, at each time step of the run"
    assert (csv, name) == ("Date,Capex\n2026-01-01,3.0\n2027-01-01,4.0\n", "Capex of Vessel mainline_oil.csv")


def test_an_expression_of_one_value_shows_it_and_its_text() -> None:
    leaf = {"node_type": "Expression", "text": "0.05 * 2", "value": 0.1}
    figure = input_figures.build(CAPEX, leaf, STYLE)
    table = input_figures.build(CAPEX, leaf, STYLE, "table").data[0]

    assert (figure.data[0].type, figure.data[0].value) == ("indicator", 0.1)
    assert [list(column) for column in table.cells["values"]] == [["0.05 * 2"], [0.1]]


def test_an_expression_lantern_does_not_evaluate_is_its_text() -> None:
    leaf = {"node_type": "Expression", "text": 'Curve("c") * 2'}
    figure = input_figures.build(CAPEX, leaf, STYLE, "figure")

    assert input_figures.views(CAPEX, leaf) == [["table", "Table"]]
    assert (figure.data[0].type, figure.layout.meta["note"]) == ("table", '<Curve("c") * 2>, not evaluated here')


@pytest.mark.parametrize(
    ("input_row", "title"),
    [
        (row("Forecast:fc_trade_growth", "fc_trade_growth", "node", "Forecast"), "Forecast fc_trade_growth"),
        (row("Vessel:vessel_oil/LeadTime", "LeadTime", "number", preview="2"), "LeadTime of Vessel vessel_oil"),
        (row("Fleet", "Fleet", "type"), "Fleet"),
    ],
)
def test_titles(input_row: Row, title: str) -> None:
    leaf = {**FORECAST} if input_row["plottable"] else None

    assert input_figures.title(input_row, leaf) == title
