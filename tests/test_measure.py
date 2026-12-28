"""The measures of a machine, each against a machine small enough to count by hand."""

# pylint: disable=missing-function-docstring

import json
from pathlib import Path

import pytest

from unitracker_sm import corpus
from unitracker_sm.lift import Lift
from unitracker_sm.measure import Measure, main, measure, run, source, table, view
from unitracker_sm.shrink import shrink

CASE = Path(__file__).parent / "lift"
OUT = "cell out @ 0xD400\n"
TRACKER = (Path(__file__).parent.parent / "examples" / "tracker.usm").read_text()
SONG = {
    "order": [0, 0, 3, 12, 0xFF, 0],
    "grid": [57, 0, 0, 60, 1, 2, 0xFF, 0, 0, 69, 0, 0, 0xFF, 0, 0],
    "prog": [0x41, 0, 1, 0x40, 0, 1, 0x21, 0, 3, 0x21, 4, 2],
}
MOVES = {
    "cells": {"10": {"role": "cursor"}, "30": {"role": "sweep"}},
    "words": {},
    "elements": {"60": {"role": "latch"}},
}
MEMORY = {"sites": [], "pointers": [{"targets": [100, 200]}, {"targets": [300]}], "patches": []}


def kept(text):
    """The names of the numbers kept and of the passing cells of a machine."""
    numbers, passing = Measure(OUT + text).keeps
    return sorted({name for name, _ in numbers}), sorted(passing)


def test_size_counts_what_is_written():
    text = "table t = 1 2\ncell n\non frame if n < 2: n = n + t[n]; !say\non frame: n = 0\non say: out = n"
    assert Measure(OUT + text).size() == {
        "tables": 1,
        "cells": 2,
        "triggers": 3,
        "rules": 3,
        "effects": 4,
        "terms": 13,
    }


def test_a_cell_stored_before_it_is_read_passes_and_one_read_first_is_kept():
    assert kept("cell n cell t\non frame: t = n + 1; n = t; out = t") == (["n"], ["t"])


def test_a_cell_one_rule_of_a_trigger_leaves_unstored_is_kept():
    text = "cell n cell t\non frame: n = n + 1; !pick; out = t\non pick if n & 1: t = n\n"
    assert kept(text) == (["n", "t"], [])
    assert kept(text + "on pick: t = 0") == (["n"], ["t"])


def test_what_a_raised_trigger_stores_is_stored_and_what_it_needs_is_needed():
    text = "cell n cell t cell u\non frame: !load; out = t + u\non load: t = n; n = n + 1; !more\non more: u = t"
    assert kept(text) == (["n"], ["t", "u"])


def test_a_loop_settles():
    text = "cell n cell i cell t\non frame: i = 0; t = 0; !turn; n = t\non turn if i < 3: t = t + n; i = i + 1; !turn"
    assert kept(text) == (["n"], ["i", "t"])


def test_a_store_in_another_lane_is_not_one_in_the_rules_own():
    text = "cell n[2] cell t[2]\non frame: !set[1]; out = t\non set: t = n; n = n + 1"
    assert kept(text) == (["n", "t"], [])
    assert kept(text.replace("!set[1]", "!set")) == (["n"], ["t"])


def test_a_number_named_outright_is_the_same_in_any_lane():
    text = "cell n[2] cell t[2]\non frame: !set[1]; out = t[0]\non set: t[0] = n; n = n + 1"
    assert kept(text) == (["n"], ["t"])


def test_a_store_at_an_index_that_is_read_stores_no_number_for_sure():
    text = "cell n cell t[4]\non frame: n = n + 1; t[n & 3] = n; out = t[0]"
    assert kept(text) == (["n", "t"], [])


def test_state_is_counted_by_how_it_is_reached():
    text = """
        cell beat cell pos[3] cell mem[8] cell got cell hit
        on frame: beat = beat + 1; !lane[0]; !lane[1]; !lane[2]
        on lane: got = mem[pos]; hit = got == 3; pos = pos + 1; mem[4] = mem[4] ^ hit; out = got
    """
    assert Measure(OUT + text).state() == {
        "kept": 4,
        "laned": 1,
        "indexed": 1,
        "kept cells": 3,
        "passing": 2,
        "verdicts": 1,
    }


def test_control_counts_the_rules_that_are_not_the_players():
    text = """
        cell n cell ok
        on frame: n = n + 1; ok = 0; !pick; !say; !check; !none
        on pick if n == 1: out = 1
        on pick if n == 2: out = 1
        on pick if 0: out = 3
        on pick: ok = n > 4
        on pick: out = 9
        on say if ok:
        on say: out = n; !say2
        on say2 if n > 9: n = 0; !say
        on check if n > 7: !trap
        on lost: out = 0
        on none:
    """
    assert Measure(OUT + text).control() == {
        "conditions": 6,
        "settled": 1,
        "unreachable": 2,
        "empty": 2,
        "errors": 1,
        "again": 1,
        "verdict": 1,
        "widest": 5,
        "single": 4,
        "fan": 4,
        "depth": 1,
        "loops": 1,
    }


