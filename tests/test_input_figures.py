"""The figure and table of an input, drawn from its row and its calculator's data as lantern.inputs gives them."""

from __future__ import annotations

from importlib.util import find_spec
from typing import Any

import pytest

from lantern import input_figures
from lantern.config import load_config
from lantern.inputs import CALCULATORS, InputsError, Row

STYLE = load_config().style
# a surface's hover texts are a numpy array, and numpy comes with Navigate: without it, as in CI, they skip
NEEDS_NUMPY = pytest.mark.skipif(find_spec("numpy") is None, reason="numpy comes with Navigate")


def row(row_id: str, label: str, kind: str, node_type: str | None = None, preview: str | None = None) -> Row:
    calculator = kind == "node" and node_type in CALCULATORS
    plottable = kind in {"calculator", "number"} or calculator
    return Row(id=row_id, label=label, kind=kind, node_type=node_type, preview=preview, expandable=False, plottable=plottable)


TRADE_GROWTH = row("Fleet:fleet_a/TradeGrowth", "TradeGrowth", "calculator", "Forecast", "fc_trade_growth")
FORECAST = {
    "node_type": "Forecast",
    "shape": "series",
    "name": "fc_trade_growth",
    "multiplier": 1.0,
    "addition": 0.0,
    "bounds": [0.0, 1.0],
    "x": [1.0, 6.0, 11.0],
    "y": [0.03, 0.04, 0.05],
    "interpolate": "PREVIOUS",
    "dates": ["2025-01-01", "2030-01-01", "2035-01-01"],
}
LEAD_TIME = row("Vessel:vessel_oil/LeadTime", "LeadTime", "number", preview="2")
TWO = {"node_type": None, "shape": "value", "value": 2.0}
LOAD = row("Vessel:vessel_oil/PropulsionLoad", "PropulsionLoad", "calculator", "Surface", "surface_load")
SURFACE = {
    "node_type": "Surface",
    "shape": "grid",
    "name": "surface_load",
    "multiplier": 1.0,
    "addition": 0.0,
    "bounds": [0.0, None],
    "x": [6.5, 10.5],
    "y": [0.0, 1.0],
    "z": [[0.5, 1.6], [0.8, 2.3]],
    "interpolate": "LINEAR",
}
LOAD_B = row("Vessel:vessel_methanol/PropulsionLoad", "PropulsionLoad", "calculator", "Surface", "surface_strict")
LOAD_C = row("Vessel:vessel_ammonia/PropulsionLoad", "PropulsionLoad", "calculator", "Surface", "surface_load")
SURFACE_B = {**SURFACE, "name": "surface_strict", "x": [0.0, 30.0], "z": [[0.0, 20.0], [0.0, 28.0]]}


@pytest.mark.parametrize(
    ("input_row", "leaf", "views"),
    [
        (TRADE_GROWTH, FORECAST, ["figure", "table"]),
        (LEAD_TIME, TWO, ["figure", "table"]),
        (row("Fleet:fleet_a/SpeedAlignment", "SpeedAlignment", "choice", preview="FLEET"), None, ["table"]),
    ],
)
def test_views(input_row: Row, leaf: Any, views: list[str]) -> None:
    """A calculator or a number is drawn and tabled; any other input is tabled."""
    assert [value for value, _ in input_figures.views([(input_row, leaf)])] == views


def test_a_forecast_is_its_values_over_time() -> None:
    figure = input_figures.build([(TRADE_GROWTH, FORECAST)], STYLE)
    trace = figure.data[0]

    assert (trace.type, list(trace.x), list(trace.y)) == ("scatter", FORECAST["dates"], FORECAST["y"])
    assert trace.line.shape == "hv"  # PREVIOUS holds a value until the next point
    assert figure.layout.yaxis.title.text == "TradeGrowth"
    assert figure.layout.meta["title"] == "TradeGrowth of Fleet fleet_a · Forecast fc_trade_growth"
    assert figure.layout.meta["note"] == "Navigate applies bounds 0.0 to 1.0"


