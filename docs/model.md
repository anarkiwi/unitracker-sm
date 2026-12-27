# The representation

A player is three kinds of thing. Nothing else is declared, and no part of a tracker has a
component of its own.

| Component | What it is | Text |
| --- | --- | --- |
| table | rows of numbers that never change: song data, or numbers a formula gives | `table grid(note hold prog)` |
| cell | a number that is kept, one a lane where it has lanes, written to a register where it has an address | `cell freq[3]:16`, `cell ctrl[3] @ 0xD404 + 7 * v` |
| rule | what a trigger does where a condition holds: stores to cells, and triggers raised | `on row if left == 0: !read` |

A trigger is a name. `init` is raised once and `frame` once a call of the player; every other
trigger is raised by a rule (`!read`), in the rule's lane or in the one given (`!row[2]`).

## Meaning

- Raising a trigger fires the first of its rules, in the order written, whose condition holds,
  and no other; where none holds nothing happens. A rule's effects happen in order, and a
  trigger raised among them has run before the next effect. A rule may have no effect. Raising
  a trigger that has no rule is an error.
- A store keeps the low bits of its value, 8 unless the cell says (`:16`). A store to a cell
  with an address is a write of that register at that moment, so the order of a player's writes
  is the order of its effects.
- `v` is the lane a rule runs in. A cell with lanes means its own lane's value, or the lane
  asked for (`left[0]`); a lane it does not have is an error.
- `t[i]` is row `i` of a table, `t[i].f` its field `f`. A row outside the table is an error:
  the tables are the whole of what a machine may read.
- An expression is numbers, cells, table rows and the operators of C on integers.
- A trigger that raises itself is a loop. One that fires more rules in a frame than the rules
  times the rows of the tables is an error, since a rule that reads moves on by a row at most.

A machine's text has no song in it: a table without numbers is bound when the machine is made,
and so is what a cell starts as where the song gives it, so two songs of one player share one
text.

## Trackers

Each part of a tracker is a way of using the three, shown by
[examples/tracker.usm](../examples/tracker.usm), a whole player in twelve rules.

| Part | Written as |
| --- | --- |
| pitch | a table a formula gives: `tet(a4, clock, low, count)` is equal temperament in the register's units, row 69 the reference pitch. `fit` finds the three numbers of a player's own table and what the formula does not account for |
| grid, pattern | a table read at a cell that a rule moves on (a cursor) |
| tempo | a cell counted down each frame, whose rule at zero raises the grid's trigger |
| a note's length | a cell counted down each row, whose rule at zero raises the read |
| order list, permutation | a table whose row is stored to the grid's cursor |
| transposition | a cell added to the note where the pitch table is read |
| instrument | a row whose fields are stored to cells, among them a program's cursor |
| program (wave, pulse, filter table) | a table whose rows a cursor moves through once a frame, each naming the next: a loop is a row that names an earlier one |
| retrigger | a store to a program's cursor, or its trigger raised |
| slide, portamento | a cell given itself and a rate |
| vibrato, pulse sweep | the same, the rate's sign chosen by a cell a count flips |
| arpeggio | a program whose rows are added to the note |
| command, effect | a rule a condition on the row picks: the rules of one trigger are the cases |
| rows of several bytes | a rule that reads a byte, moves on and raises its own trigger |
| a state and its transitions | a cell of constants, and the rules whose conditions test it |
| voice | a lane |

The file lists rules by trigger from `frame` down, so it reads as a tracker does: what a frame
raises, what the tempo raises, what a row raises.

## What a cell is

A cell has no declared kind. `Machine.moves` reads the rules for the constants added to a cell
(`steps`), the signs of other amounts added (`rates`), the constants exclusive-ored (`flips`)
and stored (`sets`), whether anything else is stored (`loads`) and whether a table is read at
it (`reads`), and names it as deity-informant does a byte of state:

| role | rules |
| --- | --- |
| `cursor` | constants added, and a table read at it |
| `counter` | constants added |
| `accumulator` | another amount added, one way |
| `sweep` | another amount added, both ways |
| `flag` | a constant exclusive-ored |
| `latch` | stored only |

So a recovered machine is checked against a lift cell by cell: [from a lift](lift.md).