def test_triggers_alike_but_for_names_are_one_kind_and_for_numbers_another():
    text = """
        cell a cell b cell c
        on frame: !one; !two; !three
        on one if a == 0: a = 5; out = a
        on one: a = a - 1
        on two if b == 0: b = 5; out = b
        on two: b = b - 1
        on three if c == 0: c = 7; out = c
        on three: c = c - 1
    """
    found = Measure(OUT + text).repeats()
    assert (found["rules renamed"], found["triggers renamed"]) == (3, 2)
    assert (found["rules renumbered"], found["triggers renumbered"]) == (4, 4)


def test_triggers_that_raise_different_kinds_are_different_kinds():
    text = """
        cell a cell b
        on frame: !one; !two
        on one: a = a + 1; !up
        on two: b = b + 1; !down
        on up: out = 1
        on down: out = 2; out = 3
    """
    one = Measure(OUT + text)
    kinds = one.alike(True)
    assert kinds["one"] != kinds["two"]
    assert one.repeats()["rules renamed"] == 1 and one.repeats()["triggers renamed"] == 0
    same = Measure(OUT + text.replace("out = 2; out = 3", "out = 1")).alike(True)
    assert same["one"] == same["two"] and same["up"] == same["down"]


def test_a_loop_is_a_kind_by_what_it_does():
    text = """
        cell i cell j
        on frame: i = 0; j = 0; !a; !b
        on a if i < 3: i = i + 1; !a
        on b if j < 3: j = j + 1; !b
    """
    kinds = Measure(OUT + text).alike(True)
    assert kinds["a"] == kinds["b"] != kinds["frame"]


def test_operators_over_the_same_operands_are_counted_again():
    found = Measure(OUT + "cell n\non frame: n = (n + 1) & 3; out = (n + 1) & 3; out = n + 2").repeats()
    assert (found["operators"], found["operators again"]) == (5, 2)


def test_the_tracker_keeps_its_positions_and_passes_its_pitch():
    numbers, passing = Measure(TRACKER).keeps
    assert passing == {"freq"}
    assert {name for name, _ in numbers} == {"speed", "tick", "row", "left", "note", "shift", "pc", "song"}
    assert Measure(TRACKER).state()["laned"] == 6
    assert run(TRACKER, SONG, 200) == {"frames": 200, "read first": 8, "kept unseen": 0, "passing seen": 0}


def test_a_run_shows_a_passing_cell_that_is_not():
    seen = run(OUT + "cell n cell t\non frame: n = n + 1; out = t; t = n", {}, 3)
    assert seen["read first"] == 2 and seen["kept unseen"] == 0 and seen["passing seen"] == 0


@pytest.fixture(scope="module", name="lifted")
def lifted_fixture():
    lift = Lift(CASE)
    return shrink(lift.text), lift.data


def test_no_passing_cell_of_a_lift_is_read_before_it_is_stored(lifted):
    text, data = lifted
    seen = run(text, data, 400)
    assert seen["passing seen"] == 0 and seen["read first"] > 0
    assert Measure(text).state()["passing"] > 0


def test_the_c_of_a_lift_is_measured_by_its_text_and_its_tree():
    found = source(CASE)
    text = (CASE / "lift.c").read_text()
    assert found["functions"] == 7
    assert found["decisions"] == corpus.rules(text)
    assert found["locals"] == 16
    assert found["lines"] < len(text.splitlines())
    assert found["terms"] > found["statements"] > found["locals"]


def test_a_machine_is_held_against_its_c(lifted):
    found = measure(lifted[0], CASE)
    assert found["view"] == {}
    assert found["over"]["rules per decision"] == round(found["size"]["rules"] / found["c"]["decisions"], 2)
    assert "cells per state" not in found["over"]
    assert 0.5 < found["over"]["conditions per decision"] < 2


def test_the_lifters_view_is_its_state_by_role(tmp_path):
    (tmp_path / corpus.SOURCE).write_text("void f(int a) { if (a) {} }\n")
    assert view(tmp_path) == {}
    (tmp_path / corpus.INFO).write_text(json.dumps({"state_moves": MOVES}))
    (tmp_path / corpus.MEMORY).write_text(json.dumps(MEMORY))
    found = view(tmp_path)
    assert found["state"] == 3 and found["streams"] == 2 and found["rules"] == 1


def test_table_has_a_line_a_measure_and_a_column_a_machine():
    lines = table(["a", "long"], [{"size": {"rules": 1}}, {"size": {"rules": 22, "cells": 3}}]).splitlines()
    assert [line.split() for line in lines] == [["a", "long"], ["size:", "rules", "1", "22"], ["size:", "cells", "3"]]
    assert len({len(line) for line in lines}) == 1


def test_main_prints_measures_and_fails_a_run_that_shows_otherwise(tmp_path, capsys, lifted):
    path = tmp_path / "m.usm"
    path.write_text(lifted[0])
    path.with_suffix(".json").write_text(json.dumps(lifted[1]))
    assert main([str(path), "--c", str(CASE), "--run", "50", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)["m"]
    assert found["run"]["frames"] == 50 and found["c"]["functions"] == 7
    assert main([str(path)]) == 0
    assert "size: rules" in capsys.readouterr().out
