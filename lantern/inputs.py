"""
Read a run's deck with Navigate's parser, as a tree the page unfolds one row at a time.

The tree starts at the node types nothing references, Navigate's root types. A node unfolds into a row per attribute
with a value, its deck's or Navigate's default, and a row per command it uses. A row unfolds into what its value
holds: the attributes of the node it references, the items of a list, the calculators of an expression or the entries
of a command. A calculator is a leaf: the page plots it.

Nodes are shared across a deck, so an id names what a row shows, not where it sits in the tree: a node is its type and
name, `Vessel:feeder_oil`, an attribute that and its deck name, `Vessel:feeder_oil/PropulsionLoad`, and an item the
attribute's id and its position, `Fleet:feeders/Vessels/0`. A deck may name a node with any character but a quote: a
slash in a name, which parts an id, is escaped as %2F, and a % as %25.

Navigate is imported on the first deck read, never before, so the output side works without it installed; so is numpy,
which comes with Navigate and is no dependency of Lantern's. The deck is read as it is on disk now, which the run may
predate, and its inputs are those a run starts with: its Start events apply, its events at later dates do not.
"""

from __future__ import annotations

import logging
import math
import numbers
from contextlib import contextmanager
from enum import Enum
from functools import cache, cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, NotRequired, TypedDict
from urllib.parse import unquote

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    import numpy as np

# the node types nothing references, as Navigate's parser prunes from them (navigate.parser._prune.ROOT_TYPES)
ROOT_TYPES = ("Emission", "Fleet", "Fuel", "Levy", "Producer", "Regulation")
CALCULATORS = frozenset({"Curve", "Forecast", "Surface", "Timetable", "Variable"})
_PREVIEW = 80  # characters of a value its row shows
SEARCH_LIMIT = 200  # rows a search returns at most; the page says how many more there are
# the logger Navigate's parser names each file it reads to, at debug level, and its lines: an Include, a Load and a node
# pulled from the library's defaults/<NodeType>/<name>.inc
_READ_LOG = "navigate.parser._collect"
_INCLUDE = "[%s] Include %s"
_LOAD = "[%s] Load %s from %s"
_DEFAULT = '%s("%s") was retrieved from the defaults.'

# Navigate ships no type information: its nodes and values are Any here
type _Node = Any


class InputsError(Exception):
    """A deck that cannot be shown: Navigate missing, the deck unreadable, or an id not in it."""


class Row(TypedDict):
    """
    A row of the input tree, as the page gets it.

    The page asks children() and leaf() of its id. kind is type, node, reference, calculator, list, expression,
    command, number, flag, choice or text; node_type is the type of the node a row shows or references.
    """

    id: str
    label: str
    kind: str
    node_type: str | None
    preview: str | None
    expandable: bool
    plottable: bool


class _Entry(NamedTuple):
    """
    A node, or an attribute or command it has, as a search reads it.

    names are its node's type and name and its own, lower case, each on a line: a word, which holds no line break, is
    part of one of them where it is part of names. own is the attribute's alone.
    """

    node: _Node
    type: str
    names: str
    attribute: str | None = None
    value: object = None
    own: str = ""


class Hit(TypedDict):
    """A row a search found, and what the page shows beside it: the node an attribute is of, or a node's type."""

    row: Row
    of: str


class Found(TypedDict):
    """The rows a search found, the first SEARCH_LIMIT of them, and how many there are."""

    hits: list[Hit]
    count: int


type _Number = float | str | None  # a finite float, None for none or an infinite one, an expression's text


class _Leaf(TypedDict):
    """
    What a figure of an input needs, as leaf() gives it.

    node_type is the calculator's type, Expression, or None for a number. A calculator comes with its name and what
    Navigate applies to its table, an expression with its text.
    """

    node_type: str | None
    name: NotRequired[str]
    multiplier: NotRequired[_Number]
    addition: NotRequired[_Number]
    bounds: NotRequired[list[_Number]]
    text: NotRequired[str]


class ValueLeaf(_Leaf):
    """One value: a number, a Variable as Navigate applies it, written as the deck writes it, or an expression's."""

    shape: Literal["value"]
    value: _Number
    written: NotRequired[_Number]


