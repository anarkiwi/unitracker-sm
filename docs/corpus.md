# The players worked on

[corpus/players.json](../corpus/players.json) lists the players a representation is tried
against: the most complex machines of gravity-inversion's lift archive, one lift a player.

    python -m unitracker_sm.corpus ROOT RESULTS -o corpus/players.json --fronts 2

`ROOT` is the directory the archive's keys are under and `RESULTS` its `results.sqlite`. The
archive is read and never written.

## Choice

1. **Lifts that are evidence.** Only a lift whose replay wrote what the original did
   (`replay.outcome` `ok`) is taken, and of those only one with memory evidence
   (`lift.memory.json`): `unmeasured` counts the rest.
2. **Measures.** Each counts one thing a machine of the lift must hold, so a player is complex
   by what the representation has to carry and not by the size of its code:

   | Measure | Counts | Component |
   | --- | --- | --- |
   | `cells` | sets of addresses one site reaches that the player both stores and loads, a voice's bytes one set | cells |
   | `streams` | sets of targets its pointers read | tables read at a cursor |
   | `tables` | pairs of byte tables read as words | tables |
   | `rules` | decisions of the C, lizard's cyclomatic complexity less one a function | rules |
   | `patches` | bytes of its own code it stores | rules chosen by a stored value |

3. **One lift a player.** A family's lift is the one of the highest mean rank over the
   measures among all lifts, since a player's songs share its machine.
4. **Fronts.** A player is on front 0 where no other has as much of every measure and more of
   one, on front 1 where only players of front 0 have, and so on. No measure is weighed against
   another. The list keeps the first two fronts.

Each row has the case's key in the archive, the family, the path in HVSC, whether the lift is of
an interrupt, the front and the measures. It holds no byte of a tune.

The archive was lifted by an earlier deity-informant than the one that says what a call does
to its state, so a player chosen here is lifted again before its machine is read.
