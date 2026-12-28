# From a lift

A deity-informant lift is a C program, `lift.c`, over the memory its header `lift.h` names.
`unitracker_sm.lift` reads that program as a machine and holds the machine to the program.

    python -m unitracker_sm.lift CASE -o player.usm --check FRAMES

`CASE` is the directory of the lift. The text of the machine is written to `player.usm` and the
bytes it is bound to, which are the tune's, to `player.json` beside it. With `--check` the
machine's device writes over so many frames are compared with those of the compiled C, in
value and in order; the command fails where they differ.

Nothing here parses or runs C itself. The C is read by
[wayward-eagle](https://github.com/anarkiwi/wayward-eagle)'s C layer (`wayward_eagle.c.load`:
clang's tree as pycparser's `c_ast`), and the compiled C is built with deity-informant's
own harness, `cgen/harness.c`, which records its device writes.

## Memory

The header names every piece of memory the C may reach as a view with a length. Before the C
is read each view is declared an array of that length in place of the header's pointer into
its storage, so clang's tree says through which view every access goes, and the machine's
table or cell has the view's name and no more rows than the lifter proved. An access that
goes through no view has no bound, and the lift is refused. A row outside a table or cell is
an error when the machine runs.

## What becomes what

| In the C | In the machine |
| --- | --- |
| a view of the header the C only reads, a constant array | a table of the view's length, bound to its bytes |
| a view the C stores through, a variable | a cell, a lane a byte, bound to its bytes |
| views that share bytes with one stored through | one cell, named as the first of them |
| a pointer the C moves from a view (a row accessor) | an index into the view's table or cell |
| a table of pointers | a table of offsets, the view chosen by the row |
| memory reached through no view | nothing: the lift is refused (`Unbounded`) |
| a local variable, a parameter, a returned value | a cell |
| the first parameter a function never stores to | the lane the function's trigger is raised in |
| another such parameter of a function called at one place | what is passed there, where that is a number or a variable that fits it |
| a device register | a lane of the cell `io`, its address the lane |
| a function | a trigger of its name |
| a call | the cells of the parameters stored, then the trigger raised |
| `if`, `&&`, `||`, `?:` | a trigger with a rule for each side that does anything |
| `&&`, `||` whose sides store nothing and whose second reads no memory | `&`, `|` of the two sides as 0 or 1 |
| `switch` | a trigger with a rule a case, each raising the case's trigger |
| a loop | a trigger whose rule ends by raising it |
| a loop that only counts a variable through known numbers | a trigger of its body, raised once in the lane of each number, the variable the lane |
| control left only at its end | its trigger raised where it stands, what follows after it in the same rule |
| `break`, `continue`, `goto`, a label, and control one of them leaves | a raise of the trigger what follows is under |
| `return` | a rule that raises nothing more |
| the start of the tune, a call of its play routine | `init`, `frame` |

A rule that is the only one of its trigger and raised at one place is written at that place,
so a trigger is left only where control divides or comes together.

## Shrinking

The text is then shrunk by `unitracker_sm.shrink`, which works on any machine and keeps what
it does:

- a trigger whose last rule has no condition and only raises a trigger raised nowhere else
  takes that trigger's rules, so a chain of `else if` is the rules of one trigger;
- a trigger whose one rule only raises another is that other;
- a value stored to a cell that only the next effect reads, once, is written where it is
  read, narrowed to the cell's bits unless it is known to fit;
- a condition that reads nothing is what it comes to, and the rules after a rule with no
  condition go;
- rules of a trigger that follow one another with the same effects are one rule, as the cases
  of a `switch` that share a body are;
- a last rule with no effect goes, and a trigger left with no rule goes with its raises;
- the rules of a trigger nothing raises go;
- a value stored to a cell at one place is written where it is read, if every read is later
  in that rule or under the triggers raised there, nothing else raises those, and nothing the
  value is of is stored there; a value read more than once only where it is a number or one
  reference;
- a cell nothing reads goes, with the stores to it.

A loop only counts where its variable starts at a number, is stepped by one statement and
tested against numbers, nothing else in the function stores to it or reads it, and control
leaves its body only at the end; inside another such loop it stays a loop
(`unitracker_sm.counted`). The voices of a player are such a
loop, so a frame's rule raises the voice's trigger in lane 0, 1 and 2.

`--check` holds the shrunk machine to the C.

## Arithmetic

C computes in `int` and narrows on a store: so does a rule, whose cell has the width of the
C type. A cast is a mask, and a signed cast the mask with its sign carried. An index outside
its table or cell is an error of the machine, as it is undefined in the C.

## What the state view is for

deity-informant also says, in `info["state_moves"]`, what role each state byte has: cursor,
counter, accumulator, sweep, flag or latch. The machine does not need it to run. It is the
other side of a check: `Machine.moves` gives the same roles from the rules
([the representation](model.md)), and [the players worked on](corpus.md) are chosen by it.
