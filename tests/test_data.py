"""The names of the results files at paths: after the file, or its path in a folder, told apart where alike."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from lantern.data import results_files


@pytest.fixture
def tree(single: Path, working_folder: Path) -> Path:
    """Copy the results file of one run to several paths of the working folder, some of one name."""
    for path in ["section1/study1/x", "section2/study1/x", "section1/study1/y", "section1/other/x", "loose/x"]:
        (working_folder / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(single, working_folder / f"{path}.parquet")

    return working_folder


@pytest.mark.parametrize(
    ("paths", "names"),
    [
        (["section1/study1/y.parquet"], ["y"]),
        (["section1/study1"], ["x", "y"]),
        (["section1/study1/x.parquet", "section2/study1/x.parquet"], ["section1/x", "section2/x"]),
        (["section1/study1", "section2/study1"], ["section1/x", "y", "section2/x"]),
        (["section1/study1/x.parquet", "section1/other/x.parquet"], ["study1/x", "other/x"]),
        (["loose/x.parquet", "section1/study1/x.parquet"], ["loose/x", "study1/x"]),
        (["section1"], ["other/x", "study1/x", "study1/y"]),
        (
            ["section1/study1/x.parquet", "section1/other/x.parquet", "section2/study1/x.parquet"],
            ["section1/study1/x", "other/x", "section2/study1/x"],
        ),
    ],
)
def test_names(tree: Path, paths: list[str], names: list[str]) -> None:
    """A file is named after itself, or its path in a folder; files of one name by the nearest folder they differ in."""
    assert [name for _, name in results_files([tree / path for path in paths])] == names


def test_relative_paths(tree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The folders above a file given by a relative path are those it names, its ".." resolved."""
    monkeypatch.chdir(tree / "section1")

    found = results_files([Path("study1/x.parquet"), Path("../section2/study1/x.parquet")])

    assert [name for _, name in found] == ["section1/x", "section2/x"]


def test_found_twice(tree: Path) -> None:
    """A file found in a folder and given itself is listed once, by the name it was first found under."""
    found = results_files([tree / "section1/study1", tree / "section1/study1/x.parquet"])

    assert found == [(tree / "section1/study1/x.parquet", "x"), (tree / "section1/study1/y.parquet", "y")]
