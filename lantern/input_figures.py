"""
Draw inputs of a run's deck: one, or one attribute of several nodes of a type compared in one figure.

A Curve is y against x, a Forecast y against time, a Surface or a Timetable a surface in 3D to turn, each point of its
table marked and named with its exact value, a Variable or a number its value, an expression its value over the run's
time steps or its one value, and every input has a table view. A calculator is a bare table, so the axis of its values
is named after the attribute holding it. The figure shows the table as the deck writes it where Navigate keeps it
public, and says what Navigate applies on top: a Surface's or Timetable's values are read through the calculator, its
multiplier, addition and bounds applied.

Inputs compared are one attribute of nodes of one type, TradeGrowth of two Fleets, or items of one attribute or command,
set_fuel_price of two fuels: they mean one thing, in one unit. Inputs of one kind share a figure: values over time are
lines on one time axis, Curves lines against x, and single values bars, while inputs with no figure, such as choices,
share a table. A single value joins values over time or Curves as a line at its value, as Navigate reads a number in
place of a calculator. Two Surfaces, or two Timetables, share a box in 3D on one scale of colours, each paler and
see-through, the one showing through the other.
"""

from __future__ import annotations

import csv
import html
import io
from datetime import date
from typing import TYPE_CHECKING, Any

import plotly.graph_objects as go
from plotly.colors import find_intermediate_color, get_colorscale

from lantern.inputs import InputsError, split_id

if TYPE_CHECKING:
    from lantern.config import Style
    from lantern.inputs import GridLeaf, Leaf, Row, SeriesLeaf

VIEWS = {"figure": "Figure", "table": "Table"}
# how Plotly draws a line between points, by how Navigate reads between them
_LINE_SHAPES = {"LINEAR": "linear", "PREVIOUS": "hv", "NEXT": "vh", "NEAREST": "hvh", "NEAREST_UP": "hvh"}
_SCALE = "RdYlGn_r"  # a surface's colours, as a traditional surface's: green its lowest value, yellow, red its highest
# a surface compared: its colours halfway to white, and see-through
_PALE, _SEE_THROUGH = 0.5, 0.55
_POINTS = ("#414141", "#8c8c8c")  # the colour of the points of a surface, the first and the second compared
# what inputs of a kind are, as a message of a mix that cannot share a figure names them; single values join any kind,
# and grids are compared only with one another, before
_KINDS = {"none": "inputs with no figure", "time": "values over time", "x": "curves against x"}

# an input as the page names it: its row, and what its figure needs, if it has one
type Input = tuple[Row, Leaf | None]


def views(inputs: list[Input]) -> list[list[str]]:
    """
    List the views of inputs, [value, title]: a figure and a table if each has a value to draw, else a table.

    A calculator, a number and an expression Navigate evaluated have one.
    """
    drawn = all(leaf is not None and leaf["shape"] != "text" for _, leaf in inputs)

    return [[value, title] for value, title in VIEWS.items() if drawn or value == "table"]


def build(inputs: list[Input], style: Style, view: str | None = None) -> go.Figure:
    """Draw inputs that can share a figure in a view, their first by default; a leaf is None if it has no figure data."""
    kind = _compared(inputs)
    available = views(inputs)
    view = view if view in {value for value, _ in available} else available[0][0]
    # the colour of each input, in turns of the palette, as its line or bar has it
    colors = [style.palette[i % len(style.palette)] for i in range(len(inputs))]

    if view == "table":
        header, columns = _table(inputs, kind)
        figure = go.Figure(go.Table(header={"values": header, "align": "left"}, cells={"values": columns, "align": "left"}))

    else:
        drawn = [(row, leaf) for row, leaf in inputs if leaf is not None]  # each, in a figure view
        figure = _figure(drawn, kind, colors)

    # the page reads the views, the title and the note from meta, and the colour of each input compared, by id, to mark
    # the inputs in the tree with it
    compared = {row["id"]: color for (row, _), color in zip(inputs, colors, strict=True)} if len(inputs) > 1 else {}
    compared = {} if kind == "grid" else compared  # surfaces are named in the legend, in the colours of their values
    figure.update_layout(
        template="plotly_white",
        font=style.font,
        hovermode="closest",
        margin={"t": 30},
        meta={"views": available, "view": view, "title": title(inputs), "note": _note(inputs), "colors": compared},
    )

    return figure


