"""
lantern [PATH ...]: open the viewer with the results files at PATH, a folder loading every .parquet below it.

With --deck, the page shows a run's inputs too: the deck it was made from, read by Navigate's parser as it is on disk now,
its library files from the --assumptions folder.

With --plot or --data, write a plot to plots/ or the rows to data.csv in the current folder instead of serving them.
--plot draws one plot, or one panel of it, of each run or of runs together, by the ids --list prints; --scale sizes
its pages. --init writes the plots.yaml Lantern ships with into the current folder, to edit. --version names the
Lantern and the schemas it reads.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import re
import sys
import webbrowser
from pathlib import Path

from lantern import export
from lantern.config import ConfigError, write_catalogue
from lantern.data import SCHEMA_VERSIONS, STUDY_SCHEMA_VERSIONS, ResultsFileError, lantern_version
from lantern.server import make_server
from lantern.session import Session

PORT = 8050
PLOTS = Path("plots")
DATA = Path("data.csv")
CATALOGUE = Path("plots.yaml")
# the variable Navigate reads its assumptions folder from
ASSUMPTIONS_ENV = "ASSUMPTIONS_DATA_DIR"
_PLOT = re.compile(r"([^\[\],]+)(?:\[([^\[\]]*)\](?:\[([^\[\]]*)\])?)?")


def _plot(value: str) -> export.Spec:
    """Argparse type: a plot id, the runs in its first brackets, None for each run, and the panel in its second."""
    match = _PLOT.fullmatch(value.strip())

    if not match:
        raise argparse.ArgumentTypeError(f"expected ID, ID[RUN,...] or ID[RUN,...][PANEL], got {value!r}")

    plot_id, inside, panel = match.groups()
    runs = [run.strip() for run in inside.split(",") if run.strip()] if inside else None

    return plot_id.strip(), runs, panel.strip() if panel else None


def _scale(value: str) -> float:
    """Argparse type: a factor above 0; argparse reports one that is not a number."""
    scale = float(value)

    if not scale > 0:
        raise argparse.ArgumentTypeError(f"expected a number above 0, got {value!r}")

    return scale


def _version_line() -> str:
    """Name the Lantern and the results and study schemas it reads."""
    results = ", ".join(str(number) for number in SCHEMA_VERSIONS)
    study = ", ".join(str(number) for number in STUDY_SCHEMA_VERSIONS)

    return f"Lantern {lantern_version()}, reads results schema {results}, study schema {study}"


def main() -> int:
    """Load the given results and serve the viewer in the browser, or write the plots or the rows to files."""
    parser = argparse.ArgumentParser(prog="lantern", description="Browser viewer for Navigate results files.")
    parser.add_argument("paths", nargs="*", type=Path, metavar="PATH", help="results files, or folders of them")
    parser.add_argument("--version", action="version", version=_version_line(), help="print the version and exit")
    parser.add_argument(
        "--plot",
        action="append",
        type=_plot,
        metavar="ID[RUN,...][PANEL]",
        help=f"write one plot as an HTML page into {PLOTS}/, of each run, or of the runs in brackets drawn "
        "together, and only the panel in the second brackets if given; repeat it for more, by the "
        "ids, runs and panels --list prints, and quote it where the shell expands []",
    )
    parser.add_argument(
        "--scale",
        type=_scale,
        default=1.0,
        metavar="FACTOR",
        help="with --plot, draw the text, margins and panel height of each page at FACTOR times their size, "
        "such as 0.8 for a small frame",
    )
    parser.add_argument(
        "--deck",
        type=Path,
        metavar="DECK",
        help="the deck (.nav) the runs were made from, to show a run's inputs; read as it is on disk now, with Navigate",
    )
    parser.add_argument(
        "--assumptions",
        type=Path,
        metavar="DIR",
        default=os.environ.get(ASSUMPTIONS_ENV),
        help=f"the assumptions folder the deck's library files come from, as Navigate's -d; {ASSUMPTIONS_ENV} by default",
    )
    parser.add_argument("--list", action="store_true", help="print the runs and the ids and panels of the plots with data")
    parser.add_argument("--data", action="store_true", help=f"write the rows of the results files as one CSV, {DATA}")
    parser.add_argument(
        "--init",
        action="store_true",
        help=f"write the {CATALOGUE} Lantern ships with into the current folder, to edit; one already there is kept",
    )
    args = parser.parse_args()

    try:
        if args.init:
            write_catalogue(CATALOGUE)

        if args.data:
            export.rows(args.paths, DATA)

        if (args.init or args.data) and not (args.plot or args.list):
            return 0

        if args.deck is not None and not args.deck.is_file():
            raise FileNotFoundError(f"no deck at '{args.deck}'")

        session = Session(args.paths, args.deck, args.assumptions)

        if args.list:
            sys.stdout.write(export.listing(session))

        if args.plot:
            export.plots(session, PLOTS, args.plot, args.scale)

        if args.plot or args.list:
            return 0

    except (OSError, ResultsFileError, ConfigError, export.ExportError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    try:
        server = make_server(session, PORT)
    except OSError:
        server = make_server(session, 0)

    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Lantern is running at {url} (Ctrl+C to stop)", flush=True)
    # the server already listens, so the browser's request waits until it serves
    webbrowser.open(url)

    with server, contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()

    return 0


if __name__ == "__main__":
    sys.exit(main())
