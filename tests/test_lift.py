"""The machine of a lift does what its C does."""

# pylint: disable=missing-function-docstring

from pathlib import Path

import pytest
from wayward_eagle import c

from unitracker_sm import Machine
from unitracker_sm.lift import Lift, Unbounded, fold, main, named, place, reference, units, views

CASE = Path(__file__).parent / "lift"
FRAMES = 400


@pytest.fixture(scope="module", name="lift")
def lift_fixture():
    return Lift(CASE)


def expression(text, tmp_path):
    (tmp_path / "x.c").write_text(f"extern char B0[], C1[]; long x = (long)({text});")
    return c.load(tmp_path / "x.c").ast.ext[-1].init.expr


def test_machine_writes_what_the_c_writes(lift):
    got, want = Machine(lift.text, lift.data).run(FRAMES), reference(CASE, FRAMES)
    assert len(want) > FRAMES
    assert got.tolist() == want.tolist()


def test_reference_is_the_c(lift):
    del lift
    want = reference(CASE, 4)
    assert want[0].tolist() == [0, 0xD418, 0x0F]
    assert set(want[:, 0].tolist()) == {0, 1, 4}


def test_c_names_storage_and_views():
    storage, found = views(*named(CASE))
    assert storage["R2"] == ([3, 1, 4, 1], 8)
    assert storage["starts"] == ([0x1800, 0x1806], 16)
    assert found["R2"] == ("R2", 0, 4)
    assert found["pos0"] == ("R1", 2, 2)
    assert found["table1"] == ("B0", 14, 4)
    assert "K_SPEED" not in found


def test_memory_stored_to_is_a_cell_and_the_rest_tables(lift):
    assert lift.cells["counter0"] == "[2]:8"
    assert lift.data["pos0"] == [0, 0]
    assert lift.tables["O0_0"] == "" and len(lift.data["O0_0"]) == 12
    assert lift.data["K0"] == [0, 7]
    assert lift.tables["parts"] == " = 0 0"


def test_views_never_stored_through_are_each_a_table(lift):
    assert lift.where["table1"] == ("table1", 0) and lift.where["table0"] == ("table0", 0)
    assert lift.data["table1"] == lift.data["table0"][2:6]


FOUND = {"a": ("B", 0, 4), "b": ("B", 2, 4), "c": ("B", 5, 4), "d": ("B", 8, 2), "e": ("C", 0, 4)}


def test_views_that_share_bytes_with_one_stored_through_are_one_unit():
    where, made = units(FOUND, set(FOUND), {"b"})
    assert where == {"a": ("a", 0), "b": ("a", 2), "c": ("a", 5), "d": ("d", 0), "e": ("e", 0)}
    assert made == {"a": ("B", 0, 9, True), "d": ("B", 8, 2, False), "e": ("C", 0, 4, False)}


def test_a_view_not_in_use_is_no_unit():
    where, made = units(FOUND, {"a", "c"}, {"c"})
    assert where == {"a": ("a", 0), "c": ("c", 0)}
    assert made == {"a": ("B", 0, 4, False), "c": ("B", 5, 4, True)}


@pytest.mark.parametrize(
    "access",
    ["((uint8_t *)0x1234)[R0[0]]", "*(uint8_t *)(uintptr_t)(0x1000 + R0[0])"],
)
def test_memory_reached_through_no_view_is_refused(access, tmp_path):
    for name in ("lift.h", "lift.c"):
        (tmp_path / name).write_text((CASE / name).read_text())
    text = (tmp_path / "lift.c").read_text()
    (tmp_path / "lift.c").write_text(text.replace("R0[0] = K_SPEED;", f"R0[0] = {access};"))
    with pytest.raises(Unbounded, match="cgen_play reaches memory through no view"):
        Lift(tmp_path)


def test_a_trigger_is_left_only_where_control_divides(lift):
    raised = [e[1:] for rules in lift.rules.values() for _, effects in rules for e in effects if e[0] == "!"]
    for name, rules in lift.rules.items():
        if name not in ("init", "frame"):
            sites = [r for r in raised if r.split("[")[0] == name]
            alone = len(rules) == 1 and rules[0][0] is None and f"!{name}" not in rules[0][1]
            assert sites and not (alone and sites == [name])


def effects_of(lift):
    return [e for rules in lift.rules.values() for _, effects in rules for e in effects]


def test_a_parameter_nothing_stores_to_is_the_lane(lift):
    assert lift.lane["cgen_play_step"] == "v3"
    assert "cgen_play_step_v3" not in lift.cells
    assert not any(e.startswith("!cgen_play_step[") for e in effects_of(lift))
    assert any("pos0[v]" in e for e in effects_of(lift))


def test_a_loop_that_counts_is_its_body_raised_in_each_lane(lift):
    (name,) = {e.split("[")[0] for e in effects_of(lift) if "_lane" in e}
    assert [e for e in effects_of(lift) if e.startswith(name)] == [f"{name}[0]", f"{name}[1]"]
    assert lift.var("cgen_play", "v3") == "v"
    assert "cgen_play_v3" not in lift.cells
    assert lift.lane["cgen_play"] is None


def test_a_parameter_of_a_function_called_once_is_what_is_passed(lift):
    assert lift.var("cgen_play_update", "v8") == "cgen_play_step_v6"
    assert "cgen_play_update_v8" not in lift.cells
    assert lift.var("f1", "v2") == "cgen_play_step_v4"


def test_a_passed_lane_is_bound_only_where_the_lane_is_kept(lift):
    assert lift.var("cgen_play_update", "v3") == "v"
    assert lift.var("f1", "v1") == "v"
    assert ("f1", "v1") not in lift.bound


def test_control_with_one_way_out_has_no_trigger_for_what_follows(lift):
    assert not any(name.endswith("_then") for name in lift.rules)
    assert "cgen_play_step_L1" in lift.rules


def test_an_index_outside_the_song_is_an_error(lift):
    short = lift.data | {"O0_0": lift.data["O0_0"][:4]}
    with pytest.raises(IndexError, match="O0_0"):
        Machine(lift.text, short).run(FRAMES)


@pytest.mark.parametrize(
    "text, value", [("(3 + 4) * 2", 14), ("-(1 << 4) | 3", -13), ("(long)0x10u / 3", 5), ("~0 ^ 5", -6)]
)
def test_fold(text, value, tmp_path):
    assert fold(expression(text, tmp_path)) == value


@pytest.mark.parametrize(
    "text, where", [("B0", ("B0", 0)), ("(char *)(B0 + (9 - 2))", ("B0", 7)), ("4 + (C1 - 1)", ("C1", 3))]
)
def test_place(text, where, tmp_path):
    assert place(expression(text, tmp_path)) == where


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