def table(inputs: list[Input]) -> tuple[str, str]:
    """Return the table view of inputs as CSV, with a file name."""
    header, columns = _table(inputs, _compared(inputs))
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(zip(*columns, strict=True))
    name = title(inputs).replace(" · ", " ").replace("/", " ")

    return out.getvalue(), f"{name}.csv"


def title(inputs: list[Input]) -> str:
    """
    Name inputs: an input its attribute or item and the node holding it, and the calculator it references.

    Inputs compared are named one after another, an attribute they share once: TradeGrowth of Fleet a vs Fleet b.
    """
    if len(inputs) == 1:
        row, leaf = inputs[0]
        referenced = f"{leaf['node_type']} {leaf['name']}" if leaf is not None and "name" in leaf else None

        # a calculator's own row is named as the calculator
        return " · ".join(filter(None, (_name(row), referenced if _holder(row) else None)))

    rows = [row for row, _ in inputs]
    shared = _shared(rows)
    names = " vs ".join(_names(rows))

    return f"{shared} of {names}" if shared else names


def _compared(inputs: list[Input]) -> str:
    """
    Say how inputs share a figure, as the kind of each says: value, time, x, grid, or none for one with no figure.

    Only one attribute of nodes of one type, or items of it, are compared. Single values and inputs with no figure share a
    table, and single values alone a figure, of bars. A single value joins values over time or Curves as a line at its
    value. Two Surfaces, or two Timetables, share a figure in 3D. Any other mix is refused, saying why.
    """
    if not inputs:
        raise InputsError("Name an input to draw")

    kinds = list(dict.fromkeys(_kind(leaf) for _, leaf in inputs))

    if len(inputs) == 1:
        return kinds[0]

    attributes = list(dict.fromkeys(_compared_as(row) for row, _ in inputs))

    if len(attributes) > 1:
        raise InputsError(f"Only one attribute of nodes of one type can be compared: these are {_and(attributes)}")

    if "grid" in kinds:
        return _compared_grids(inputs, kinds)

    if set(kinds) <= {"none", "value"}:
        return "value"

    drawn = [kind for kind in kinds if kind != "value"]

    if len(drawn) > 1:
        raise InputsError(f"These inputs cannot share a figure: {_and([_KINDS[kind] for kind in drawn])}")

    return drawn[0]


def _compared_grids(inputs: list[Input], kinds: list[str]) -> str:
    """Say grids share a figure, two Surfaces or two Timetables; refuse any other mix, or a third, saying why."""
    if kinds != ["grid"]:
        raise InputsError("A Surface or a Timetable can be compared only with another Surface or Timetable")

    # two see-through surfaces show through one another; a third would hide both
    if len(inputs) > 2:
        raise InputsError("Two Surfaces or Timetables can be compared at a time")

    if len({"dates" in leaf for _, leaf in inputs if leaf is not None}) > 1:
        raise InputsError("A Surface and a Timetable cannot share a figure: one is against x, the other against dates")

    return "grid"


def _compared_as(row: Row) -> str:
    """Name the attribute an input is, by the type of node holding it, Fleet TradeGrowth; a node's row by its own name."""
    node_type, _, steps = split_id(row["id"])

    return f"{node_type} {steps[0]}" if steps else _name(row)


def _kind(leaf: Leaf | None) -> str:
    """Say what an input is to compare: a single value, values over time, a curve against x, a grid or none."""
    if leaf is None or leaf["shape"] == "text":
        return "none"

    if leaf["shape"] == "series":
        return "time" if "dates" in leaf else "x"

    return str(leaf["shape"])


# --- the figure ----------------------------------------------------------------------------------------------------------


