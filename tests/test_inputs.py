"""
The input tree of a deck, read by Navigate's parser.

These tests need Navigate and a checkout of navigate-zcs for its decks: attribute_coverage, written in hardcoded values,
and example_1, built from modules. The checkout is NAVIGATE_REPO, else the root of an editable Navigate install, else
navigate-zcs/ beside the tests, where the navigate workflow checks it out. Without Navigate or a checkout they skip, as in
the CI workflow, which installs no Navigate.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from lantern.inputs import ROOT_TYPES, Inputs, InputsError, Row, _command_attribute, _snake

navigate = pytest.importorskip("navigate")

COVERAGE = "tests/end_to_end/simulations/attribute_coverage/attribute_coverage.nav"
EXAMPLE = "simulations/examples/example_1/example_1.nav"


def _checkout() -> Path | None:
    candidates = [
        os.environ.get("NAVIGATE_REPO"),
        Path(navigate.__file__).parents[1],
        Path(__file__).parents[1] / "navigate-zcs",
    ]

    return next((Path(c) for c in candidates if c and (Path(c) / COVERAGE).is_file()), None)


REPO = _checkout()
pytestmark = pytest.mark.skipif(REPO is None, reason="no navigate-zcs checkout with Navigate's decks")


@pytest.fixture(scope="module")
def coverage() -> Inputs:
    assert REPO is not None
    return Inputs(REPO / COVERAGE, REPO / "assumptions")


@pytest.fixture(scope="module")
def example() -> Inputs:
    assert REPO is not None
    return Inputs(REPO / EXAMPLE, REPO / "assumptions")


def _row(rows: list[Row], label: str) -> Row:
    return next(row for row in rows if row["label"] == label)


def test_the_roots_are_navigates_root_types(coverage: Inputs) -> None:
    from navigate.parser._prune import ROOT_TYPES as NAVIGATE_ROOT_TYPES

    assert tuple(t.value for t in NAVIGATE_ROOT_TYPES) == ROOT_TYPES
    assert {row["label"]: row["preview"] for row in coverage.roots()} == {
        "Emission": "3 nodes",
        "Fleet": "2 nodes",
        "Fuel": "8 nodes",
        "Levy": "3 nodes",
        "Producer": "1 node",
        "Regulation": "5 nodes",
    }


def test_a_root_type_unfolds_into_its_nodes(coverage: Inputs) -> None:
    rows = coverage.children("Fleet")

    assert [row["id"] for row in rows] == ["Fleet:fleet_a", "Fleet:fleet_b"]
    assert all(row["kind"] == "node" and row["expandable"] for row in rows)


def test_a_fleet_unfolds_to_its_vessels_attributes(coverage: Inputs) -> None:
    """The ticket's path: Fleet, its Vessels, a Vessel, its PropulsionLoad."""
    vessels = _row(coverage.children("Fleet:fleet_a"), "Vessels")
    items = coverage.children(vessels["id"])
    load = _row(coverage.children(items[0]["id"]), "PropulsionLoad")

    assert (vessels["kind"], vessels["preview"]) == ("list", "2 items")
    assert [(row["label"], row["kind"], row["node_type"]) for row in items] == [
        ("vessel_oil", "reference", "Vessel"),
        ("vessel_methane", "reference", "Vessel"),
    ]
    assert (load["id"], load["kind"], load["preview"]) == ("Vessel:vessel_oil/PropulsionLoad", "number", "10")


def test_an_attribute_the_deck_leaves_unset_has_no_row(example: Inputs) -> None:
    fleet = example._nodes["Fleet:mainlines"]
    unset = [name for name in fleet.deck_attributes if getattr(fleet, _snake(name)) is None]
    labels = {row["label"] for row in example.children("Fleet:mainlines")}

    assert unset
    assert labels.isdisjoint(unset)


def test_a_command_unfolds_into_the_entries_the_deck_sets(coverage: Inputs) -> None:
    command = _row(coverage.children("Fleet:fleet_a"), "set_conversion_cost")
    entries = coverage.children(command["id"])

    assert (command["kind"], command["preview"]) == ("command", "1 entry")
    assert [(row["label"], row["preview"]) for row in entries] == [("vessel_oil / vessel_methane", "1e+07")]


def test_an_expression_unfolds_into_its_calculators(example: Inputs) -> None:
    capex = _row(example.children("Vessel:mainline_oil"), "Capex")
    parts = example.children(capex["id"])

    assert capex["kind"] == "expression"
    assert capex["preview"] is not None
    assert capex["preview"].startswith('Forecast("container_15000_teu_capex") + ')
    assert [(row["label"], row["kind"], row["plottable"]) for row in parts] == [
        ("container_15000_teu_capex", "calculator", True),
        ("container_15000_teu_supply_system_oil_capex", "calculator", True),
    ]


