"""The idioms tables, cells and rules cover, each against writes worked by hand."""

# pylint: disable=missing-function-docstring

from pathlib import Path

import pytest

from unitracker_sm import Machine

OUT = "cell out @ 0xD400\n"
SONG = {
    "order": [0, 0, 3, 12, 0xFF, 0],
    "grid": [57, 0, 0, 60, 1, 2, 0xFF, 0, 0, 69, 0, 0, 0xFF, 0, 0],
    "prog": [0x41, 0, 1, 0x40, 0, 1, 0x21, 0, 3, 0x21, 4, 2],
}
TRACKER = (Path(__file__).parent.parent / "examples" / "tracker.usm").read_text()


def values(machine, frames, address=0xD400):
    """The values written to ``address`` over ``frames``."""
    writes = machine.run(frames)
    return writes[writes[:, 1] == address][:, 2].tolist()


def roles(machine):
    """The role of each cell."""
    return {name: move.role for name, move in machine.moves().items()}


def test_divider_is_a_counter_reloaded_from_a_latch():
    machine = Machine(OUT + """
        cell speed cell tick cell beat
        on init: speed = 3; tick = 1
        on frame: tick = tick - 1; !due
        on due if tick == 0: tick = speed; beat = beat + 1; out = beat
    """)
    assert machine.run(7).tolist() == [[1, 0xD400, 1], [4, 0xD400, 2], [7, 0xD400, 3]]
    assert roles(machine) == {"out": "latch", "speed": "latch", "tick": "counter", "beat": "counter"}


def test_slide_and_vibrato_are_sums_of_a_rate():
    machine = Machine(OUT + """
        cell f:16 cell rate cell up cell n
        on init: rate = 5; f = 0x100; up = 1
        on frame: !move; n = n + 1; out = f; !turn
        on move if up: f = f + rate
        on move: f = f - rate
        on turn if n == 2: n = 0; up = up ^ 1
    """)
    assert values(machine, 6) == [5, 10, 5, 0, 5, 10]
    assert roles(machine)["f"] == "sweep"
    assert roles(machine)["up"] == "flag"
    one_way = Machine("cell f:16 cell rate on frame: f = rate + f")
    assert roles(one_way)["f"] == "accumulator"


def test_a_word_wraps_at_its_width_and_a_byte_at_its_own():
    machine = Machine(OUT + "cell f:16 on init: f = 0xFFFE on frame: f = f + 1; out = f >> 8")
    assert values(machine, 3) == [0xFF, 0, 0]


def test_a_trigger_raised_again_reads_rows_of_any_length():
    machine = Machine(OUT + """
        table score = 0x81 0x82 60 62 0x83 64
        cell pos cell ins
        on frame if score[pos] & 0x80: ins = score[pos] & 0x7F; pos = pos + 1; !frame
        on frame: out = score[pos] + ins; pos = pos + 1
    """)
    assert values(machine, 1) == [62]
    assert machine.state["pos"][0] == 3
    assert roles(machine)["pos"] == "cursor"


def test_a_reader_that_passes_the_end_of_its_table_stops():
    machine = Machine("table score = 0x80 0x80 cell pos on frame if score[pos] & 0x80: pos = pos + 1; !frame")
    with pytest.raises(IndexError, match=r"score\[2\]"):
        machine.run(1)


def test_a_trigger_that_moves_nothing_on_is_refused():
    with pytest.raises(RecursionError, match="spin"):
        Machine("cell x on frame: !spin on spin: x = 1; !spin").run(1)


def test_lanes_write_their_own_registers_in_the_order_raised():
    machine = Machine("""
        table base(lo) = 10 20 30
        cell lead[3] cell reg[3] @ 0xD400 + 7 * v
        on init: lead[1] = 100
        on frame: !voice[2]; !voice[0]; !voice[1]
        on voice: reg = base[v] + lead[1] + lead
    """)
    assert machine.run(1).tolist() == [[1, 0xD40E, 130], [1, 0xD400, 110], [1, 0xD407, (20 + 200) & 0xFF]]


def test_operators_and_signed_rows():
    machine = Machine(OUT + """
        table arp(up) = 0 -3 7
        cell k
        on frame: out = (60 + arp[k]) * 2 | 1; k = k + 1; !wrap; !mid; out = 1 << k
        on wrap if k >= 3: k = 0
        on mid if (k != 1) & (k <= 2) & (k > 0) & !(k > 9): out = -k ^ ~0
    """)
    assert values(machine, 3) == [121, 2, 115, 1, 4, 135, 1]


def test_roles_of_stores_that_are_no_step():
    machine = Machine("""
        cell a cell b cell c
        on frame: a = 9 - a; b = b ^ a; c = b
    """)
    moves = machine.moves()
    assert all(move.loads and move.role == "latch" for move in moves.values())


def test_tracker_plays_its_order_and_programs():
    high = values(Machine(TRACKER, SONG), 14, 0xD401)
    assert high[:2] == [14, 14]
    assert high[2:6] == [17, 21, 17, 21]
    assert high[6:8] == [58, 58]
    assert high[8:] == high[:6]


def test_tracker_order_permutes_the_grid():
    song = SONG | {"order": [3, 12, 0, 0, 0xFF, 0]}
    high = values(Machine(TRACKER, song), 14, 0xD401)
    assert high[:8] == [58, 58, 14, 14, 17, 21, 17, 21]


def test_tracker_voices_write_frequency_high_byte_first():
    writes = Machine(TRACKER, SONG).run(1)
    assert writes[:, 1].tolist() == [a + 7 * v for v in range(3) for a in (0xD404, 0xD401, 0xD400)]
    found = roles(Machine(TRACKER, SONG))
    assert [found[name] for name in ("tick", "left", "row", "song", "note")] == [
        "counter",
        "counter",
        "cursor",
        "cursor",
        "latch",
    ]


def test_only_the_first_rule_that_holds_fires():
    machine = Machine(OUT + """
        cell state
        on frame if state == 0: state = 1; out = 10
        on frame if state == 1: state = 2; out = 20
        on frame: out = 30
    """)
    assert values(machine, 4) == [10, 20, 30, 30]


def test_a_last_raise_is_a_turn_of_a_loop_and_not_a_deeper_call():
    text = "table t = tet(440, 985248, 0, 600, 96)\ncell n:16\non frame if n < 1000: n = n + 1; !frame\non frame:"
    machine = Machine(text)
    machine.run(1)
    assert machine.state["n"][0] == 1000


def test_a_cell_starts_as_it_is_bound():
    machine = Machine("cell a[3]\ncell b\non frame: b = a[1] + a[2]", {"a": [1, 2, 3]})
    machine.run(1)
    assert machine.state["b"][0] == 5


def test_a_lane_a_cell_does_not_have_is_an_error():
    with pytest.raises(IndexError, match="a\\[3\\]"):
        Machine("cell a[3]\non frame: a[3] = 1").run(1)


def test_a_trigger_with_no_rule_is_an_error():
    with pytest.raises(KeyError, match="gone"):
        Machine("cell a\non frame: !gone; a = 1").run(1)