def _figure(drawn: list[tuple[Row, Leaf]], kind: str, colors: list[str]) -> go.Figure:
    """Draw inputs that each have a value to draw, each in its colour: one in its own figure, several in one."""
    rows = [row for row, _ in drawn]
    names = _names(rows)
    attributes = {_attribute(row) for row in rows}
    # the values are named after the attribute holding them, where the inputs share one
    label = next(iter(attributes)) if len(attributes) == 1 else None

    if kind == "value" and len(drawn) > 1:
        values = [leaf["value"] if leaf["shape"] == "value" else None for _, leaf in drawn]
        # each bar says its value, so a value of 0, which draws no bar, still shows
        figure = go.Figure(go.Bar(x=names, y=values, marker_color=colors, texttemplate="%{y}", textposition="outside"))
        figure.update_yaxes(title_text=label)

        return figure

    grids = [leaf for _, leaf in drawn if leaf["shape"] == "grid"]

    if grids:  # all of them
        return _surfaces(grids, names if len(grids) > 1 else None, label)

    span = _span([leaf for _, leaf in drawn])
    traces = [_trace(leaf, name, color, span) for (_, leaf), name, color in zip(drawn, names, colors, strict=True)]
    figure = go.Figure(traces)

    if kind != "value":
        figure.update_xaxes(title_text=None if any("dates" in leaf for _, leaf in drawn) else "x")
        figure.update_yaxes(title_text=label)

    return figure


def _trace(leaf: Leaf, name: str, color: str, span: tuple[Any, Any] | None) -> Any:
    """Draw one input; a single value among values over time or against x is a line at it across their span."""
    if leaf["shape"] == "series":
        line = {"color": color, "shape": _LINE_SHAPES.get(leaf["interpolate"], "linear")}
        return go.Scatter(x=_x(leaf), y=leaf["y"], mode="lines+markers", name=name, line=line)

    value = leaf["value"] if leaf["shape"] == "value" else None

    if span is not None:
        return go.Scatter(x=list(span), y=[value, value], mode="lines", name=name, line={"color": color})

    return go.Indicator(mode="number", value=value)


def _surfaces(leaves: list[GridLeaf], names: list[str] | None, label: str | None) -> go.Figure:
    """
    Draw Surfaces' or Timetables' tables as surfaces in 3D to turn, each point marked and named with its exact value.

    A point under the pointer names itself, as does a surface, by the point nearest. Two compared, each named, share one
    scale of colours, a colour one value on either, each paler and see-through.
    """
    axes = ("Date" if "dates" in leaves[0] else "x", "y", label or "z")
    values = [value for leaf in leaves for line in leaf["z"] for value in line if value is not None]
    scale = {"cmin": min(values), "cmax": max(values)} if values else {}
    figure = go.Figure(
        [trace for i, leaf in enumerate(leaves) for trace in _surface(leaf, names[i] if names else None, axes, i)]
    )
    # the layout's, not a surface's: a surface hidden in the legend takes its own colour bar with it
    figure.update_layout(
        coloraxis={"colorscale": _pale(_SCALE) if names else _SCALE, "colorbar": {"title": {"text": axes[2]}}, **scale}
    )
    # the camera a step further back than Plotly's, the box whole in the figure
    figure.update_scenes(
        xaxis_title_text=axes[0],
        yaxis_title_text=axes[1],
        zaxis_title_text=axes[2],
        camera_eye={"x": 1.6, "y": 1.6, "z": 1.1},
    )
    figure.update_layout(margin={"l": 0, "r": 0, "b": 0}, showlegend=bool(names), legend={"orientation": "h", "y": 1})

    return figure


