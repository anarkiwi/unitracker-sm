"""Where the rows of a machine's tables go as it runs."""

# pylint: disable=missing-function-docstring

import pytest

from unitracker_sm.flows import bias, flows, main
from unitracker_sm.model import PARSER

TEXT = """
table ins = 0 5 9
table wave = 0 0x11 0x41 0x21 0xFF
table next = 0 0 2 3 0 1
table song = 1 2 0xFF
cell at
cell pos
cell held
cell ctrl @ 0xD404
cell pulse @ 0xD402
on init: pos = 1
on frame if song[at] == 0xFF: at = 0
on frame: held = ins[song[at]]; at = at + 1; !voice
on voice if wave[pos] == 0xFF: pos = next[1 + pos]; !voice
on voice: ctrl = wave[pos]; pulse = held + 1; pos = pos + 1
"""


@pytest.fixture(name="run", scope="module")
def _run():
    return flows(TEXT, {}, None, 12)


def test_a_table_is_known_by_the_register_its_rows_reach(run):
    assert run.found["reg"] == {"wave": {0xD404: {1, 2, 3}}, "ins": {0xD402: {1, 2}}}


def test_a_value_kept_in_a_cell_is_still_of_its_row(run):
    assert run.came["held", 0] <= {("ins", 1), ("ins", 2)} and run.came["held", 0]


def test_a_table_whose_rows_index_another_is_noted(run):
    assert run.found["index"]["song"] == {"ins": {0, 1}}
    assert set(run.found["index"]["next"]) == {"wave", "next"}


def test_a_row_a_rule_tests_is_noted_whatever_rule_fires(run):
    assert run.found["test"]["song"] == {"frame": {0, 1, 2}}
    assert run.found["test"]["wave"] == {"voice": {1, 2, 3, 4}}


def test_reads_are_kept_by_the_tables_of_their_index_and_what_it_adds(run):
    assert run.reads["ins"] == {frozenset({"song"}): {0: {1, 2}}}
    assert run.reads["next"][frozenset()] == {1: {5}}
    assert run.reads["wave"][frozenset({"next"})] == {0: {1, 2, 3, 4}}


@pytest.mark.parametrize("index, adds", [("x", 0), ("3 + x", 3), ("x + y - 8254 & 65535", -8254), ("2 + (x & 255)", 2)])
def test_what_an_index_adds_to_what_it_reads(index, adds):
    rule = PARSER.parse(f"cell x\ncell y\ntable t = 0\non frame: x = t[{index}]").children[-1]
    assert bias(next(rule.find_data("index")).children[0]) == adds


def test_main_prints_how_many_rows_went_where(tmp_path, capsys):
    (tmp_path / "m.usm").write_text(TEXT)
    (tmp_path / "m.json").write_text("{}")
    main([str(tmp_path / "m.usm"), "12"])
    assert '"54276": 3' in capsys.readouterr().out


def test_a_table_that_is_another_from_some_rows_on_is_noted_as_the_other():
    text = TEXT.replace("table song", "table late = 0x41 0x21 0xFF\ntable song").replace(
        "ctrl = wave[pos]", "ctrl = late[pos - 2]"
    )
    text = text.replace("on init: pos = 1", "on init: pos = 2").replace("3 0 1", "3 0 2")
    run = flows(text, {}, {"late": ("wave", 2)}, 12)
    assert run.found["reg"]["wave"] == {0xD404: {2, 3}}
    assert "late" not in run.reads and run.reads["wave"][frozenset({"next"})] == {0: {2, 3, 4}}
