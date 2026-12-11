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
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import pytest

from lantern import input_figures
from lantern.inputs import ROOT_TYPES, Inputs, InputsError, Row, _command_attribute, _text, _value
from lantern.session import Session

if TYPE_CHECKING:
    from collections.abc import Callable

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


def _copy_coverage(folder: Path) -> Path:
    """Copy attribute_coverage and its includes into a folder, to change; the deck's path there."""
    assert REPO is not None
    shutil.copytree((REPO / COVERAGE).parent, folder, dirs_exist_ok=True)

    return folder / Path(COVERAGE).name


def _written_before(run: Path, folder: Path) -> float:
    """Date each file in a folder a day before the run was made, as files untouched since; when it was made, as POSIX."""
    made = datetime.fromisoformat(str(Session([run]).files["attribute_coverage"].provenance["created"])).timestamp()

    for path in folder.rglob("*"):
        os.utime(path, (made - 86400, made - 86400))

    return made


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
    unset = [name for name in fleet.deck_attributes if _value(fleet, name) is None]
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


def test_an_expression_over_forecasts_is_its_value_at_each_time_step_of_the_run(example: Inputs) -> None:
    from navigate.util.dates import dates_to_years

    capex = _row(example.children("Vessel:mainline_oil"), "Capex")
    leaf = example.leaf(capex["id"])
    expression: Any = example._lookup(capex["id"])

    assert capex["plottable"]
    assert capex["expandable"]
    assert leaf["text"] == repr(expression)
    assert leaf["dates"] == [str(date) for date in example.dates]
    assert leaf["y"] == list(expression.get(dates_to_years(example.dates, example.dates[0])))


def test_an_expression_of_no_forecast_is_one_value(coverage: Inputs) -> None:
    """attribute_coverage's JumpStart = <0.05 * 2>, of no calculator."""
    jump = next(r for node_id in coverage._nodes for r in coverage.children(node_id) if r["label"] == "JumpStart")
    leaf = coverage.leaf(jump["id"])

    assert (jump["kind"], jump["expandable"], jump["plottable"]) == ("expression", False, True)
    assert (leaf["text"], leaf["value"]) == ("0.05 * 2", 0.1)


@pytest.mark.parametrize("deck", ["coverage", "example"])
def test_every_node_is_reached_from_the_roots(deck: str, request: pytest.FixtureRequest) -> None:
    """
    Through attributes, expressions and commands alike; a node reached only through an expression is a common case.

    A node the deck sets nothing on is reached as a leaf, a row that references it.
    """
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

        queue += [row["id"] for row in inputs.children(row_id) if row["expandable"] or row["node_type"]]

    assert reached == set(inputs._nodes)


@pytest.mark.parametrize("deck", ["coverage", "example"])
def test_a_row_unfolds_if_and_only_if_it_has_rows(deck: str, request: pytest.FixtureRequest) -> None:
    """A reference to a node the deck sets nothing on, such as a Feedstock named only, is no row to unfold."""
    inputs: Inputs = request.getfixturevalue(deck)
    seen: set[str] = set()
    queue = inputs.roots()
    wrong = []

    while queue:
        row = queue.pop()

        if row["id"] in seen:
            continue
        seen.add(row["id"])
        children = inputs.children(row["id"])

        if row["expandable"] != bool(children):
            wrong.append(row["id"])
        queue += children

    assert wrong == []


def test_a_reference_to_a_node_the_deck_sets_nothing_on_is_a_leaf(coverage: Inputs) -> None:
    row = coverage.row("Process:methanol_synthesis/Feeds/0")

    assert (row["label"], row["kind"], row["node_type"]) == ("water", "reference", "Feedstock")
    assert not row["expandable"]
    assert not row["plottable"]


@pytest.mark.parametrize(
    ("value", "text"), [(10, "10"), (1e7, "1e+07"), (0.25, "0.25"), (0.988988988988989, "0.988988988988989")]
)
def test_a_number_is_short_where_that_is_exact(value: float, text: str) -> None:
    """Its figure and table show the text, so it rounds no value."""
    assert _text(value) == text