@NEEDS_NUMPY
def test_a_surface_is_a_surface_in_3d_each_point_named_with_its_exact_value() -> None:
    figure = input_figures.build([(LOAD, SURFACE)], STYLE)
    surface, points = figure.data
    scene = figure.layout.scene

    assert (surface.type, points.type) == ("surface", "scatter3d")
    assert [list(line) for line in surface.z] == SURFACE["z"]
    assert (list(surface.x), list(surface.y)) == (SURFACE["x"], SURFACE["y"])
    assert surface.text[0][1] == "x: 10.5<br>y: 0<br>PropulsionLoad: 1.6"  # z by y, then x
    assert (list(points.x), list(points.z)) == ([6.5, 10.5, 6.5, 10.5], [0.5, 1.6, 0.8, 2.3])
    assert list(points.text) == [line for row in surface.text for line in row]
    assert (scene.xaxis.title.text, scene.yaxis.title.text, scene.zaxis.title.text) == ("x", "y", "PropulsionLoad")
    # green the lowest value, yellow the middle, red the highest
    colors = figure.layout.coloraxis
    assert surface.coloraxis == "coloraxis"
    assert [colors.colorscale[i][1] for i in (0, 5, -1)] == ["rgb(0,104,55)", "rgb(255,255,191)", "rgb(165,0,38)"]
    assert (colors.cmin, colors.cmax, colors.colorbar.title.text) == (0.5, 2.3, "PropulsionLoad")
    assert figure.layout.meta["note"] == "Values read through the calculator: its multiplier, addition and bounds applied"


@NEEDS_NUMPY
def test_a_nearest_timetable_is_steps_halfway_between_its_points() -> None:
    """Navigate takes the nearest point's value: each holds to the midpoint, the day halfway between dates."""
    timetable = {**SURFACE, "node_type": "Timetable", "interpolate": "NEAREST", "dates": ["2025-01-01", "2035-01-01"]}
    figure = input_figures.build([(LOAD, timetable)], STYLE)
    surface, points = figure.data

    assert list(surface.x) == ["2025-01-01", "2030-01-01", "2030-01-01", "2035-01-01"]
    assert list(surface.y) == [0.0, 0.5, 0.5, 1.0]
    assert [list(line) for line in surface.z] == [[0.5, 0.5, 1.6, 1.6]] * 2 + [[0.8, 0.8, 2.3, 2.3]] * 2
    assert surface.text[1][2] == "Date: 2035-01-01<br>y: 0<br>PropulsionLoad: 1.6"  # a step names its point
    assert list(points.x) == ["2025-01-01", "2035-01-01"] * 2
    assert figure.layout.scene.xaxis.title.text == "Date"
    assert figure.layout.meta["note"].endswith("; between points, the nearest point's value")


@NEEDS_NUMPY
def test_a_point_names_its_value_in_full_and_one_with_none_is_a_hole() -> None:
    surface = {**SURFACE, "z": [[0.1 + 0.2, None], [0.8, 2.0]]}
    figure = input_figures.build([(LOAD, surface)], STYLE)

    assert figure.data[0].text[0][0] == "x: 6.5<br>y: 0<br>PropulsionLoad: 0.30000000000000004"
    assert figure.data[0].text[1][1].endswith("PropulsionLoad: 2")  # as the table view spells 2.0
    assert list(figure.data[1].z) == [0.1 + 0.2, 0.8, 2.0]


@NEEDS_NUMPY
def test_two_surfaces_compared_share_a_box_each_paler_and_see_through() -> None:
    figure = input_figures.build([(LOAD, SURFACE), (LOAD_B, SURFACE_B)], STYLE)
    first, _, second, second_points = figure.data

    assert [trace.type for trace in figure.data] == ["surface", "scatter3d", "surface", "scatter3d"]
    assert first.opacity == second.opacity < 1
    # one scale of colours, the layout's: a colour is one value on either, its bar there with either hidden
    colors = figure.layout.coloraxis
    assert first.coloraxis == second.coloraxis == "coloraxis"
    assert colors.colorscale[0][1] != "rgb(0,104,55)"  # the colours of one alone, paler
    assert (colors.cmin, colors.cmax) == (0.0, 28.0)
    assert [first.name, second.name] == ["Vessel vessel_oil", "Vessel vessel_methanol"]
    assert figure.layout.showlegend
    assert second_points.legendgroup == second.name  # the legend hides a surface's points too
    assert second.text[0][1] == "Vessel vessel_methanol<br>x: 30<br>y: 0<br>PropulsionLoad: 20"
    assert figure.layout.meta["title"] == "PropulsionLoad of Vessel vessel_oil vs Vessel vessel_methanol"
    assert figure.layout.meta["colors"] == {}  # their colours are their values', so the tree marks none