class SeriesLeaf(_Leaf):
    """
    A value per x: a Curve's table, a Forecast's, or an expression's over the run's time steps.

    x over time counts years from the deck's start date, and dates are the dates it stands for. interpolate is how
    Navigate reads between points: LINEAR, PREVIOUS, NEXT, NEAREST or NEAREST_UP.
    """

    shape: Literal["series"]
    x: list[float | None]
    y: list[float | None]
    interpolate: str
    dates: NotRequired[list[str]]


class GridLeaf(_Leaf):
    """
    A value per x and y, z by y then x, as Navigate applies them: a Surface's table, or a Timetable's, x over time.

    interpolate is how Navigate reads between points: LINEAR or NEAREST.
    """

    shape: Literal["grid"]
    x: list[float | None]
    y: list[float | None]
    z: list[list[float | None]]
    interpolate: str
    dates: NotRequired[list[str]]


class TextLeaf(_Leaf):
    """An expression Lantern does not evaluate: only its text."""

    shape: Literal["text"]


type Leaf = ValueLeaf | SeriesLeaf | GridLeaf | TextLeaf


class _Navigate(NamedTuple):
    """The parts of Navigate this module uses, imported once."""

    parser: Any
    node: Any
    scalar: Any
    expression: Any
    error: Any
    dates_to_years: Any
    instance_name: Any


@cache
def _navigate() -> _Navigate:
    """Import Navigate; the error says what is missing."""
    try:
        from navigate.core.expression import Expression
        from navigate.core.node import Node
        from navigate.core.scalar import Scalar
        from navigate.exceptions import NavigateError
        from navigate.parser.parser import Parser
        from navigate.util.dates import dates_to_years
        from navigate.util.naming import attribute_to_instance_name
    except ImportError as e:
        raise InputsError(f"Showing inputs needs Navigate, which this Python cannot import: {e}") from e

    # where a node keeps a deck attribute, PropulsionLoad in propulsion_load, asked of each attribute of each node
    instance_name = cache(attribute_to_instance_name)

    return _Navigate(Parser, Node, Scalar, Expression, NavigateError, dates_to_years, instance_name)