def _surface(leaf: GridLeaf, name: str | None, axes: tuple[str, str, str], i: int) -> list[Any]:
    """
    Draw one table as a surface and its points: one alone in its colours, one compared, named, paler and see-through.

    Navigate reads between points linearly, or takes the nearest point's value: then the surface is steps, each point's
    value holding halfway to the next. A surface compared, named, shows in the legend with its points, a click there
    hiding both.
    """
    import numpy as np  # with Navigate

    x, y, z = _x(leaf), leaf["y"], leaf["z"]
    text = [
        [_named(name, axes, (at_x, at_y, value)) for at_x, value in zip(x, line, strict=True)]
        for at_y, line in zip(y, z, strict=True)
    ]

    if leaf["interpolate"] == "NEAREST":
        (xs, of_x), (ys, of_y) = _steps(x), _steps(y)
    else:
        (xs, of_x), (ys, of_y) = (x, list(range(len(x)))), (y, list(range(len(y))))
    points = [(at_x, at_y, z[i][j], text[i][j]) for i, at_y in enumerate(y) for j, at_x in enumerate(x) if z[i][j] is not None]
    compared = name is not None
    group = {"name": name, "legendgroup": name}

    return [
        go.Surface(
            x=xs,
            y=ys,
            z=[[z[i][j] for j in of_x] for i in of_y],
            # Plotly keeps a grid of text as an array only
            text=np.array([[text[i][j] for j in of_x] for i in of_y], dtype=object),
            hoverinfo="text",
            coloraxis="coloraxis",  # one scale of colours for both
            opacity=_SEE_THROUGH if compared else None,
            showlegend=compared,
            **group,
        ),
        go.Scatter3d(
            x=[point[0] for point in points],
            y=[point[1] for point in points],
            z=[point[2] for point in points],
            text=[point[3] for point in points],
            hoverinfo="text",
            mode="markers",
            marker={"size": 3, "color": _POINTS[i]},
            showlegend=False,
            **group,
        ),
    ]


def _pale(scale: str) -> list[list[Any]]:
    """Return a named scale of colours, each colour halfway to white."""
    white = "rgb(255, 255, 255)"

    return [[at, find_intermediate_color(color, white, _PALE, colortype="rgb")] for at, color in get_colorscale(scale)]


