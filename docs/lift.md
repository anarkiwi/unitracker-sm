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

For the first and the fourth, as what the code tests and reads, uninterpreted: a key `moves` on
each row of `cells`, `words` and `elements`, a list of what a call may do to it.

```json
[{"step": -1, "pc": 4130, "when": [[]]},
 {"set": 5, "pc": 4141, "when": [[[{"cell": 4242}, "in", 129, 0], {"of": [4243]}]]},
 {"load": {"streams": [{"pointer": [251, 252], "from": [6716, 6736], "at": 4245, "plus": 1}]},
  "pc": 4160,
  "when": [[[{"stream": [251, 252], "from": [6716, 6736], "at": 4245, "plus": 0}, "in", 0, 254]]]}]
```

- A move is one of `step` or `set` or `flip` with its constant, `rate` with its sign, or `load`
  with what is loaded.
- `when` lists alternatives, each a list of terms that all hold: `[[]]` is every call. Each
  alternative is a rule's condition.
- A term is `[place, "in", lo, hi]`, the byte one of `lo` to `hi` counting up and round from
  255 to 0, so that a byte stepped and tested for its sign is one term; `[place, "&", mask,
  value]` for the bits tested; or `[place, comparison, place]` where two bytes are compared, as a
  tick with a speed. A test that cannot be named is a term `{"of": [addresses]}`, the bytes it
  is computed from, or `null` where those are not known either; an alternative with neither is
  whole.
- A move carries `pc`, the address of the store it is, which orders the moves of a call.
- A place is `{"cell": address}`, `{"element": base}` (an array read at the voice's index) or a
  stream. Its value is the one the call found on entry: a counter stepped and then tested is a
  test of what it held, and a stream read after its cursor stepped is read at `plus` more.
- A stream is `pointer`, the addresses of the pointer's two bytes, `from`, the addresses of the
  cells and tables those bytes were loaded from at that read, `at`, the cell added as the
  position (or `null`), and `plus`, the constant added to it. `from` is what tells streams
  apart, since a player reads its order, its pattern and its instrument through one pointer.
  Each is a table read at a cursor.