class Inputs:
    """
    A deck read once by Navigate's parser, unfolded on demand.

    The nodes are those a run of the deck builds, as its first step reads them: the parser drops every declaration no
    root type reaches, and the deck's Start events apply. Its events at later dates do not: dates are the dates a run
    steps through, the deck's start date first. files are the files the parser read, the deck first, each with the time it was
    last written, as POSIX seconds.
    """

    def __init__(self, deck: Path, assumptions: Path | None = None, params: Mapping[str, str] | None = None) -> None:
        """Read the deck, its library files from the assumptions folder, its %NAME% placeholders filled with params."""
        navigate = _navigate()
        import numpy as np  # here, with Navigate: Lantern does not depend on it

        parser = navigate.parser()
        read = _FilesRead(assumptions)

        try:
            with read.listening():
                parser.read_deck(deck, data_dir=assumptions, params=params)
            # the deck's Start events, and those of its start date, apply before a run's first step, as a run applies them
            parser.read_events(parser.dates[0])
        except Exception as e:  # a deck can trip the parser up as well as be refused by it, which says why
            why = e if isinstance(e, OSError | navigate.error) else f"{type(e).__name__}: {e}"
            raise InputsError(f"Navigate cannot read the deck '{deck}': {why}") from e

        self.deck = deck
        self.files = {path: path.stat().st_mtime for path in dict.fromkeys([deck, *read.files]) if path.is_file()}
        # the dates a run of the deck steps through, at which an expression over time is evaluated
        self.dates: np.ndarray = np.asarray(parser.dates, dtype="datetime64[D]")
        self._nodes: dict[str, _Node] = {}
        self._by_type: dict[str, list[_Node]] = {}

        for node in parser.nodes.all_nodes():
            self._nodes[_node_id(node)] = node
            self._by_type.setdefault(node.type.value, []).append(node)

    def changed(self) -> bool:
        """
        Say whether a file the deck read was written since, or is gone: whether the deck on disk is another now.

        A file added since, which the deck would read now and did not, is not seen.
        """
        try:
            return any(path.stat().st_mtime != written for path, written in self.files.items())
        except OSError:
            return True

    def roots(self) -> list[Row]:
        """Return the top of the tree: a row per root type, unfolding into its nodes."""
        rows = []

        for name in ROOT_TYPES:
            count = len(self._by_type.get(name, []))
            preview = f"{count} node" + ("" if count == 1 else "s")
            rows.append(_row(name, name, "type", preview=preview, expandable=count > 0))

        return rows

    def types(self) -> dict[str, int]:
        """Count the deck's nodes by type, the types by name: what a search can be narrowed to."""
        return {name: len(self._by_type[name]) for name in sorted(self._by_type)}

    def search(self, text: str, node_type: str | None = None, limit: int = SEARCH_LIMIT) -> Found:
        """
        Find nodes, and the attributes and commands the tree shows of them, by the words of text, in any case.

        A node is found where each word is part of its type or its name; an attribute where each is part of its node's
        type, its node's name or its own name, one at least of its own, so that a node's name alone finds the node, not
        each of its attributes. node_type keeps a type's nodes and their attributes, and alone finds each of its nodes.
        Nodes come first, then attributes, each by type and name of their node.
        """
        words = text.lower().split()

        if not words and not node_type:
            return Found(hits=[], count=0)

        found = [
            e
            for e in self._index
            if node_type in {None, e.type}
            and all(w in e.names for w in words)
            and (e.attribute is None or any(w in e.own for w in words))
        ]
        hits = [_hit(e) for e in found[:limit]]

        return Found(hits=hits, count=len(found))

    @cached_property
    def _index(self) -> list[_Entry]:
        """List what a search reads, once: the nodes, then the attributes and commands the tree shows of them, by node."""
        nodes = sorted(self._nodes.values(), key=_node_id)
        entries = [_Entry(node, node.type.value, f"{node.type.value}\n{node.name}".lower()) for node in nodes]
        entries += [
            _Entry(node, node.type.value, f"{node.type.value}\n{node.name}\n{name}".lower(), name, value, name.lower())
            for node in nodes
            for name, value in _set(node)
        ]

        return entries

    def children(self, row_id: str) -> list[Row]:
        """Return the rows a row unfolds into; a leaf has none."""
        if row_id in ROOT_TYPES:
            return [_node_row(node, node.name) for node in self._by_type.get(row_id, [])]

        value = self._lookup(row_id)

        if _is_node(value):
            return [] if _is_calculator(value) else _attribute_rows(value)

        return [_value_row(f"{row_id}/{i}", label, item) for i, (label, item) in enumerate(_items(value))]

    def row(self, row_id: str) -> Row:
        """Return the row of an id, as children() gives it: what the page shows of the input it clicked."""
        if row_id in ROOT_TYPES:
            return next(row for row in self.roots() if row["id"] == row_id)

        label, value = self._resolve(row_id)

        if "/" not in row_id:
            return _node_row(value, label)

        return _value_row(row_id, label, value)

    def leaf(self, row_id: str) -> Leaf:
        """
        Return what a figure of a plottable row needs: a calculator, an expression or a number.

        A calculator's is its table, with the multiplier, addition and bounds Navigate applies; an expression's its text
        and value; a number's its value.
        """
        value = self._lookup(row_id)

        if isinstance(value, _navigate().expression):
            return _expression_data(value, self.dates)

        if _is_node(value) and _is_calculator(value):
            with _evaluating():
                return _calculator_data(value, self.dates[0])

        if not _is_node(value) and _plain_kind(value) == "number":
            return ValueLeaf(node_type=None, shape="value", value=_number(value))

        raise InputsError(f"'{row_id}' is neither a calculator, an expression nor a number, which a figure needs")

    def _lookup(self, row_id: str) -> object:
        """Find the node or value an id names: a node, then an attribute or command of it, then items down its value."""
        return self._resolve(row_id)[1]

    def _resolve(self, row_id: str) -> tuple[str, object]:
        """Find the node or value an id names, with the label its row has: the node's, attribute's or item's."""
        node_id, _, path = row_id.partition("/")
        node = self._nodes.get(node_id)

        if node is None:
            raise InputsError(f"'{row_id}' is not an input of {self.deck.name}")

        if not path:
            return str(node.name), node

        attribute, *steps = path.split("/")
        label, value = attribute, _value(node, attribute)

        if value is None:
            raise InputsError(f"'{row_id}' is not an input of {self.deck.name}")

        for step in steps:
            items = _items(value)

            # an item has one id: its index in ASCII digits, not 01, nor a superscript or another script's digit
            if not (step.isascii() and step.isdigit() and str(int(step)) == step and int(step) < len(items)):
                raise InputsError(f"'{row_id}' is not an input of {self.deck.name}")

            label, value = items[int(step)]

        return label, value


