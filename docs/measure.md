# Measuring a machine

`unitracker_sm.measure` says how large a machine is, how much of it is the player's, and how
it stands beside the C it was read from.

    python -m unitracker_sm.measure MACHINE.usm... [--c CASE]... [--run FRAMES] [--json]

Each `MACHINE` is a column of the table printed, a measure a line. `--c` names the lift a
machine is of, in the order of the machines, and adds the measures of its C, the lifter's view
of its state and the ratios. `--run` holds what is said to be kept to a run of so many frames,
with the data in `MACHINE.json` beside the text; the command fails where a cell said to pass is
read before it is stored. Nothing is weighed or thresholded: every measure is a count of
something in the text.

## Size

| Measure | Counts | Why |
| --- | --- | --- |
| `tables`, `cells`, `triggers`, `rules` | the components written, and the names rules are under | what a reader has to hold |
| `effects` | stores and raises | the work the rules do |
| `terms` | the numbers, references and operators of the rules | the size of the arithmetic, whatever the number of rules it is cut into |

## Control

The rules are read as they fire: a rule after one of its trigger that has no condition never
does. The triggers are a graph, an edge a raise.

| Measure | Counts | Why |
| --- | --- | --- |
| `conditions` | rules with a condition | the decisions of the machine, as cyclomatic complexity less one a function is of C |
| `settled` | conditions with no reference in them | a decision that is not one |
| `unreachable` | rules that never fire: after a rule without a condition, or of a trigger neither `init` nor `frame` reaches | text that does nothing |
| `empty` | rules with no effect | a rule that is only the other side of a test |
| `errors` | rules that only raise a trigger with no rule | a check of the lift and not a step of the player |
| `again` | rules with the effects of the rule before them in their trigger | cases that are one case with a wider condition |
| `verdict` | rules that only store to a verdict (below) | a test cut into rules for the order C evaluates it in |
| `widest` | the most rules of one trigger | the largest choice |
| `single` | triggers raised at one place | a trigger that is a nested test, not an event several things raise |
| `fan` | the most triggers one trigger raises | |
| `depth` | the longest chain of raises, a loop taken as one | how far a frame is from what it does |
| `loops` | sets of triggers that raise one another, or one itself | |

## State

A number of a cell is `(cell, index)`: an index written with numbers and the lane alone names
it; one read from a cell or a table may be any number of the cell. A number is **kept** where
some path from `frame` reads it before storing it, so its value is from an earlier frame. This
is worked over the graph of triggers: what a trigger needs and what it stores whichever rule
fires, to a fixed point for loops. A trigger raised in a lane given does not store the raiser's
own-lane numbers. It errs one way: a number is said to be kept where the paths that read it
are not the ones that skip its store, so `kept` is at most too large and `passing` at most too
small. Registers are left out.

| Measure | Counts | Why |
| --- | --- | --- |
| `kept` | numbers kept | the state of the player, as the lifter counts bytes of state |
| `laned` | of them, those whose index is made of the lane | state that is a voice's, written once for all voices |
| `indexed` | of them, those reached at an index that is read | state in an array, or a voice that is not a lane |
| `kept cells` | cells with a number kept | |
| `passing` | cells with none: every read in a frame follows a store in it | names of values in passing, not state |
| `verdicts` | passing cells only ever given 0, 1, a comparison or a negation | a condition held in a cell |

## Repeats

Structure is compared by hashing trees, never by likeness. A rule **renamed** is its tree with
each name but the lane's as the count of names before it; **renumbered** has every number as
one too. Triggers are of one kind where their rules are the same so and raise triggers of one
kind: the kinds are refined from one until none divides, so a whole routine written again is
found with everything under it.

| Measure | Counts | Why |
| --- | --- | --- |
| `rules renamed`, `rules renumbered` | rules beyond the first of each structure | an idiom written again for another cell, or another offset |
| `triggers renamed`, `triggers renumbered` | rules of triggers beyond the first of each kind | what one trigger with a parameter would do |
| `operators`, `operators again` | operator nodes, and those beyond the first over the same operands | arithmetic written out again |

## Beside the C

| Measure | Counts |
| --- | --- |
| `c: functions`, `lines`, `decisions` | lizard's functions, their lines of code, and cyclomatic complexity less one a function |
| `c: locals`, `statements`, `terms` | in clang's tree of the functions: variables and parameters declared; stores, calls and initialisations; numbers, references and operators |
| `view: state`, ... | the lifter's count of state bytes by role and their sum, and the other [measures of a lift](corpus.md) |
| `over: ...` | a measure of the machine over the one it answers to: rules and conditions a decision, triggers a function, effects a statement, terms a term, passing cells a local, cells and kept numbers a byte of state |

A ratio near one says the machine has what the C has; `cells per state` far above
`kept per state` says the cells are not the state.
