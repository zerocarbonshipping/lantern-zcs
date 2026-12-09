"""
Draw an input of a run's deck: a calculator's table as a figure or a table, any other input's value.

A Curve is y against x, a Forecast y against time, a Surface or a Timetable a heatmap, a Variable or a number its value,
and every input has a table view. A calculator is a bare table, so the axis of its values is named after the attribute
holding it. The figure shows the table as the deck writes it where Navigate keeps it public, and says what Navigate
applies on top: a Surface's or Timetable's values are read through the calculator, its multiplier, addition and bounds
applied.
"""

from __future__ import annotations

import csv
import io
from typing import TYPE_CHECKING

import plotly.graph_objects as go

if TYPE_CHECKING:
    from lantern.config import Style
    from lantern.inputs import Row

VIEWS = {"figure": "Figure", "table": "Table"}
# how Plotly draws a line between points, by how Navigate reads between them
_LINE_SHAPES = {"LINEAR": "linear", "PREVIOUS": "hv", "NEXT": "vh", "NEAREST": "hvh", "NEAREST_UP": "hvh"}
_LOW = "#f2f2f2"  # the low end of a heatmap's scale, the theme's colour its high end

type Leaf = dict[str, object]


def views(row: Row) -> list[list[str]]:
    """List the views of an input, [value, title]: a figure and a table of a calculator or a number, else a table."""
    drawn = row["plottable"] or row["kind"] == "number"

    return [[value, title] for value, title in VIEWS.items() if drawn or value == "table"]


def build(row: Row, leaf: Leaf | None, style: Style, view: str | None = None) -> go.Figure:
    """Draw an input in a view, its first by default; leaf is a calculator's data, None for any other input."""
    available = views(row)
    view = view if view in {value for value, _ in available} else available[0][0]
    color = style.palette[0] if style.palette else "#1f5c7a"

    if view == "table":
        header, columns = _table(row, leaf)
        figure = go.Figure(go.Table(header={"values": header, "align": "left"}, cells={"values": columns, "align": "left"}))

    elif leaf is None:
        figure = go.Figure(go.Indicator(mode="number", value=_float(row["preview"])))

    else:
        figure = _calculator(leaf, row["label"], color)

    # the page reads the views, the title and the note from meta
    figure.update_layout(
        template="plotly_white",
        font=style.font,
        hovermode="closest",
        margin={"t": 30},
        meta={"views": available, "view": view, "title": title(row, leaf), "note": _note(leaf)},
    )

    return figure


def table(row: Row, leaf: Leaf | None) -> tuple[str, str]:
    """Return an input's table view as CSV, with a file name."""
    header, columns = _table(row, leaf)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(zip(*columns, strict=True))
    name = title(row, leaf).replace(" · ", " ").replace("/", " ")

    return out.getvalue(), f"{name}.csv"


def title(row: Row, leaf: Leaf | None) -> str:
    """Name an input: its attribute or item and the node holding it, and the calculator it references."""
    holder = row["id"].split("/", 1)[0].replace(":", " ") if "/" in row["id"] else None
    referenced = f"{leaf['node_type']} {leaf['name']}" if leaf is not None else None

    if "/" not in row["id"]:
        return referenced or (f"{row['node_type']} {row['label']}" if row["node_type"] else row["label"])

    return " · ".join(filter(None, (f"{row['label']} of {holder}", referenced)))


def _calculator(leaf: Leaf, label: str, color: str) -> go.Figure:
    kind = leaf["node_type"]

    if kind == "Variable":
        return go.Figure(go.Indicator(mode="number", value=leaf["applied"]))

    if kind in {"Curve", "Forecast"}:
        shape = _LINE_SHAPES.get(str(leaf.get("interpolate")), "linear")
        x = leaf["dates"] if kind == "Forecast" else leaf["x"]
        figure = go.Figure(go.Scatter(x=x, y=leaf["y"], mode="lines+markers", name=str(leaf["name"]), line_color=color))
        figure.update_traces(line_shape=shape)
        figure.update_xaxes(title_text=None if kind == "Forecast" else "x")
        figure.update_yaxes(title_text=label)

        return figure

    # a Surface or a Timetable: a Timetable's x is time
    x = leaf["dates"] if kind == "Timetable" else leaf["x"]
    heatmap = go.Heatmap(x=x, y=leaf["y"], z=leaf["z_applied"], colorscale=[[0, _LOW], [1, color]], colorbar_title_text=label)
    figure = go.Figure(heatmap)
    figure.update_xaxes(title_text=None if kind == "Timetable" else "x")
    figure.update_yaxes(title_text="y")

    return figure


def _table(row: Row, leaf: Leaf | None) -> tuple[list[str], list[list[object]]]:
    """Return a table's header and columns: the calculator's points, or the input and its value, a node by type and name."""
    if leaf is None:
        value = row["preview"] or ""

        if row["kind"] == "reference":
            value = f"{row['node_type']} {value or row['label']}"

        return ["Input", "Value"], [[row["label"]], [value]]

    kind = leaf["node_type"]

    if kind == "Variable":
        return ["Value as written", "Value applied"], [[leaf["value"]], [leaf["applied"]]]

    if kind in {"Curve", "Forecast"}:
        x = leaf["dates"] if kind == "Forecast" else leaf["x"]
        return ["Date" if kind == "Forecast" else "x", row["label"]], [_list(x), _list(leaf["y"])]

    x = _list(leaf["dates"] if kind == "Timetable" else leaf["x"])
    z = [_list(line) for line in _list(leaf["z_applied"])]

    return ["y \\ x", *map(str, x)], [_list(leaf["y"]), *([line[i] for line in z] for i in range(len(x)))]


def _note(leaf: Leaf | None) -> str | None:
    """Say what Navigate applies on top of the table shown, where it is not plain."""
    if leaf is None:
        return None

    if "z_applied" in leaf:
        return "Values read through the calculator: its multiplier, addition and bounds applied"

    parts = []

    if leaf["multiplier"] != 1.0:
        parts.append(f"multiplier {leaf['multiplier']}")

    if leaf["addition"] != 0.0:
        parts.append(f"addition {leaf['addition']}")

    low, high = _list(leaf["bounds"])

    if low is not None or high is not None:
        parts.append(f"bounds {'-∞' if low is None else low} to {'∞' if high is None else high}")

    return "Navigate applies " + ", ".join(parts) if parts else None


def _list(value: object) -> list[object]:
    return list(value) if isinstance(value, list | tuple) else [value]


def _float(text: str | None) -> float | None:
    try:
        return float(text) if text is not None else None
    except ValueError:
        return None