class _FilesRead(logging.Handler):
    """
    Collect the files Navigate's parser reads, from the debug line it logs as it reads each.

    Navigate does not otherwise say which files a deck read: its includes may sit outside the deck's folder, and only
    some of the library's files are read.
    """

    def __init__(self, assumptions: Path | None) -> None:
        super().__init__(logging.DEBUG)
        self.assumptions = assumptions
        self.files: list[Path] = []

    @contextmanager
    def listening(self) -> Iterator[None]:
        """Listen to the parser's debug lines while the block runs, and leave its logger as it was."""
        logger = logging.getLogger(_READ_LOG)
        level = logger.level
        logger.addHandler(self)
        logger.setLevel(logging.DEBUG)

        try:
            yield
        finally:
            logger.removeHandler(self)
            logger.setLevel(level)

    def emit(self, record: logging.LogRecord) -> None:
        args = record.args if isinstance(record.args, tuple) else ()

        if record.msg == _INCLUDE and len(args) == 2:
            self.files.append(Path(str(args[1])))

        elif record.msg == _LOAD and len(args) == 3:
            self.files.append(Path(str(args[2])))

        elif record.msg == _DEFAULT and len(args) == 2 and self.assumptions is not None:
            self.files.append(self.assumptions / "defaults" / str(args[0]) / f"{args[1]}.inc")


# --- the rows of a node ------------------------------------------------------------------------------------------------


def _attribute_rows(node: _Node) -> list[Row]:
    """List a row per attribute with a value, in the order Navigate declares them, then a row per command it uses."""
    return [_value_row(f"{_node_id(node)}/{name}", name, value) for name, value in _set(node)]


def _set(node: _Node) -> Iterator[tuple[str, object]]:
    """
    Yield what a node has, lazily, by deck name: each attribute with a value, then each command used.

    A value is the deck's or, where it sets none, Navigate's default; an attribute with neither is left out.
    """
    for name in (*node.deck_attributes, *node.deck_commands):
        value = _value(node, name)

        # a command the deck does not use leaves its dictionary empty, or holding None
        if value is not None and (name in node.deck_attributes or _items(value)):
            yield name, value


def _value(node: _Node, name: str) -> object:
    """Return the value of a node's attribute or command, by its deck name; None if the node has no such one."""
    if name in node.deck_attributes:
        return getattr(node, _navigate().instance_name(name), None)

    held = _command_attribute(node, name) if name in node.deck_commands else None

    return getattr(node, held) if held else None


def _command_attribute(node: _Node, command: str) -> str | None:
    """
    Where a node keeps what a command sets: set_allow_vessel -> allow_vessels.

    Navigate does not say; its naming does: the name without set_, with one of its words made plural.
    """
    words = command.removeprefix("set_").split("_")

    def plural(word: str) -> str:
        return word[:-1] + "ies" if word.endswith("y") else word + "s"

    candidates = ["_".join(words)] + ["_".join([*words[:i], plural(words[i]), *words[i + 1 :]]) for i in range(len(words))]

    return next((name for name in candidates if hasattr(node, name)), None)


# --- a value as a row --------------------------------------------------------------------------------------------------


def _row(
    row_id: str,
    label: str,
    kind: str,
    node_type: str | None = None,
    preview: str | None = None,
    expandable: bool = False,
    plottable: bool = False,
) -> Row:
    return Row(
        id=row_id,
        label=label,
        kind=kind,
        node_type=node_type,
        preview=preview,
        expandable=expandable,
        plottable=plottable,
    )


def _node_row(node: _Node, label: str, row_id: str | None = None, kind: str = "node") -> Row:
    """
    Make the row of a node: a calculator plots, any other node unfolds if it has an attribute or command to show.

    The preview names the node where the label does not.
    """
    calculator = _is_calculator(node)
    preview = None if label == node.name else node.name

    return _row(
        row_id or _node_id(node),
        label,
        kind,
        node_type=node.type.value,
        preview=preview,
        expandable=not calculator and next(_set(node), None) is not None,
        plottable=calculator,
    )