@pytest.mark.parametrize("deck", ["coverage", "example"])
def test_the_files_read_are_the_deck_its_includes_and_the_library_files_it_used(
    deck: str, request: pytest.FixtureRequest
) -> None:
    inputs: Inputs = request.getfixturevalue(deck)
    folders = {path.parent.name for path in inputs.files}

    assert next(iter(inputs.files)) == inputs.deck
    assert "includes" in folders
    assert all(path.is_file() for path in inputs.files)

    if deck == "example":
        assert {"modules", "Vessel"} <= folders  # a module it loads, a default file of a Vessel it uses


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
        assert [len(row) for row in leaf["z"]] == [len(leaf["x"])] * len(leaf["y"])  # type: ignore[typeddict-item]
    assert timetable["dates"] == ["2025-01-01", "2030-01-01", "2035-01-01"]
    assert timetable["bounds"] == [0.0, None]
    assert (surface["interpolate"], timetable["interpolate"]) == ("LINEAR", "NEAREST")  # type: ignore[typeddict-item]


def test_a_number_is_drawn_from_its_value(coverage: Inputs) -> None:
    row = coverage.row("Vessel:vessel_oil/LeadTime")

    assert (row["kind"], row["preview"], row["plottable"]) == ("number", "2", True)
    assert coverage.leaf(row["id"]) == {"node_type": None, "shape": "value", "value": 2.0}


def test_a_variable_is_its_value_as_written_and_as_applied(example: Inputs) -> None:
    row_id = "Converter:propulsion_ice_oil_container_15000_teu/PowerCapacity"
    leaf = example.leaf(row_id)
    csv, _ = input_figures.table([(example.row(row_id), leaf)])

    assert (leaf["shape"], leaf["node_type"], leaf.get("written"), leaf["value"]) == ("value", "Variable", 72.6, 72.6)
    assert csv == "Value as written,Value applied\n72.6,72.6\n"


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
    "row_id",
    [
        "Vessel:nowhere",
        "Fleet:fleet_a/Nothing",
        "Fleet:fleet_a/Vessels/7",
        "Fleet:fleet_a/Vessels/x",
        # an item has one id: Python reads each of these as a number, and some as 0
        "Fleet:fleet_a/Vessels/00",
        "Fleet:fleet_a/Vessels/-0",
        "Fleet:fleet_a/Vessels/\N{SUPERSCRIPT TWO}",
        "Fleet:fleet_a/Vessels/\N{ARABIC-INDIC DIGIT ZERO}",
    ],
)
def test_an_id_not_in_the_deck_is_an_inputs_error(coverage: Inputs, row_id: str) -> None:
    with pytest.raises(InputsError, match=r"is not an input of attribute_coverage\.nav"):
        coverage.children(row_id)


def test_a_leaf_of_a_node_that_is_no_calculator_is_an_inputs_error(coverage: Inputs) -> None:
    with pytest.raises(InputsError, match="is neither a calculator, an expression nor a number"):
        coverage.leaf("Fleet:fleet_a")


def test_a_deck_navigate_cannot_read_is_an_inputs_error(tmp_path: Path) -> None:
    deck = tmp_path / "broken.nav"
    deck.write_text('DEFINE\n  Fleet "f" { Nonsense = 1 }\n')

    with pytest.raises(InputsError, match="Navigate cannot read the deck"):
        Inputs(deck)

    with pytest.raises(InputsError, match="Navigate cannot read the deck"):
        Inputs(tmp_path / "missing.nav")

    deck.write_bytes("DEFINE\n".encode("utf-16"))

    with pytest.raises(InputsError, match=r"Navigate cannot read the deck .*: UnicodeDecodeError"):
        Inputs(deck)


