"""The machine of a lift does what its C does."""

# pylint: disable=missing-function-docstring

from pathlib import Path

from pycparser import c_parser
import pytest

from unitracker_sm import Machine
from unitracker_sm.lift import Lift, fold, main, place, reference, views

CASE = Path(__file__).parent / "lift"
FRAMES = 400


@pytest.fixture(scope="module", name="lift")
def lift_fixture():
    return Lift(CASE)


def expression(text):
    return c_parser.CParser().parse(f"long x = {text};").ext[0].init


def test_machine_writes_what_the_c_writes(lift):
    got, want = Machine(lift.text, lift.data).run(FRAMES), reference(CASE, FRAMES)
    assert len(want) > FRAMES
    assert got.tolist() == want.tolist()


def test_reference_is_the_c(lift):
    del lift
    want = reference(CASE, 4)
    assert want[0].tolist() == [0, 0xD418, 0x0F]
    assert set(want[:, 0].tolist()) == {0, 1, 4}


def test_header_names_storage_and_views():
    storage, found = views(CASE)
    assert storage["R2"] == [3, 1, 4, 1]
    assert found["pos0"] == ("R1", 2, 2)
    assert found["table1"] == ("B0", 14, 4)
    assert "CGEN_REGIONS" not in found


def test_memory_stored_to_is_a_cell_and_the_rest_tables(lift):
    assert lift.cells["counter0"] == "[2]"
    assert lift.data["pos0"] == [0, 0]
    assert lift.tables["O0_0"] == "" and len(lift.data["O0_0"]) == 12
    assert lift.tables["K0"] == " = 0 7"


def test_names_that_share_bytes_are_one(lift):
    assert lift.where["table1"] == ("table0", 2)
    assert "table1" not in lift.tables
    assert len(lift.data["table0"]) == 8


def test_a_trigger_is_left_only_where_control_divides(lift):
    raised = [e for rules in lift.rules.values() for _, effects in rules for e in effects]
    for name, rules in lift.rules.items():
        if name not in ("init", "frame"):
            assert f"!{name}" in raised
            assert (
                len(rules) > 1 or rules[0][0] is not None or raised.count(f"!{name}") > 1 or f"!{name}" in rules[0][1]
            )


def test_an_index_outside_the_song_is_an_error(lift):
    short = lift.data | {"O0_0": lift.data["O0_0"][:4]}
    with pytest.raises(IndexError, match="O0_0"):
        Machine(lift.text, short).run(FRAMES)


@pytest.mark.parametrize(
    "text, value", [("(3 + 4) * 2", 14), ("-(1 << 4) | 3", -13), ("(long)0x10u / 3", 5), ("~0 ^ 5", -6)]
)
def test_fold(text, value):
    assert fold(expression(text)) == value


@pytest.mark.parametrize(
    "text, where", [("B0", ("B0", 0)), ("(char *)(B0 + (9 - 2))", ("B0", 7)), ("4 + (C1 - 1)", ("C1", 3))]
)
def test_place(text, where):
    assert place(expression(text)) == where


def test_main_writes_the_machine_and_checks_it(tmp_path, capsys):
    out = tmp_path / "player.usm"
    assert main([str(CASE), "-o", str(out), "--check", "50"]) == 0
    assert "the same" in capsys.readouterr().out
    assert out.read_text().startswith("table ")
    assert out.with_suffix(".json").exists()


def test_main_fails_a_machine_that_differs(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("unitracker_sm.lift.reference", lambda case, frames: reference(case, frames)[1:])
    assert main([str(CASE), "-o", str(tmp_path / "player.usm"), "--check", "50"]) == 1
    assert "differ at 0" in capsys.readouterr().out