def _value_row(row_id: str, label: str, value: object) -> Row:
    """
    Make the row of an attribute, command or item, by what its value is.

    A dictionary is a command's: Navigate keeps a command's entries in one, an attribute's value never.
    """
    navigate = _navigate()

    if _is_node(value):
        return _node_row(value, label, row_id, kind="calculator" if _is_calculator(value) else "reference")

    if isinstance(value, navigate.expression):
        # it draws its value, and unfolds into its calculators
        preview = _clip(repr(value))
        return _row(row_id, label, "expression", preview=preview, expandable=bool(value.calculators), plottable=True)

    if isinstance(value, dict | list | tuple):
        count = len(_items(value))
        kind = "command" if isinstance(value, dict) else "list"
        noun = "entr" + ("y" if count == 1 else "ies") if isinstance(value, dict) else "item" + ("" if count == 1 else "s")
        return _row(row_id, label, kind, preview=f"{count} {noun}", expandable=count > 0)

    kind = _plain_kind(value)

    return _row(row_id, label, kind, preview=_clip(_text(value)), plottable=kind == "number")


def _plain_kind(value: object) -> str:
    """Name the kind of a value that holds no node."""
    if isinstance(value, bool):
        return "flag"

    if isinstance(value, numbers.Real | _navigate().scalar):
        return "number"

    if isinstance(value, Enum):
        return "choice"

    return "text"


def _items(value: object) -> list[tuple[str, object]]:
    """List what a row of a list, an expression or a command unfolds into, labelled: an index, a node's name or a key."""
    if isinstance(value, _navigate().expression):
        return [(node.name, node) for node in value.calculators.values()]

    if isinstance(value, dict):
        # Navigate seeds a command's dictionary with an entry per key, None until the deck sets it
        return [(_text(key), item) for key, item in value.items() if item is not None]

    if isinstance(value, list | tuple):
        return [(item.name if _is_node(item) else str(i + 1), item) for i, item in enumerate(value)]

    return []


def _text(value: object) -> str:
    """Spell a value as its row shows it: a number short, a choice by name, a pair of keys joined, a node by name."""
    if isinstance(value, _navigate().scalar):
        value = value.get()

    if isinstance(value, bool):
        return str(value).upper()

    if isinstance(value, numbers.Real):
        # short where that is exact, every digit where it would round: a number's figure and table show this text
        short = f"{float(value):g}"
        return short if float(short) == float(value) else repr(float(value))

    if isinstance(value, Enum):
        return value.name

    if isinstance(value, tuple):
        return " / ".join(_text(part) for part in value)

    if _is_node(value):
        node: _Node = value
        return str(node.name)

    return str(value)


def _clip(text: str) -> str:
    return text if len(text) <= _PREVIEW else text[: _PREVIEW - 1] + "…"


def _is_node(value: object) -> bool:
    return isinstance(value, _navigate().node)


def _is_calculator(node: _Node) -> bool:
    return node.type.value in CALCULATORS


def _hit(entry: _Entry) -> Hit:
    """Make the row a search found, with what the page shows beside it: a node's type, or the node of an attribute."""
    node, node_type = entry.node, entry.type

    if entry.attribute is None:
        return Hit(row=_node_row(node, node.name), of=node_type)

    row = _value_row(f"{_node_id(node)}/{entry.attribute}", entry.attribute, entry.value)

    return Hit(row=row, of=f"{node_type} {node.name}")


def _node_id(node: _Node) -> str:
    """Name a node as an id does, Vessel:feeder_oil, a slash in its name escaped: an id's slashes part its steps."""
    name = str(node.name).replace("%", "%25").replace("/", "%2F")

    return f"{node.type.value}:{name}"


def split_id(row_id: str) -> tuple[str, str, list[str]]:
    """
    Part an id into its node's type and name and the steps below the node, as _node_id and the rows make it.

    Fleet:feeders/Vessels/0 is Fleet, feeders and [Vessels, 0]; a root type's id is the type alone, with no name.
    """
    node_id, _, path = row_id.partition("/")
    node_type, _, name = node_id.partition(":")

    return node_type, unquote(name), path.split("/") if path else []


# --- a calculator as data for a figure ---------------------------------------------------------------------------------


