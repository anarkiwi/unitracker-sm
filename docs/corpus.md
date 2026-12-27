# The players worked on

[corpus/players.json](../corpus/players.json) lists the players a representation is tried
against: the most complex machines of a gravity-inversion run of lifts, one lift a player.

    python -m unitracker_sm.corpus RUN STACK CATALOG -o corpus/players.json

`RUN` holds `results.sqlite` and `lifts/STACK/CASE`, and `CATALOG` names each case's path and
family. The run is read and never written.

## Choice

1. **Lifts that are evidence.** Only a lift whose replay wrote what the original did is taken.
   One with no view of its state (`no view`: a lift of an interrupt) or an empty one
   (`empty view`) has nothing to measure and is counted, not chosen.
2. **Measures.** Each counts one thing a machine of the lift must hold, so a player is complex
   by what the representation has to carry and not by the size of its code:

   | Measure | Counts | Component |
   | --- | --- | --- |
   | `cursors`, `counters`, `movers`, `held` | state by the role deity-informant gives it (`movers` an accumulator or sweep, `held` a flag or latch), a voice's bytes once and a word once | cells |
   | `streams` | sets of targets its pointers read | tables read at a cursor |
   | `rules` | decisions of the C, lizard's cyclomatic complexity less one a function | rules |
   | `patches` | bytes of its own code it stores | rules chosen by a stored value |

3. **One lift a player.** A family's lift is the one of the highest mean rank over the
   measures among all lifts, since a player's songs share its machine.
4. **Fronts.** A player is on front 0 where no other has as much of every measure and more of
   one, on front 1 where only players of front 0 have, and so on (`--fronts` keeps more than
   the first). No measure is weighed against another.

Each row has the case's key in the run, the family, the path in HVSC, the front and the
measures. It holds no byte of a tune.

## What the measures show of the view

A player that reads streams and has no cursor is one whose positions are pointers, which the
state view names latches: the value a pointer loads has no source in it
([from a lift](lift.md)). Such a player is under-counted in `cursors` and over-counted in
`held`, and its streams are the measure to go by.