def test_surfaces_compared_share_a_table_of_their_points() -> None:
    csv, _ = input_figures.table([(LOAD, SURFACE), (LOAD_B, SURFACE_B)])

    assert csv.splitlines() == [
        "x,y,Vessel vessel_oil,Vessel vessel_methanol",
        "0.0,0.0,,0.0",
        "0.0,1.0,,0.0",
        "6.5,0.0,0.5,",
        "6.5,1.0,0.8,",
        "10.5,0.0,1.6,",
        "10.5,1.0,2.3,",
        "30.0,0.0,,20.0",
        "30.0,1.0,,28.0",
    ]


def test_a_number_shows_its_value() -> None:
    figure = input_figures.build([(LEAD_TIME, TWO)], STYLE)

    assert (figure.data[0].type, figure.data[0].value) == ("indicator", 2.0)


def test_the_table_view_of_a_surface_has_a_column_per_x() -> None:
    figure = input_figures.build([(LOAD, SURFACE)], STYLE, "table")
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
    table = input_figures.build([(input_row, None)], STYLE).data[0]

    assert [list(column) for column in table.cells["values"]] == [[input_row["label"]], [value]]


def test_a_view_an_input_lacks_falls_back_to_its_first() -> None:
    choice = row("Fleet:fleet_a/SpeedAlignment", "SpeedAlignment", "choice", preview="FLEET")

    assert input_figures.build([(choice, None)], STYLE, "figure").layout.meta["view"] == "table"


def test_the_csv_of_a_forecast() -> None:
    csv, name = input_figures.table([(TRADE_GROWTH, FORECAST)])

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
    leaf = {
        "node_type": "Expression",
        "shape": "series",
        "text": TEXT,
        "x": [1.0, 2.0],
        "y": [3.0, 4.0],
        "interpolate": "PREVIOUS",
        "dates": ["2026-01-01", "2027-01-01"],
    }
    figure = input_figures.build([(CAPEX, leaf)], STYLE)
    csv, name = input_figures.table([(CAPEX, leaf)])

    assert (figure.data[0].type, list(figure.data[0].x), figure.data[0].line.shape) == (
        "scatter",
        ["2026-01-01", "2027-01-01"],
        "hv",
    )
    assert figure.layout.meta["title"] == "Capex of Vessel mainline_oil"
    assert figure.layout.meta["note"] == f"<{TEXT}>, at each time step of the run"
    assert (csv, name) == ("Date,Capex\n2026-01-01,3.0\n2027-01-01,4.0\n", "Capex of Vessel mainline_oil.csv")


def test_an_expression_of_one_value_shows_it_and_its_text() -> None:
    leaf = {"node_type": "Expression", "shape": "value", "text": "0.05 * 2", "value": 0.1}
    figure = input_figures.build([(CAPEX, leaf)], STYLE)
    table = input_figures.build([(CAPEX, leaf)], STYLE, "table").data[0]

    assert (figure.data[0].type, figure.data[0].value) == ("indicator", 0.1)
    assert [list(column) for column in table.cells["values"]] == [["0.05 * 2"], [0.1]]


def test_an_expression_lantern_does_not_evaluate_is_its_text() -> None:
    leaf = {"node_type": "Expression", "shape": "text", "text": 'Curve("c") * 2'}
    figure = input_figures.build([(CAPEX, leaf)], STYLE, "figure")

    assert input_figures.views([(CAPEX, leaf)]) == [["table", "Table"]]
    assert (figure.data[0].type, figure.layout.meta["note"]) == ("table", '<Curve("c") * 2>, not evaluated here')