@pytest.fixture(scope="module")
def refused(tmp_path_factory: pytest.TempPathFactory) -> Inputs:
    """attribute_coverage, with values Navigate reads but refuses to evaluate: an infinite Variable, and expressions."""
    assert REPO is not None
    deck = _copy_coverage(tmp_path_factory.mktemp("refused"))
    folder = deck.parent
    calculators, policy = folder / "includes" / "nav_calculators.inc", folder / "includes" / "nav_policy.inc"
    calculators.write_text(
        calculators.read_text().replace('"var_remedial" {\n\tValue = 100', '"var_remedial" {\n\tValue = INF')
    )
    lines = policy.read_text().splitlines()
    regulations = [i for i, line in enumerate(lines) if line.startswith("\tRemedialCost = ") and "(" not in line]

    for i, expression in zip(regulations, ['Variable("var_shore_transfer") / 0', "10 ** 400", "(0 - 1) ** 0.5"], strict=True):
        lines[i] = f"\tRemedialCost = <{expression}>"

    policy.write_text("\n".join(lines))

    return Inputs(deck, REPO / "assumptions")


def test_a_variable_navigate_refuses_is_an_inputs_error(refused: Inputs) -> None:
    with pytest.raises(InputsError, match=r'Navigate refuses this input: Variable\("var_remedial"\): must be finite'):
        refused.leaf("Variable:var_remedial")


def test_an_expression_navigate_refuses_to_evaluate_is_its_text(refused: Inputs) -> None:
    """A division by zero, an overflow and a complex power: Navigate reads each, and refuses its value."""
    leaves = [
        refused.leaf(f"Regulation:{name}/RemedialCost")
        for name in ("reg_intensity_unregulated", "reg_transport", "reg_transport_actual")
    ]

    assert [(leaf["shape"], leaf.get("text")) for leaf in leaves] == [
        ("text", 'Variable("var_shore_transfer") / 0'),
        ("text", "10 ** 400"),
        ("text", "(0 - 1) ** 0.5"),
    ]


# --- search ---------------------------------------------------------------------------------------------------------------


def ids(found: Any) -> list[str]:
    return [hit["row"]["id"] for hit in found["hits"]]


def test_an_attribute_is_found_by_its_name_as_the_tree_shows_it(example: Inputs) -> None:
    found = example.search("capex", "Vessel")
    capex = next(row for row in example.children("Vessel:mainline_oil") if row["label"] == "Capex")

    assert ids(found) == [
        f"Vessel:{name}/Capex" for name in ("feeder_methanol", "feeder_oil", "mainline_methanol", "mainline_oil")
    ]
    assert found["hits"][3] == {"row": capex, "of": "Vessel mainline_oil"}
    assert found["count"] == 4


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("mainline capex", ["Vessel:mainline_methanol/Capex", "Vessel:mainline_oil/Capex"]),
        ("CAPEX vessel MAINLINE", ["Vessel:mainline_methanol/Capex", "Vessel:mainline_oil/Capex"]),
        ("container_15000_teu_capex", ["Forecast:container_15000_teu_capex"]),
    ],
)
def test_each_word_narrows_a_search(example: Inputs, text: str, found: list[str]) -> None:
    """A word is part of a node's type or name or of an attribute's name, in any case."""
    assert ids(example.search(text)) == found


def test_a_node_is_found_by_its_name_not_each_of_its_attributes(example: Inputs) -> None:
    found = example.search("mainline")

    assert ids(found) == [
        "Curve:age_dist_mainlines_methanol",
        "Curve:age_dist_mainlines_oil",
        "Fleet:mainlines",
        "Route:mainline_route",
        "Vessel:mainline_methanol",
        "Vessel:mainline_oil",
    ]
    assert [hit["of"] for hit in found["hits"]][-2:] == ["Vessel", "Vessel"]


def test_a_type_alone_finds_its_nodes(example: Inputs) -> None:
    found = example.search("", "Vessel")

    assert ids(found) == [f"Vessel:{name}" for name in ("feeder_methanol", "feeder_oil", "mainline_methanol", "mainline_oil")]
    assert all(hit["row"]["kind"] == "node" and hit["row"]["expandable"] for hit in found["hits"])


@pytest.mark.parametrize(
    ("text", "node_type"), [("", None), ("   ", None), ("nothing_is_called_this", None), ("capex", "Fleet")]
)
def test_a_search_can_find_nothing(example: Inputs, text: str, node_type: str | None) -> None:
    assert example.search(text, node_type) == {"hits": [], "count": 0}


