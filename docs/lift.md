# From a lift

deity-informant reads a lifted player as an endless loop and says what one call does to each
byte of state (`info["state_moves"]`, `deity_informant.cgen.reader.Lift`; its
[cgen](https://github.com/anarkiwi/deity-informant/blob/main/docs/cgen.md) document, *What a
call does to its state*). Each thing it gives is one of the three components or a fact about
one.

| deity-informant | here |
| --- | --- |
| a state byte, a word of two | a cell, `:16` for a word |
| a field over the state's copies, an array a voice indexes | a cell with lanes |
| `steps`, `rates`, `flips`, `sets`, `loads`, `reads` and the `role` | the same of `Machine.moves`, read from the rules |
| `regs`: the registers a byte reaches | the address of the cell stored from it |
| `after`: the constants that may follow a constant | the rules whose conditions test the cell |
| `by`, `source`: what an amount or a loaded value is computed from | the cells and tables of the stored expression |
| a table, a row's fields, a stream a pointer reads | a table, its fields, a table read at a cursor |
| a table of pointers to streams | a table whose rows are stored to cursors, the streams one table |

## What a lift does not say

A machine needs four facts the view leaves in the C:

1. **The condition of a move.** `steps` holds constants added always and on a condition alike,
   and `tests` only that a comparison decides one. A rule needs the cell and the value tested.
2. **The order of moves in a call.** The view is a call's net effect. Rules fire in order, and
   the registers are written in it.
3. **The lane.** A byte of each voice is a row of its own, and an array stored at an index one
   row without the index. A cell with lanes needs the voices' bytes joined and the index named.
4. **What a read through a pointer loads.** `source` is empty for it, so a row's byte that
   becomes a note's length, an instrument or another cursor's start is not connected to the
   cursor it was read at.

The first three are a matter of reading the C beside the view. The fourth is the edge between
one machine and the next, and wants the view to name the stream a loaded value was read from.

## The shape wanted

For the first and the fourth, as what the code tests and reads, uninterpreted:

- A move (a constant of `steps`, `sets` or `flips`, a sign of `rates`, a load) carries the
  conditions it happens under, each a list of terms that all hold: `(place, comparison,
  constant)`, the place a state byte's address, or a stream and the cursor it is read at, the
  comparison one of `==`, `!=`, `<`, `>=` on the unsigned byte, or a mask with the bits tested.
  A move made on every call has one empty list. Each list is a rule's condition.
- A value loaded through a pointer carries its stream, as the addresses its pointer is loaded
  from, and the address of the cell added as the position, with the constant added to it. Each
  is a table read at a cursor.