def test_what_navigate_applies_on_top_of_a_table_is_noted() -> None:
    leaf = {**FORECAST, "multiplier": 2.0, "addition": 0.5, "bounds": [None, 3.0]}

    assert input_figures.build([(TRADE_GROWTH, leaf)], STYLE).layout.meta["note"] == (
        "Navigate applies addition 0.5, then multiplier 2.0, then bounds -∞ to 3.0"
    )


@pytest.mark.parametrize(
    ("input_row", "title"),
    [
        (row("Forecast:fc_trade_growth", "fc_trade_growth", "node", "Forecast"), "Forecast fc_trade_growth"),
        (row("Vessel:vessel_oil/LeadTime", "LeadTime", "number", preview="2"), "LeadTime of Vessel vessel_oil"),
        (row("Fleet", "Fleet", "type"), "Fleet"),
    ],
)
def test_titles(input_row: Row, title: str) -> None:
    leaf = {**FORECAST} if input_row["kind"] == "node" else None

    assert input_figures.title([(input_row, leaf)]) == title


# --- inputs compared in one figure ---------------------------------------------------------------------------------------

TRADE_GROWTH_B = row("Fleet:fleet_b/TradeGrowth", "TradeGrowth", "calculator", "Forecast", "fc_b")
FORECAST_B = {
    **FORECAST,
    "name": "fc_b",
    "x": [1.0, 16.0],
    "y": [0.01, 0.02],
    "interpolate": "LINEAR",
    "dates": ["2025-01-01", "2040-01-01"],
}
CONSTANT_B = row("Fleet:fleet_b/TradeGrowth", "TradeGrowth", "number", preview="0.03")
THREE_PERCENT = {"node_type": None, "shape": "value", "value": 0.03}
LEAD_TIME_LNG = row("Vessel:vessel_lng/LeadTime", "LeadTime", "number", preview="3")
THREE = {"node_type": None, "shape": "value", "value": 3.0}
CURVE_ROW = row("Vessel:vessel_oil/PropulsionLoad", "PropulsionLoad", "calculator", "Curve", "c")
CURVE = {
    "node_type": "Curve",
    "shape": "series",
    "name": "c",
    "multiplier": 1.0,
    "addition": 0.0,
    "bounds": [None, None],
    "x": [0.0, 1.0],
    "y": [1.0, 2.0],
    "interpolate": "LINEAR",
}
CHOICE_A = row("Fleet:fleet_a/SpeedAlignment", "SpeedAlignment", "choice", preview="FLEET")
CHOICE_B = row("Fleet:fleet_b/SpeedAlignment", "SpeedAlignment", "choice", preview="INDIVIDUAL")
MEMORY = row("Fleet:fleet_b/Memory", "Memory", "number", preview="0.5")
PLANT_LEAD_TIME = row("Plant:plant_a/LeadTime", "LeadTime", "number", preview="4")
CURVE_ROW_LNG = row("Vessel:vessel_lng/PropulsionLoad", "PropulsionLoad", "calculator", "Curve", "c")
# items of commands are keyed by a fuel, a technology or a route, which items of other commands share
FUEL_PRICE_A = row("Port:port_a/set_fuel_price/1", "lng", "number", preview="450")
FUEL_PRICE_B = row("Port:port_b/set_fuel_price/1", "lng", "number", preview="500")
METHANOL_PRICE_B = row("Port:port_b/set_fuel_price/2", "methanol", "number", preview="700")
HANDLING_COST_B = row("Port:port_b/set_handling_cost/1", "lng", "number", preview="20")


def number(input_row: Row) -> dict[str, Any]:
    return {"node_type": None, "shape": "value", "value": float(str(input_row["preview"]))}


