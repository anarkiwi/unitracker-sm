"""Measuring lifts and choosing players."""

# pylint: disable=missing-function-docstring
import json
import sqlite3

from unitracker_sm import corpus

MEMORY = {
    "sites": [
        {"store": True, "addresses": [10, 17, 24]},
        {"store": False, "addresses": [10, 17, 24]},
        {"store": True, "addresses": [30]},
        {"store": False, "addresses": [40]},
        {"store": True, "addresses": [0xD400]},
        {"store": False, "addresses": [0xD400]},
    ],
    "pointers": [{"targets": [100, 200]}, {"targets": [200, 100]}, {"targets": [300]}],
    "splits": [{"low": 1, "high": 2, "entries": 96}],
    "patches": [{"pc": 5}, {"pc": 9}],
}
SOURCE = "void f(int a) { if (a) { while (a--) {} } }\nvoid g(int a) { if (a && a > 2) {} }\n"


def test_measure_counts_each_component():
    assert corpus.measure(MEMORY, SOURCE) == (1, 2, 1, 4, 2)


def test_fronts_layer_by_dominance():
    points = [[3, 3], [1, 5], [5, 1], [2, 2], [1, 1], [3, 3]]
    assert corpus.fronts(points).tolist() == [0, 0, 0, 1, 2, 0]


def archive(tmp_path, rows):
    """An archive of ``rows`` of case, family, outcome and memory evidence, or none."""
    with sqlite3.connect(tmp_path / "results.sqlite") as table:
        table.execute("create table results (id text primary key, payload text not null)")
        for case, family, outcome, memory in rows:
            row = {"family": family, "path": f"{case}.sid", "interrupt": False}
            payload = {"row": row, "replay": {"outcome": outcome} if outcome else None}
            table.execute("insert into results values (?, ?)", (f"run/{case}", json.dumps(payload)))
            (tmp_path / "run" / case).mkdir(parents=True)
            (tmp_path / "run" / case / corpus.SOURCE).write_text(SOURCE)
            if memory:
                (tmp_path / "run" / case / corpus.MEMORY).write_text(json.dumps(memory))
    return tmp_path / "results.sqlite"


def test_main_keeps_one_lift_a_family_and_only_replayed_ones(tmp_path):
    small = MEMORY | {"pointers": [], "patches": []}
    patched = small | {"patches": [{"pc": k} for k in range(9)]}
    results = archive(
        tmp_path,
        [
            ("a1", "A", "ok", small),
            ("a2", "A", "ok", MEMORY),
            ("b1", "B", "ok", small),
            ("c1", "C", "writes differ", MEMORY),
            ("d1", "D", None, MEMORY),
            ("e1", "E", "ok", None),
            ("f1", "F", "ok", patched),
        ],
    )
    out = tmp_path / "players.json"
    corpus.main([str(tmp_path), str(results), "-o", str(out), "-j", "1", "--fronts", "9"])
    report = json.loads(out.read_text())
    assert (report["measured"], report["unmeasured"]) == (4, 1)
    assert [(p["case"], p["front"]) for p in report["players"]] == [("a2", 0), ("f1", 0), ("b1", 1)]
    assert report["players"][0] | {"streams": 2, "patches": 2, "path": "a2.sid"} == report["players"][0]
    corpus.main([str(tmp_path), str(results), "-o", str(out), "-j", "1"])
    assert [p["family"] for p in json.loads(out.read_text())["players"]] == ["A", "F"]
