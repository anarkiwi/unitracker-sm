"""Measuring lifts and choosing players."""

# pylint: disable=missing-function-docstring
import json
import sqlite3

from unitracker_sm import corpus

MEMORY = {
    "sites": [{"addresses": [10, 17, 24]}, {"addresses": [10]}, {"addresses": [30]}],
    "pointers": [{"targets": [100, 200]}, {"targets": [200, 100]}, {"targets": [300]}],
    "patches": [{"pc": 5}, {"pc": 9}],
}
MOVES = {
    "cells": {
        "10": {"role": "cursor"},
        "17": {"role": "cursor"},
        "24": {"role": "cursor"},
        "30": {"role": "sweep"},
        "31": {"role": "sweep", "lows": [30]},
        "40": {"role": "flag"},
    },
    "words": {"50": {"role": "accumulator", "high": 51}},
    "elements": {"60": {"role": "counter"}, "70": {"role": "latch"}},
}
SOURCE = "void f(int a) { if (a) { while (a--) {} } }\nvoid g(int a) { if (a && a > 2) {} }\n"
EMPTY = {"cells": {}, "words": {}, "elements": {}}


def test_measure_counts_voices_and_words_once():
    assert corpus.measure(MOVES, MEMORY, SOURCE) == (1, 1, 2, 2, 2, 4, 2)


def test_fronts_layer_by_dominance():
    points = [[3, 3], [1, 5], [5, 1], [2, 2], [1, 1], [3, 3]]
    assert corpus.fronts(points).tolist() == [0, 0, 0, 1, 2, 0]


def run(tmp_path, rows):
    """A run of ``rows`` of case, family, outcome, state moves and memory evidence."""
    files = {}
    with sqlite3.connect(tmp_path / "results.sqlite") as table:
        table.execute("create table rows (stack, stage, tune, row, primary key (stack, stage, tune))")
        for case, family, outcome, moves, memory in rows:
            files[case] = {"family": family, "path": f"{case}.sid"}
            table.execute("insert into rows values ('B', 'lift', ?, '{}')", (case,))
            table.execute("insert into rows values ('B', 'replay', ?, ?)", (case, json.dumps({"outcome": outcome})))
            folder = tmp_path / "lifts" / "B" / case
            folder.mkdir(parents=True)
            (folder / corpus.SOURCE).write_text(SOURCE)
            (folder / corpus.INFO).write_text(json.dumps({"state_moves": moves} if moves else {}))
            if memory:
                (folder / corpus.MEMORY).write_text(json.dumps(memory))
    (tmp_path / "all.json").write_text(json.dumps({"files": files}))
    return [str(tmp_path), "B", str(tmp_path / "all.json"), "-o", str(tmp_path / "players.json"), "-j", "1"]


def test_main_keeps_one_lift_a_family_and_only_replayed_ones(tmp_path):
    small = MEMORY | {"pointers": [], "patches": []}
    patched = small | {"patches": [{"pc": k} for k in range(9)]}
    args = run(
        tmp_path,
        [
            ("a1", "A", "ok", MOVES, small),
            ("a2", "A", "ok", MOVES, MEMORY),
            ("b1", "B", "ok", MOVES, small),
            ("c1", "C", "writes differ", MOVES, MEMORY),
            ("e1", "E", "ok", None, None),
            ("f1", "F", "ok", MOVES, patched),
            ("g1", "G", "ok", EMPTY, MEMORY),
        ],
    )
    corpus.main(args + ["--fronts", "9"])
    report = json.loads((tmp_path / "players.json").read_text())
    assert [report[k] for k in ("measured", "families", "no view", "empty view")] == [4, 3, 1, 1]
    assert [(p["case"], p["front"]) for p in report["players"]] == [("a2", 0), ("f1", 0), ("b1", 1)]
    assert report["players"][0] | {"cursors": 1, "streams": 2, "patches": 2, "path": "a2.sid"} == report["players"][0]
    corpus.main(args)
    assert [p["family"] for p in json.loads((tmp_path / "players.json").read_text())["players"]] == ["A", "F"]
