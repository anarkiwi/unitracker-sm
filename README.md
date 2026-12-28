# unitracker-sm

Recovers the event-driven state machine of a tracker player from the C that
[deity-informant](https://github.com/anarkiwi/deity-informant) lifts it to, as one
representation every player shares: tables, cells and rules.

## Install

    pip install -e ".[dev]"

## Use

```python
from unitracker_sm import Machine, fit

machine = Machine(open("examples/tracker.usm").read(), {"order": ..., "grid": ..., "prog": ...})
writes = machine.run(3000)      # rows of frame, address, value
machine.moves()                 # what the rules do to each cell, and its role
fit(table, clock=985248)        # a pitch table's reference pitch, first row and residue
```

To read a lift as a machine and hold it to its C:

    python -m unitracker_sm.lift CASE -o player.usm --check 3000

## Docs

- [The representation](docs/model.md): its three components, their meaning, and how the
  parts of a tracker are written with them.
- [From a lift](docs/lift.md): how the C of a lift becomes a machine, how the machine is
  shrunk, and how it is held to the C.
- [The players worked on](docs/corpus.md): how the most complex players of the lift
  archive are chosen, and the list.
- [Measuring a machine](docs/measure.md): its size, control, kept state and repeats,
  beside the C: `python -m unitracker_sm.measure MACHINE.usm --c CASE`.

- [A song there and back](docs/roundtrip.md): where the rows of a machine's tables go
  (`python -m unitracker_sm.flows`), and a GoatTracker 2 song read back out of its machine.

## Tests

    black --check . && pylint unitracker_sm tests
    pytest -n auto --dist=worksteal --cov=unitracker_sm --cov-fail-under=85