def _steps(values: list[Any]) -> tuple[list[Any], list[int]]:
    """
    Return a table's x or y with each midpoint between points twice, a step there, and the point each stands for.

    x [0, 2, 6] is [0, 1, 1, 2, 4, 4, 6], of points [0, 0, 1, 1, 1, 2, 2]. Dates step at the day halfway between.
    """
    if None in values:  # an infinite x or y has no midpoint
        return values, list(range(len(values)))

    steps, of = values[:1], [0]

    for i in range(1, len(values)):
        low, high = values[i - 1], values[i]

        if isinstance(low, str):
            day = date.fromordinal((date.fromisoformat(low).toordinal() + date.fromisoformat(high).toordinal()) // 2)
            middle: Any = day.isoformat()
        else:
            middle = (low + high) / 2

        steps += [middle, middle, high]
        of += [i - 1, i, i]

    return steps, of


def _named(name: str | None, axes: tuple[str, str, str], values: tuple[Any, Any, Any]) -> str:
    """Name a point of a table by its x, y and value, each in full, for its hover text; first the input's name, if any."""
    lines = [f"{html.escape(axis)}: {_exact(value)}" for axis, value in zip(axes, values, strict=True)]

    return "<br>".join([html.escape(name), *lines] if name else lines)


def _exact(value: object) -> str:
    """Spell a value in full, a number as the table view does: 2.0 as 2, 0.30000000000000004 as it is; None as none."""
    if isinstance(value, float):
        return repr(value).removesuffix(".0")

    return "none" if value is None else str(value)


def _span(leaves: list[Leaf]) -> tuple[Any, Any] | None:
    """Return the first and last x, or date, of the series among leaves; None if there is none."""
    keys = [key for leaf in leaves for key in _points(leaf) if key is not None]

    return (min(keys), max(keys)) if keys else None


# --- the table -----------------------------------------------------------------------------------------------------------


def _table(inputs: list[Input], kind: str) -> tuple[list[str], list[list[object]]]:
    """
    Return a table's header and columns.

    One input's are its calculator's points or its value. Several values over time or against x share a column of
    dates or x, with a column each, blank where one has no point and a single value at every one; Surfaces or
    Timetables columns of x, or dates, and y. Several of any other kind are a row each.
    """
    if len(inputs) == 1:
        return _table_of(*inputs[0])

    names = _names([row for row, _ in inputs])

    if kind == "value":
        return ["Input", "Value"], [list(names), [_value(row, leaf) for row, leaf in inputs]]

    if kind == "grid":
        grids = [_grid(leaf) for _, leaf in inputs if leaf is not None and leaf["shape"] == "grid"]
        points = sorted({point for grid in grids for point in grid})
        by_point: list[list[object]] = [[at_x for at_x, _ in points], [at_y for _, at_y in points]]
        by_point += [[grid.get(point) for point in points] for grid in grids]

        return ["Date" if any("dates" in leaf for _, leaf in inputs if leaf) else "x", "y", *names], by_point

    points = [_points(leaf) for _, leaf in inputs]
    keys = sorted({key for series in points for key in series if key is not None})
    columns: list[list[object]] = [list(keys)]

    for (_, leaf), series in zip(inputs, points, strict=True):
        if leaf is not None and leaf["shape"] == "value":
            columns.append([leaf["value"] for _ in keys])
        else:
            columns.append([series.get(key) for key in keys])

    return ["Date" if kind == "time" else "x", *names], columns


def _table_of(row: Row, leaf: Leaf | None) -> tuple[list[str], list[list[object]]]:
    """Return one input's table: its calculator's points, or the input and its value, a node by type and name."""
    if leaf is None or leaf["node_type"] is None:
        return ["Input", "Value"], [[row["label"]], [_value(row, leaf)]]

    if leaf["shape"] == "value":
        if "written" in leaf:
            return ["Value as written", "Value applied"], [[leaf["written"]], [leaf["value"]]]

        return ["Expression", "Value"], [[leaf.get("text", "")], [leaf["value"]]]

    if leaf["shape"] == "text":
        return ["Expression", "Value"], [[leaf["text"]], [""]]

    x: list[object] = list(_x(leaf))

    if leaf["shape"] == "series":
        return ["Date" if "dates" in leaf else "x", row["label"]], [x, list(leaf["y"])]

    z = leaf["z"]

    columns: list[list[object]] = [list(leaf["y"])]
    columns += [[line[i] for line in z] for i in range(len(x))]

    return ["y \\ x", *map(str, x)], columns


def _value(row: Row, leaf: Leaf | None) -> object:
    """Return an input's one value as its table shows it: a number as its row spells it, an expression's as its text."""
    if leaf is None or leaf["node_type"] is None:
        value = row["preview"] or ""
        return f"{row['node_type']} {value or row['label']}" if row["kind"] == "reference" else value

    if leaf["shape"] == "value":
        return leaf["value"]

    return f"<{leaf['text']}>" if leaf["shape"] == "text" else ""


def _points(leaf: Leaf | None) -> dict[Any, float | None]:
    """Map a series' x, or its dates over time, to its values."""
    if leaf is None or leaf["shape"] != "series":
        return {}

    return dict(zip(_x(leaf), leaf["y"], strict=True))


def _grid(leaf: GridLeaf) -> dict[tuple[Any, Any], float | None]:
    """Map a table's points, x or its dates over time, and y, to its values."""
    return {
        (at_x, at_y): value
        for at_y, line in zip(leaf["y"], leaf["z"], strict=True)
        for at_x, value in zip(_x(leaf), line, strict=True)
        if at_x is not None and at_y is not None
    }


def _x(leaf: SeriesLeaf | GridLeaf) -> list[Any]:
    """Return a table's x as its figure and table show it: the dates it stands for over time, else x."""
    return leaf.get("dates") or leaf["x"]


# --- names and notes -----------------------------------------------------------------------------------------------------


def _note(inputs: list[Input]) -> str | None:
    """
    Say what Navigate applies on top of the tables shown and an expression's text.

    Of inputs compared, each note names the inputs it is of, and inputs that reference one calculator are named first:
    their lines lie on one another.
    """
    if len(inputs) == 1:
        return _note_of(inputs[0][1])

    names = _names([row for row, _ in inputs])
    by_calculator: dict[str, list[str]] = {}
    by_note: dict[str, list[str]] = {}

    for name, (_, leaf) in zip(names, inputs, strict=True):
        if leaf is not None and "name" in leaf:
            by_calculator.setdefault(f"{leaf['node_type']} {leaf['name']}", []).append(name)

        if note := _note_of(leaf):
            by_note.setdefault(note, []).append(name)

    notes = [f"{_and(of)} reference the same {calculator}" for calculator, of in by_calculator.items() if len(of) > 1]
    notes += [f"{_and(of)}: {note}" for note, of in by_note.items()]

    return "; ".join(notes) or None


def _note_of(leaf: Leaf | None) -> str | None:
    """Say what Navigate applies on top of an input's table, where it is not plain, and an expression's text."""
    if leaf is None or leaf["node_type"] is None:
        return None

    if "text" in leaf:
        text = f"<{leaf['text']}>"

        if leaf["shape"] == "series":
            return f"{text}, at each time step of the run"

        return text if leaf["shape"] == "value" else f"{text}, not evaluated here"

    if leaf["shape"] == "grid":
        note = "Values read through the calculator: its multiplier, addition and bounds applied"
        return f"{note}; between points, the nearest point's value" if leaf["interpolate"] == "NEAREST" else note

    # in the order Navigate applies them: multiplier * (value + addition), then the bounds
    parts = []

    if leaf.get("addition", 0.0) != 0.0:
        parts.append(f"addition {leaf.get('addition')}")

    if leaf.get("multiplier", 1.0) != 1.0:
        parts.append(f"multiplier {leaf.get('multiplier')}")

    low, high = leaf.get("bounds", [None, None])

    if low is not None or high is not None:
        parts.append(f"bounds {'-∞' if low is None else low} to {'∞' if high is None else high}")

    return "Navigate applies " + ", then ".join(parts) if parts else None


def _and(names: list[str]) -> str:
    """Join names as a sentence does: a, b and c."""
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def _holder(row: Row) -> str | None:
    """Name the node holding an attribute or item, Vessel feeder_oil; None for a row of a node itself."""
    node_type, name, steps = split_id(row["id"])

    return f"{node_type} {name}" if steps else None


def _attribute(row: Row) -> str:
    """Name the attribute or command holding an input, set_fuel_price for one of its items; a node's row by its label."""
    steps = split_id(row["id"])[2]

    return steps[0] if steps else row["label"]


def _what(row: Row) -> str:
    """Say what an input is of the node holding it: its attribute, or its attribute and item, set_fuel_price lng."""
    item = len(split_id(row["id"])[2]) > 1

    return f"{_attribute(row)} {row['label']}" if item else row["label"]


def _name(row: Row) -> str:
    """Name an input by its row: PropulsionLoad of Vessel feeder_oil, set_fuel_price lng of Port port_a, or a node."""
    holder = _holder(row)

    if holder:
        return f"{_what(row)} of {holder}"

    return f"{row['node_type']} {row['label']}" if row["node_type"] else row["label"]


def _shared(rows: list[Row]) -> str | None:
    """Say what inputs compared are where they are one attribute or item of different nodes, TradeGrowth; else None."""
    holders = [_holder(row) for row in rows]
    whats = {_what(row) for row in rows}

    return whats.pop() if len(whats) == 1 and all(holders) and len(set(holders)) == len(holders) else None


def _names(rows: list[Row]) -> list[str]:
    """
    Name inputs compared, each its own: by the node holding each where they are one attribute or item, else in full.

    Inputs their full names do not tell apart, such as two items of one list that reference one node, are named by id.
    """
    if _shared(rows):
        return [str(_holder(row)) for row in rows]

    names = [_name(row) for row in rows]

    return [row["id"] if names.count(name) > 1 else name for row, name in zip(rows, names, strict=True)]