def _calculator_data(node: _Node, start: np.datetime64) -> Leaf:
    """
    Collect a calculator's table, as the deck writes it where Navigate keeps it public, with what Navigate applies to it.

    A Forecast's or Timetable's x counts years from the deck's start date and comes with the dates it stands for. A
    Surface's or Timetable's values are private to Navigate: z is the table read through the calculator, the
    multiplier, addition and bounds applied.
    """
    kind = node.type.value
    about = _Leaf(
        node_type=kind,
        name=node.name,
        multiplier=_number(node.multiplier),
        addition=_number(node.addition),
        bounds=[_number(node.lower_bound), _number(node.upper_bound)],
    )
    if kind == "Variable":
        return ValueLeaf(**about, shape="value", value=_number(node.get()), written=_number(node.value))

    leaf: SeriesLeaf | GridLeaf
    x, y = _numbers(node.x), _numbers(node.y)

    if kind in {"Curve", "Forecast"}:
        leaf = SeriesLeaf(**about, shape="series", x=x, y=y, interpolate=node.interpolate.name)
    else:
        z = [_numbers(node.get(node.x, line)) for line in node.y]
        leaf = GridLeaf(**about, shape="grid", x=x, y=y, z=z, interpolate=node.interpolate.name)

    if kind in {"Forecast", "Timetable"}:
        leaf["dates"] = _dates(node.x, start)

    return leaf


def _expression_data(expression: Any, dates: np.ndarray) -> Leaf:
    """
    Collect an expression's text and its value as Navigate evaluates it.

    One over Forecasts is evaluated at each date a run of the deck steps through, its x the years since the first, the
    start date, as a Forecast's, each value holding until the next step; one over Variables only, or no calculator, is
    one value. One over any other calculator, whose x is not time, gets only its text here, as does one Navigate
    refuses to evaluate.
    """
    kinds = {node.type.value for node in expression.calculators.values()}
    about = _Leaf(node_type="Expression", text=repr(expression))

    try:
        with _evaluating():
            if kinds <= {"Variable"}:
                return ValueLeaf(**about, shape="value", value=_number(expression.get()))

            if kinds <= {"Forecast", "Variable"}:
                years = _navigate().dates_to_years(dates, dates[0])
                x, y = _numbers(years), _numbers(expression.get(years))
                dated = [str(d) for d in dates]
                return SeriesLeaf(**about, shape="series", x=x, y=y, interpolate="PREVIOUS", dates=dated)

    except InputsError:
        pass

    return TextLeaf(**about, shape="text")


@contextmanager
def _evaluating() -> Iterator[None]:
    """
    Evaluate inputs with Navigate: a value it refuses is an InputsError, saying why.

    Navigate refuses the value of a division by zero, an overflow or a power of a negative number; numpy's warning of
    the division stays out of the terminal.
    """
    import numpy as np  # with Navigate

    try:
        with np.errstate(all="ignore"):
            yield
    except (_navigate().error, ArithmeticError, TypeError, ValueError) as e:
        raise InputsError(f"Navigate refuses this input: {e}") from e


def _number(value: object) -> _Number:
    """Turn a value into a number for JSON: a finite float, None for an infinite one, or the text of an expression."""
    if isinstance(value, _navigate().scalar):
        value = value.get()

    if isinstance(value, numbers.Real):
        return float(value) if math.isfinite(value) else None

    return None if value is None else repr(value)


def _numbers(values: object) -> list[float | None]:
    import numpy as np  # with Navigate

    return [float(v) if math.isfinite(v) else None for v in np.asarray(values, dtype=float).ravel()]


def _dates(years: object, start: np.datetime64) -> list[str]:
    """
    Turn years since the start date back into dates.

    The inverse of Navigate's dates_to_years: each calendar year counts as one year, leap or not, so 1 January is always
    a whole number of years from 1 January.
    """
    import numpy as np  # with Navigate

    start_year = start.astype("datetime64[Y]")
    origin = start_year.astype("datetime64[D]")
    offset = float(_navigate().dates_to_years(np.array([start], dtype="datetime64[D]"), origin)[0])
    dates = []

    for value in np.asarray(years, dtype=float).ravel():
        total = value + offset
        whole = math.floor(total + 1e-9)
        year = (start_year + np.timedelta64(whole, "Y")).astype("datetime64[D]")
        length = ((start_year + np.timedelta64(whole + 1, "Y")).astype("datetime64[D]") - year).astype(int)
        dates.append(str(year + np.timedelta64(round((total - whole) * int(length)), "D")))

    return dates