def test_values_over_time_compared_are_lines_on_one_time_axis() -> None:
    inputs = [(TRADE_GROWTH, FORECAST), (TRADE_GROWTH_B, FORECAST_B)]
    figure = input_figures.build(inputs, STYLE)
    csv, name = input_figures.table(inputs)

    assert [(trace.type, trace.name, trace.line.color) for trace in figure.data] == [
        ("scatter", "Fleet fleet_a", STYLE.palette[0]),
        ("scatter", "Fleet fleet_b", STYLE.palette[1]),
    ]
    assert [trace.line.shape for trace in figure.data] == ["hv", "linear"]  # each read as Navigate reads it
    assert figure.layout.yaxis.title.text == "TradeGrowth"
    assert figure.layout.meta["title"] == "TradeGrowth of Fleet fleet_a vs Fleet fleet_b"
    assert figure.layout.meta["colors"] == {TRADE_GROWTH["id"]: STYLE.palette[0], TRADE_GROWTH_B["id"]: STYLE.palette[1]}
    assert figure.layout.meta["note"] == "Fleet fleet_a and Fleet fleet_b: Navigate applies bounds 0.0 to 1.0"
    # a date one has no point at is blank: the table shows the points as written, not read between
    assert csv == (
        "Date,Fleet fleet_a,Fleet fleet_b\n2025-01-01,0.03,0.01\n2030-01-01,0.04,\n2035-01-01,0.05,\n2040-01-01,,0.02\n"
    )
    assert name == "TradeGrowth of Fleet fleet_a vs Fleet fleet_b.csv"


def test_a_number_compared_with_values_over_time_is_a_line_at_its_value() -> None:
    """Navigate reads a number in place of a calculator as that value at every time."""
    inputs = [(TRADE_GROWTH, FORECAST), (CONSTANT_B, THREE_PERCENT)]
    constant = input_figures.build(inputs, STYLE).data[1]
    csv, _ = input_figures.table(inputs)

    assert (constant.mode, list(constant.x), list(constant.y)) == ("lines", ["2025-01-01", "2035-01-01"], [0.03, 0.03])
    assert csv == "Date,Fleet fleet_a,Fleet fleet_b\n2025-01-01,0.03,0.03\n2030-01-01,0.04,0.03\n2035-01-01,0.05,0.03\n"


def test_single_values_compared_are_bars() -> None:
    inputs = [(LEAD_TIME, TWO), (LEAD_TIME_LNG, THREE)]
    figure = input_figures.build(inputs, STYLE)
    table = input_figures.build(inputs, STYLE, "table").data[0]

    assert (figure.data[0].type, list(figure.data[0].x), list(figure.data[0].y)) == (
        "bar",
        ["Vessel vessel_oil", "Vessel vessel_lng"],
        [2.0, 3.0],
    )
    assert list(figure.data[0].marker.color) == list(STYLE.palette[:2])
    assert [list(column) for column in table.cells["values"]] == [["Vessel vessel_oil", "Vessel vessel_lng"], ["2", "3"]]


def test_inputs_with_no_figure_compared_share_a_table() -> None:
    inputs = [(CHOICE_A, None), (CHOICE_B, None)]
    figure = input_figures.build(inputs, STYLE, "figure")

    assert input_figures.views(inputs) == [["table", "Table"]]
    assert figure.layout.meta["title"] == "SpeedAlignment of Fleet fleet_a vs Fleet fleet_b"
    assert [list(column) for column in figure.data[0].cells["values"]] == [
        ["Fleet fleet_a", "Fleet fleet_b"],
        ["FLEET", "INDIVIDUAL"],
    ]


def test_a_number_joins_an_expression_lantern_does_not_evaluate_in_a_table() -> None:
    capex = row("Vessel:mainline_lng/Capex", "Capex", "number", preview="5")
    text = {"node_type": "Expression", "shape": "text", "text": 'Curve("c") * 2'}
    inputs = [(CAPEX, text), (capex, number(capex))]
    figure = input_figures.build(inputs, STYLE, "figure")

    assert input_figures.views(inputs) == [["table", "Table"]]
    assert [list(column) for column in figure.data[0].cells["values"]] == [
        ["Vessel mainline_oil", "Vessel mainline_lng"],
        ['<Curve("c") * 2>', "5"],
    ]


def test_one_input_has_no_colours_to_mark() -> None:
    assert input_figures.build([(TRADE_GROWTH, FORECAST)], STYLE).layout.meta["colors"] == {}


