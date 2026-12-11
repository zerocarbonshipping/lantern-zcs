"""
Fixtures: a Navigate results file of one run, a compiled file made from it, and the plots.yaml Lantern ships with.

fixtures/attribute_coverage.parquet is the results file of Navigate's attribute_coverage deck, which touches every
attribute of the model, so every plot of plots.yaml has data in it. The weekly navigate workflow makes it again from
Navigate's dev branch, in the navigate-zcs repository:

    navigate tests/end_to_end/simulations/attribute_coverage/attribute_coverage.nav -d assumptions --output-dir DIR

The deck writes no regulation.surplus_revenue: its one regulation with surplus units has no flexibility price. The
rows of reg_transport are added by hand, its surplus_units at 100 USD each, until the deck writes them.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from lantern import config
from lantern.server import make_server

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from http.server import ThreadingHTTPServer

    from lantern.session import Session

SINGLE = Path(__file__).parent / "fixtures" / "attribute_coverage.parquet"
SCALES = {"a": 1.0, "b": 2.0, "a_median": 1.0, "a_p05": 0.8, "a_p95": 1.2}
SUMMARIES = {"a": {"median": "a_median", "low": "a_p05", "high": "a_p95"}}


@pytest.fixture(scope="session", autouse=True)
def packaged_plots_yaml() -> Iterator[None]:
    """Read the plots.yaml Lantern ships with, never one in the working or home folder."""
    # PLOTS_FILES is fixed when lantern.config is imported, so changing folder alone would not do
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "PLOTS_FILES", ())
        yield


@pytest.fixture(autouse=True)
def working_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Run each test in a folder of its own, where --plot and --data write."""
    monkeypatch.chdir(tmp_path)

    return tmp_path


@pytest.fixture
def serve() -> Iterator[Callable[[Session], str]]:
    """Serve sessions on free ports, never Lantern's 8050, until the test ends: serve(session) is the address of one."""
    servers: list[ThreadingHTTPServer] = []

    def start(session: Session) -> str:
        servers.append(server := make_server(session, 0))
        threading.Thread(target=server.serve_forever, daemon=True).start()

        return f"http://127.0.0.1:{server.server_address[1]}"

    yield start

    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope="session")
def single() -> Path:
    """Return the results file of one run."""
    return SINGLE


@pytest.fixture(scope="session")
def compiled(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Write a compiled file, study.parquet, of the runs a and b, and a's summary over its samples, as Horizon does."""
    # Polars only after lantern, which sets the threads Polars takes before Polars reads the setting on import
    import polars as pl

    meta = json.loads(pl.read_parquet_metadata(SINGLE)["navigate"])
    rows = pl.read_parquet(SINGLE)
    runs = [
        rows.select(pl.lit(run).alias("run"), pl.exclude("value"), pl.col("value") * scale) for run, scale in SCALES.items()
    ]
    path = tmp_path_factory.mktemp("compiled") / "study.parquet"
    study = {"study_schema_version": 1, "summaries": SUMMARIES}
    pl.concat(runs).write_parquet(path, metadata={"navigate": json.dumps(meta | study)})

    return path