def test_a_search_returns_its_first_hits_and_how_many_there_are(example: Inputs) -> None:
    found = example.search("e", limit=5)

    assert ids(found) == ids(example.search("e"))[:5]
    assert found["count"] == example.search("e")["count"] > 200 == len(example.search("e")["hits"])


@pytest.mark.parametrize("deck", ["coverage", "example"])
def test_every_node_and_attribute_is_found_by_its_names(deck: str, request: pytest.FixtureRequest) -> None:
    inputs: Inputs = request.getfixturevalue(deck)

    for node_id, node in inputs._nodes.items():
        assert node_id in ids(inputs.search(node.name, node.type.value)), node_id

        for row in inputs.children(node_id):  # a node's rows are the attributes and commands the deck sets on it
            assert row["id"] in ids(inputs.search(f"{node.name} {row['label']}", node.type.value)), row["id"]


def test_the_types_a_search_narrows_to_are_the_decks(coverage: Inputs) -> None:
    types = coverage.types()

    assert list(types) == sorted(types)
    assert (types["Fleet"], types["Vessel"], sum(types.values())) == (2, 4, len(coverage._nodes))


@pytest.fixture(scope="module")
def odd(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """attribute_coverage with fleet_b named as a deck may name a node: a slash, a colon, a space, letters beyond ASCII."""
    deck = _copy_coverage(tmp_path_factory.mktemp("odd"))

    for include in (deck.parent / "includes").glob("*.inc"):
        include.write_text(include.read_text().replace('"fleet_b"', '"fleet/b: ø 船"'))

    return deck


def test_a_node_named_with_any_character_a_deck_allows_unfolds_draws_and_downloads(
    odd: Path, single: Path, serve: Callable[[Session], str]
) -> None:
    """A slash parts an id's steps, so a name's is escaped; a header holds Latin-1 only, so a download's name is quoted."""
    assert REPO is not None
    base = serve(Session([single], odd, REPO / "assumptions")) + "/api/inputs"
    odd_id, trade_growth = "Fleet:fleet%2Fb: ø 船", f"id={quote('Fleet:fleet_a/TradeGrowth')}"

    def get(path: str) -> Any:
        return urllib.request.urlopen(base + path, timeout=60)

    fleets = json.loads(get("/children?run=attribute_coverage&id=Fleet").read())
    children = json.loads(get(f"/children?run=attribute_coverage&id={quote(odd_id)}").read())
    compared = f"run=attribute_coverage&{trade_growth}&id={quote(odd_id + '/TradeGrowth')}"
    figure = json.loads(get(f"/figure?{compared}").read())
    table = get(f"/table.csv?{compared}")
    found = json.loads(get(f"/search?run=attribute_coverage&q={quote('船')}").read())

    assert [row["id"] for row in fleets] == ["Fleet:fleet_a", odd_id]
    assert children[0]["id"] == f"{odd_id}/Vessels"
    assert figure["layout"]["meta"]["title"] == "TradeGrowth of Fleet fleet_a vs Fleet fleet/b: ø 船"
    assert table.headers["Content-Disposition"] == (
        'attachment; filename="TradeGrowth of Fleet fleet_a vs Fleet fleet b: _ _.csv"; '
        "filename*=UTF-8''TradeGrowth%20of%20Fleet%20fleet_a%20vs%20Fleet%20fleet%20b%3A%20%C3%B8%20%E8%88%B9.csv"
    )
    assert table.read().decode().startswith("Date,Fleet fleet_a,Fleet fleet/b: ø 船\n2025-01-01,0.03,0.03\n")
    assert [hit["row"]["id"] for hit in found["hits"]] == [odd_id]


def test_the_inputs_of_a_horizon_study_are_not_shown_yet(compiled: Path) -> None:
    assert REPO is not None
    session = Session([compiled], REPO / COVERAGE, REPO / "assumptions")

    assert session.inputs(session.runs[:1])["message"] == "The inputs of a Horizon study's runs are not shown yet"

    with pytest.raises(InputsError, match="Horizon"):
        session.input_search(session.runs[:1], "capex", None)


def test_the_output_side_never_imports_navigate() -> None:
    """Lantern without Navigate installed still shows results: only reading a deck imports it."""
    code = "import sys, lantern.__main__, lantern.inputs, lantern.server, lantern.session; print('navigate' in sys.modules)"
    imported = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()

    assert imported == "False"


# --- the session: the selected run's deck, as the page asks for it ------------------------------------------------------


@pytest.fixture(scope="module")
def session(single: Path) -> Session:
    """Open a session of the attribute_coverage run, given the deck it was made from."""
    assert REPO is not None
    return Session([single], REPO / COVERAGE, REPO / "assumptions")


def test_the_input_side_shows_the_tree_of_the_selected_run(session: Session) -> None:
    state = session.inputs(["attribute_coverage"])

    assert state["message"] is None
    assert [row["label"] for row in state["roots"]] == list(ROOT_TYPES)  # type: ignore[attr-defined]
    assert state["types"]["Fleet"] == 2  # type: ignore[index]
    assert "as it is on disk now; the run was made 2026-" in state["notes"][0]["text"]  # type: ignore[index]
    assert state["notes"][1] == {  # type: ignore[index]
        "text": "The inputs as the run starts, on 2024-01-01, the deck's Start events applied; its events at later "
        "dates, to 2034-01-01, are not applied here",
        "warning": False,
    }


@pytest.mark.parametrize(("runs", "message"), [([], "Select one run to see its inputs"), (["a", "b"], "Select one run")])
def test_the_input_side_needs_one_run(session: Session, runs: list[str], message: str) -> None:
    assert str(session.inputs(runs)["message"]).startswith(message)


def test_a_deck_of_another_name_than_the_runs_is_a_warning(single: Path) -> None:
    assert REPO is not None
    notes = Session([single], REPO / EXAMPLE, REPO / "assumptions").inputs(["attribute_coverage"])["notes"]

    assert {"text": "The run was made from a deck named attribute_coverage, not example_1.nav", "warning": True} in notes  # type: ignore[operator]


def test_files_written_after_the_run_are_a_warning(single: Path, tmp_path: Path) -> None:
    """The deck as it is on disk may not be the one the run read: a file written since says so, by name."""
    deck = _copy_coverage(tmp_path)
    made = _written_before(single, tmp_path)
    before = Session([single], deck).inputs(["attribute_coverage"])["notes"]
    os.utime(tmp_path / "includes" / "nav_fuel.inc", (made + 86400, made + 86400))
    after = Session([single], deck).inputs(["attribute_coverage"])["notes"]

    assert not any(note["warning"] for note in before)  # type: ignore[attr-defined]
    assert {
        "text": "1 of the 9 files the deck read were written after the run was made, the newest nav_fuel.inc on "
        f"{datetime.fromtimestamp(made + 86400, UTC).date()}: the run may have read other inputs than these",
        "warning": True,
    } in after  # type: ignore[operator]


def test_a_run_added_on_the_page_reads_the_deck_again(single: Path, tmp_path: Path) -> None:
    """It may be of a deck changed since the deck was read, as a refresh's may: a file written since then says so."""
    session = Session([single], _copy_coverage(tmp_path))
    made = _written_before(single, tmp_path)

    def warned() -> bool:
        return any(note["warning"] for note in session.inputs(["attribute_coverage"])["notes"])  # type: ignore[attr-defined]

    assert not warned()
    os.utime(tmp_path / "includes" / "nav_fuel.inc", (made + 86400, made + 86400))
    assert not warned()  # the deck as read
    session.add(single.read_bytes(), "attribute_coverage")
    assert warned()


def test_a_refresh_reads_the_deck_again_only_where_a_file_it_read_changed(single: Path, tmp_path: Path) -> None:
    """A big deck takes a second to read: one unchanged on disk is kept."""
    session = Session([single], _copy_coverage(tmp_path))
    made = _written_before(single, tmp_path)
    read = session._deck(["attribute_coverage"])

    session.refresh()
    assert session._deck(["attribute_coverage"]) is read
    os.utime(tmp_path / "includes" / "nav_fuel.inc", (made, made))
    session.refresh()
    assert session._deck(["attribute_coverage"]) is not read


def test_the_inputs_are_as_the_run_starts_its_start_events_applied(coverage: Inputs) -> None:
    """attribute_coverage's Start block takes vessel_ammonia from fleet_b, which the deck's Fleet block allowed."""
    rows = coverage.children("Fleet:fleet_b/set_allow_vessel")

    assert [(row["label"], row["preview"]) for row in rows] == [("vessel_methanol", "TRUE"), ("vessel_ammonia", "FALSE")]


def test_a_figure_and_a_table_of_an_input(session: Session) -> None:
    figure = json.loads(session.input_figure(["attribute_coverage"], ["Forecast:fc_trade_growth"], None))
    table = json.loads(session.input_figure(["attribute_coverage"], ["Forecast:fc_trade_growth"], "table"))
    csv, name = session.input_table(["attribute_coverage"], ["Vessel:vessel_oil/PropulsionLoad"])

    assert (figure["data"][0]["type"], figure["data"][0]["x"]) == ("scatter", ["2025-01-01", "2030-01-01", "2035-01-01"])
    assert table["data"][0]["type"] == "table"
    assert (csv, name) == ("Input,Value\nPropulsionLoad,10\n", "PropulsionLoad of Vessel vessel_oil.csv")


def test_inputs_of_the_run_compared(session: Session) -> None:
    """attribute_coverage's TradeGrowth is a Forecast on fleet_a and a number on fleet_b: a line at it over time."""
    ids = ["Fleet:fleet_a/TradeGrowth", "Fleet:fleet_b/TradeGrowth", "Fleet:fleet_a/TradeGrowth"]
    figure = json.loads(session.input_figure(["attribute_coverage"], ids, None))
    csv, name = session.input_table(["attribute_coverage"], ids)

    assert [(trace["name"], trace["mode"]) for trace in figure["data"]] == [
        ("Fleet fleet_a", "lines+markers"),
        ("Fleet fleet_b", "lines"),
    ]
    assert csv.splitlines()[:2] == ["Date,Fleet fleet_a,Fleet fleet_b", "2025-01-01,0.03,0.03"]
    assert name == "TradeGrowth of Fleet fleet_a vs Fleet fleet_b.csv"


def test_the_server_unfolds_and_draws_inputs(single: Path, serve: Callable[[Session], str]) -> None:
    """The page's three requests: the tree's top, a row's children, an input's figure."""
    assert REPO is not None
    base = serve(Session([single], REPO / COVERAGE, REPO / "assumptions")) + "/api/inputs"

    def get(path: str) -> Any:
        with urllib.request.urlopen(base + path, timeout=60) as answer:
            return json.loads(answer.read())

    roots = get("?run=attribute_coverage")["roots"]
    fleets = get("/children?run=attribute_coverage&id=Fleet")
    figure = get(f"/figure?run=attribute_coverage&id={quote('Vessel:vessel_oil/PropulsionLoad')}")
    trade_growth = f"id={quote('Fleet:fleet_a/TradeGrowth')}"
    compared = get(f"/figure?run=attribute_coverage&{trade_growth}&id={quote('Fleet:fleet_b/TradeGrowth')}")

    with pytest.raises(urllib.error.HTTPError) as refused:
        get(f"/figure?run=attribute_coverage&{trade_growth}&id={quote('Fleet:fleet_a/Memory')}")

    found = get("/search?run=attribute_coverage&q=LeadTime&type=Vessel")

    with pytest.raises(urllib.error.HTTPError) as no_run:
        get("/search?q=LeadTime")

    assert len(roots) == len(ROOT_TYPES)
    assert [row["id"] for row in fleets] == ["Fleet:fleet_a", "Fleet:fleet_b"]
    assert (found["count"], found["hits"][0]["of"]) == (4, "Vessel vessel_ammonia")
    assert (no_run.value.code, json.loads(no_run.value.read())["error"]) == (400, "Select one run to see its inputs")
    assert figure["data"][0]["type"] == "indicator"
    assert len(compared["data"]) == 2
    assert refused.value.code == 400
    assert json.loads(refused.value.read())["error"].startswith("Only one attribute of nodes of one type can be compared")