@pytest.mark.parametrize(
    ("inputs", "message"),
    [
        (
            [(TRADE_GROWTH, FORECAST), (MEMORY, None)],
            "Only one attribute of nodes of one type can be compared: these are Fleet TradeGrowth and Fleet Memory",
        ),
        (
            [(LEAD_TIME, TWO), (PLANT_LEAD_TIME, None)],
            "Only one attribute of nodes of one type can be compared: these are Vessel LeadTime and Plant LeadTime",
        ),
        ([(FUEL_PRICE_B, None), (HANDLING_COST_B, None)], "these are Port set_fuel_price and Port set_handling_cost"),
        ([(LOAD, SURFACE), (CURVE_ROW_LNG, CURVE)], "A Surface or a Timetable can be compared only with another Surface"),
        ([(LOAD, SURFACE), (LOAD_B, SURFACE_B), (LOAD_C, SURFACE)], "Two Surfaces or Timetables can be compared at a time"),
        (
            [(LOAD, SURFACE), (LOAD_B, {**SURFACE_B, "node_type": "Timetable", "dates": ["2025-01-01", "2055-01-01"]})],
            "A Surface and a Timetable cannot share a figure: one is against x, the other against dates",
        ),
        ([(TRADE_GROWTH, FORECAST), (TRADE_GROWTH_B, CURVE)], "cannot share a figure: values over time and curves against x"),
        (
            [(TRADE_GROWTH, FORECAST), (TRADE_GROWTH_B, {**CURVE, "shape": "text", "text": "x"})],
            "cannot share a figure: values over time and inputs with no figure",
        ),
        ([], "Name an input to draw"),
    ],
)
def test_inputs_that_cannot_share_a_figure_are_refused(inputs: Any, message: str) -> None:
    with pytest.raises(InputsError, match=message):
        input_figures.build(inputs, STYLE)

    with pytest.raises(InputsError, match=message):
        input_figures.table(inputs)


def test_inputs_compared_that_reference_one_calculator_say_so() -> None:
    """Their lines lie on one another, so one seems missing."""
    other = row("Vessel:vessel_lng/PropulsionLoad", "PropulsionLoad", "calculator", "Curve", "c")
    lead = row("Vessel:vessel_ammonia/PropulsionLoad", "PropulsionLoad", "calculator", "Curve", "d")
    figure = input_figures.build([(CURVE_ROW, CURVE), (other, CURVE), (lead, {**CURVE, "name": "d"})], STYLE)

    assert figure.layout.meta["note"] == "Vessel vessel_oil and Vessel vessel_lng reference the same Curve c"


def test_items_of_one_command_compared_are_named_by_it_too() -> None:
    """A command's items are one attribute: the fuel prices of one port compare, each named in full."""
    inputs = [(FUEL_PRICE_B, number(FUEL_PRICE_B)), (METHANOL_PRICE_B, number(METHANOL_PRICE_B))]
    figure = input_figures.build(inputs, STYLE)

    assert list(figure.data[0].x) == ["set_fuel_price lng of Port port_b", "set_fuel_price methanol of Port port_b"]
    assert figure.layout.meta["title"] == "set_fuel_price lng of Port port_b vs set_fuel_price methanol of Port port_b"
    assert figure.layout.yaxis.title.text == "set_fuel_price"
    assert input_figures.title(inputs[:1]) == "set_fuel_price lng of Port port_b"


def test_one_item_of_nodes_compared_is_named_once() -> None:
    inputs = [(FUEL_PRICE_A, number(FUEL_PRICE_A)), (FUEL_PRICE_B, number(FUEL_PRICE_B))]

    assert input_figures.build(inputs, STYLE).layout.meta["title"] == "set_fuel_price lng of Port port_a vs Port port_b"


def test_inputs_their_names_do_not_tell_apart_are_named_by_id() -> None:
    """A list may hold one node twice: its two items are one name, so the legend names them by id."""
    first, second = (
        row(f"Producer:producer_global/InitialAgeDistribution/{i}", "c", "calculator", "Curve", "c") for i in (0, 1)
    )
    figure = input_figures.build([(first, CURVE), (second, CURVE)], STYLE)

    assert [trace.name for trace in figure.data] == [first["id"], second["id"]]
    assert figure.layout.yaxis.title.text == "InitialAgeDistribution"
