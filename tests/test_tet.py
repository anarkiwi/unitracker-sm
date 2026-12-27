"""Pitch tables against equal temperament."""

# pylint: disable=missing-function-docstring

import numpy as np
import pytest

from unitracker_sm import fit, tet

PAL = 985248


def test_rows_are_semitones_from_a4():
    table = tet(440, PAL, 57, 25)
    assert table[12] == 7493
    assert table[0] == 3746
    assert abs(table[24] - 2 * table[12]) <= 1


@pytest.mark.parametrize("a4,low", [(440.0, 0), (432.0, 12), (443.5, 24)])
def test_fit_finds_pitch_and_first_row(a4, low):
    found = fit(tet(a4, PAL, low, 96 - low), PAL)
    assert found.low == low
    assert abs(found.a4 - a4) < 0.01
    assert np.abs(found.residual).max() <= 1


def test_fit_keeps_what_the_temperament_does_not_give():
    table = tet(440, PAL, 0, 96)
    table[40] += 9
    found = fit(table, PAL)
    assert found.residual[40] == 9
    assert np.count_nonzero(np.abs(found.residual) > 1) == 1


def test_other_divisions_of_the_octave():
    table = tet(440, PAL, 60, 40, edo=19)
    assert abs(table[19] - 2 * table[0]) <= 1
    assert fit(table, PAL, edo=19).low == 60


def test_fit_refuses_a_table_with_a_rest():
    with pytest.raises(ValueError):
        fit([0, 100, 106], PAL)
