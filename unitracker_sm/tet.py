"""Pitch tables as equal temperament: a reference pitch, a clock and a first row."""

from typing import NamedTuple

import numpy as np

#: The row an equal temperament of 12 names A4, and its pitch where none is given.
A4_ROW, A4_HZ = 69, 440.0
#: The bits of the oscillator's phase: a register value is a frequency times 2**24 / clock.
PHASE_BITS = 24


class Fit(NamedTuple):
    """The temperament nearest a table: ``tet(a4, clock, low, len(residual), edo) + residual``."""

    a4: float
    low: int
    residual: np.ndarray


def tet(a4, clock, low, count, edo=12):
    """The register values of ``count`` rows from row ``low``, ``edo`` rows an octave."""
    rows = np.arange(int(low), int(low) + int(count))
    hertz = a4 * 2.0 ** ((rows - A4_ROW) / edo)
    return np.rint(hertz * 2**PHASE_BITS / clock).astype(np.int64)


def fit(values, clock, edo=12):
    """The reference pitch and first row of register ``values`` one row apart.

    A value is rounded to an integer, so its logarithm is known to within a share of itself:
    the offset of the logarithms is the mean weighted by the squares of the values."""
    values = np.asarray(values, dtype=np.int64)
    if values.size == 0 or values.min() <= 0:
        raise ValueError("a pitch table holds positive values")
    weight = values.astype(np.float64) ** 2
    octaves = np.log2(values) - np.arange(values.size) / edo
    first = 2.0 ** np.average(octaves, weights=weight) * clock / 2**PHASE_BITS
    exact = A4_ROW + edo * np.log2(first / A4_HZ)
    low = int(np.rint(exact))
    a4 = float(A4_HZ * 2.0 ** ((exact - low) / edo))
    return Fit(a4, low, values - tet(a4, clock, low, values.size, edo))