@pytest.mark.parametrize("deck", ["coverage", "example"])
def test_every_node_is_reached_from_the_roots(deck: str, request: pytest.FixtureRequest) -> None:
    """Through attributes, expressions and commands alike; a node reached only through an expression is a common case."""
    inputs: Inputs = request.getfixturevalue(deck)
    reached: set[str] = set()
    queue = [row["id"] for row in inputs.roots()]

    while queue:
        row_id = queue.pop()
        value = inputs._lookup(row_id) if row_id not in ROOT_TYPES else None
        node_id = f"{value.type.value}:{value.name}" if hasattr(value, "deck_attributes") else None

        if node_id in reached:
            continue
        if node_id:
            reached.add(node_id)

        queue += [row["id"] for row in inputs.children(row_id) if row["expandable"] or row["plottable"]]

    assert reached == set(inputs._nodes)


@pytest.mark.parametrize("deck", ["coverage", "example"])
def test_every_command_is_found_on_its_node(deck: str, request: pytest.FixtureRequest) -> None:
    """Navigate does not say where a command keeps its values; the naming it follows does, if it still holds."""
    inputs: Inputs = request.getfixturevalue(deck)
    nodes = inputs._nodes.items()
    missing = [f"{node_id}.{c}" for node_id, n in nodes for c in n.deck_commands if not _command_attribute(n, c)]

    assert missing == []


def test_a_forecast_leaf_has_the_dates_of_its_table(coverage: Inputs) -> None:
    leaf = coverage.leaf("Forecast:fc_trade_growth")

    assert leaf["dates"] == ["2025-01-01", "2030-01-01", "2035-01-01"]
    assert leaf["y"] == [0.03, 0.04, 0.05]
    assert (leaf["multiplier"], leaf["addition"], leaf["bounds"]) == (1.0, 0.0, [0.0, 1.0])


def test_a_two_dimensional_leaf_has_a_value_per_point_of_its_grid(coverage: Inputs) -> None:
    surface = coverage.leaf("Surface:surface_load")
    timetable = coverage.leaf("Timetable:timetable_cost")

    for leaf in surface, timetable:
        assert isinstance(leaf["x"], list)
        assert isinstance(leaf["y"], list)
        assert [len(row) for row in leaf["z_applied"]] == [len(leaf["x"])] * len(leaf["y"])  # type: ignore[attr-defined]
    assert timetable["dates"] == ["2025-01-01", "2030-01-01", "2035-01-01"]
    assert timetable["bounds"] == [0.0, None]


def test_a_leaf_through_an_attribute_is_the_calculator_it_references(example: Inputs) -> None:
    row = _row(example.children("Vessel:mainline_oil"), "PropulsionLoad")

    assert row["kind"] == "calculator"
    assert row["plottable"]
    assert example.leaf(row["id"]) == example.leaf("Curve:container_15000_teu_propulsion_load")


def test_rows_and_leaves_are_strict_json(example: Inputs) -> None:
    """No NaN or Infinity, which the page's JSON.parse refuses."""
    rows = [row for node_id in example._nodes for row in example.children(node_id)]
    leaves = [example.leaf(node_id) for node_id, node in example._nodes.items() if node.type.value in {"Curve", "Forecast"}]

    json.dumps([rows, leaves], allow_nan=False)


@pytest.mark.parametrize(
    "row_id", ["Vessel:nowhere", "Fleet:fleet_a/Nothing", "Fleet:fleet_a/Vessels/7", "Fleet:fleet_a/Vessels/x"]
)
def test_an_id_not_in_the_deck_is_an_inputs_error(coverage: Inputs, row_id: str) -> None:
    with pytest.raises(InputsError, match=r"is not an input of attribute_coverage\.nav"):
        coverage.children(row_id)


def test_a_leaf_of_a_node_that_is_no_calculator_is_an_inputs_error(coverage: Inputs) -> None:
    with pytest.raises(InputsError, match="is not a calculator"):
        coverage.leaf("Fleet:fleet_a")


def test_a_deck_navigate_cannot_read_is_an_inputs_error(tmp_path: Path) -> None:
    deck = tmp_path / "broken.nav"
    deck.write_text('DEFINE\n  Fleet "f" { Nonsense = 1 }\n')

    with pytest.raises(InputsError, match="Navigate cannot read the deck"):
        Inputs(deck)

    with pytest.raises(InputsError, match="Navigate cannot read the deck"):
        Inputs(tmp_path / "missing.nav")


def test_the_output_side_never_imports_navigate() -> None:
    """Lantern without Navigate installed still shows results: only reading a deck imports it."""
    code = "import sys, lantern.__main__, lantern.inputs, lantern.server, lantern.session; print('navigate' in sys.modules)"
    imported = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()

    assert imported == "False"
