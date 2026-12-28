"""Which loops of a C function only count, and over what."""

# pylint: disable=missing-function-docstring

import pytest
from wayward_eagle import c

from unitracker_sm.counted import counted
from unitracker_sm.lift import fold

HEAD = "typedef unsigned char uint8_t; typedef signed char int8_t; extern uint8_t m[8]; void g(uint8_t);\n"
BITS = {"v": 8, "w": 8}


def loops(body, tmp_path):
    (tmp_path / "x.c").write_text(HEAD + "void f(void) { " + body + " }")
    found = counted(c.load(tmp_path / "x.c").functions[0], fold, BITS)
    return [got[:2] for got in found.values() if got], sum(got is None for got in found.values())


@pytest.mark.parametrize(
    "body, values",
    [
        ("for (uint8_t v = 0; v != 3; v++) { g(v); }", [0, 1, 2]),
        ("for (uint8_t v = 2; (int8_t)v >= 0; v = v - 1) { m[v] = 1; }", [2, 1, 0]),
        ("for (uint8_t v = 2; v != 0xFF; v -= 1) g(v);", [2, 1, 0]),
        ("for (uint8_t v = 0; v <= 4; v = v + 2) { g(v); }", [0, 2, 4]),
        ("for (uint8_t v = 5; v < 3; v++) { g(v); }", []),
        ("uint8_t v; for (v = 1; v != 3; ++v) { if (m[v]) { continue; } g(v); }", [1, 2]),
    ],
)
def test_a_loop_tested_first_counts(body, values, tmp_path):
    assert loops(body, tmp_path) == ([("v", values)], 0)


def test_a_loop_tested_last_counts_from_the_statement_before(tmp_path):
    body = "uint8_t v = 0; g(9); v = 0; for (;;) { if (m[v]) { goto L; } g(v); L:; if (v == 2) { break; } v = v + 1; }"
    assert loops(body, tmp_path) == ([("v", [0, 1, 2])], 1)


@pytest.mark.parametrize(
    "body",
    [
        "for (uint8_t v = 0; v != 3; v++) { v = m[v]; }",
        "for (uint8_t v = 0; v != 3; v++) { if (m[v]) { break; } }",
        "for (uint8_t v = 0; v != 3; v++) { if (m[v]) { return; } }",
        "uint8_t v; for (v = 0; v != 3; v++) { g(v); } g(v);",
        "for (uint8_t v = 0; v != 3; v++) { if (m[v]) { goto L; } } L:;",
        "for (uint8_t v = m[0]; v != 3; v++) { g(v); }",
        "for (uint8_t v = 0; v != m[1]; v++) { g(v); }",
        "for (uint8_t v = 0; m[0] != 3; v = v + 2) { g(v); }",
        "uint8_t v = 0; for (;;) { if (m[v]) { continue; } if (v == 2) { break; } v = v + 1; }",
        "uint8_t v = 0; g(1); for (;;) { g(v); if (v == 2) { break; } v = v + 1; }",
        "uint8_t v = 0; for (;;) { g(v); if (v == 2) { break; } else { g(1); } v = v + 1; }",
        "uint8_t w = 0; for (uint8_t v = 0; v != 3; w++) { g(v); }",
        "for (uint8_t v = 0; v != 3; v++) { while (m[v]) { v++; } }",
    ],
)
def test_a_loop_that_does_more_than_count_is_left(body, tmp_path):
    assert loops(body, tmp_path) == ([], 0)


def test_a_break_or_continue_of_an_inner_loop_or_switch_is_no_way_out(tmp_path):
    inner = "while (m[v]) { m[v]--; if (m[0]) { break; } continue; } switch (m[v]) { case 1: break; }"
    body = "for (uint8_t v = 0; v != 2; v++) { " + inner + " }"
    assert loops(body, tmp_path) == ([("v", [0, 1])], 0)


def test_a_counting_loop_inside_another_is_left(tmp_path):
    body = "for (uint8_t v = 0; v != 2; v++) { for (uint8_t w = 0; w != 2; w++) { m[w] = v; } }"
    assert loops(body, tmp_path) == ([("v", [0, 1])], 0)
