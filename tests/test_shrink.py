"""A shrunk machine writes what the machine did."""

# pylint: disable=missing-function-docstring

import pytest

from unitracker_sm import Machine
from unitracker_sm.shrink import Shrink, shrink

OUT = "table room = 0 0 0 0\ncell out @ 0xD400\ncell n\n"


def same(text, frames=6, tables=None):
    small = shrink(text)
    assert Machine(small, tables).run(frames).tolist() == Machine(text, tables).run(frames).tolist()
    return small


def test_a_cell_nothing_reads_goes_with_its_stores():
    small = same(OUT + "cell gone\non frame: gone = n; n = n + 1; out = n")
    assert "gone" not in small


def test_a_register_nothing_reads_stays():
    assert "out = 1" in same(OUT + "on frame: out = 1")


def test_a_value_read_once_by_the_next_effect_is_put_there():
    small = same(OUT + "cell t:16\non frame: n = n + 3; t = n * 100; out = t >> 4")
    assert "cell t" not in small and "out = (n*100&65535)>>4" in small


@pytest.mark.parametrize("value, kept", [("n", "out = n"), ("300", "out = 300&255"), ("n == 2", "out = n==2")])
def test_a_forwarded_value_is_narrowed_only_where_it_may_not_fit(value, kept):
    assert kept in same(OUT + f"cell t\non frame: n = n + 1; t = {value}; out = t")


@pytest.mark.parametrize(
    "rule",
    [
        "on frame: t = n; n = n + 1; out = t",
        "on frame: t = n; out = t + t",
        "on frame: t = n; out = t; n = t + 1",
    ],
)
def test_a_value_read_later_or_twice_keeps_its_cell(rule):
    assert "cell t" in same(OUT + "cell t\n" + rule)


def test_a_lane_or_a_register_is_not_forwarded():
    small = same("cell a[2]\ncell out @ 0xD400\ncell reg @ 0xD401\non frame: a = 5; reg = 2; out = a + reg")
    assert "a = 5" in small and "reg = 2" in small


def test_a_trigger_that_only_raises_another_is_that_one():
    small = same(OUT + "on frame: !a; !a; !b\non a: !b\non b: n = n + 1; out = n")
    assert "on a" not in small and small.count("!b") == 3


def test_a_raise_with_a_lane_is_not_an_alias():
    small = same("table room = 0 0 0 0\ncell out[2] @ 0xD400 + v\non frame: !a; !a\non a: !b[1]\non b: out = v + 1")
    assert "on a: !b[1]" in small


def test_a_last_rule_that_only_raises_takes_the_rules_raised():
    text = OUT + "on frame: n = n + 1; !a\non a if n == 1: out = 1\non a: !b\non b if n == 2: out = 2\non b: out = 3"
    small = same(text)
    assert "on b" not in small
    assert [line.split(":")[0] for line in small.splitlines() if line.startswith("on a")] == [
        "on a if n==1",
        "on a if n==2",
        "on a",
    ]


def test_a_trigger_raised_from_two_places_keeps_its_rules():
    text = (
        OUT + "on frame: n = n + 1; !a; !b\non a if n == 1: out = 1\non a: !b\non b if n == 2: out = 2\non b: out = 3"
    )
    assert "on b if n==2" in same(text)


def test_passes_say_when_nothing_is_left_to_do():
    machine = Shrink(OUT + "on frame: n = n + 1; out = n")
    assert not (machine.chain() or machine.alias() or machine.forward() or machine.dead())


def test_text_keeps_tables_and_generators():
    small = same(
        "table p = tet(440, 985248, 60, 4)\ntable t(a b) = 1 2 3 4\ncell out:16 @ 0xD400\non frame: out = p[t[1].b - 1]"
    )
    assert "table p = tet(440,985248,60,4)" in small and "table t(a b) = 1 2 3 4" in small
