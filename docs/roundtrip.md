# A song there and back

Whether the representation keeps what a tracker's song is can be asked of a tracker library:
pack a song, lift the packed tune, read the lift as a machine, read the song back out of
the machine, and let the library compare. `tools/goattracker_roundtrip.py` does the way back
for GoatTracker 2 with [pygoattracker](https://github.com/anarkiwi/pygoattracker)
(`pip install -e ".[goattracker]"`).

    python tools/goattracker_roundtrip.py MACHINE.usm SONG.sng FRAMES -o BACK.sng --lift CASE

`SONG.sng` is the song the tune was packed from (`pygoattracker.pack_song`), `MACHINE.usm`
the machine of the tune's lift. The command fails unless pygoattracker's player plays
`BACK.sng` as it plays `SONG.sng` over `FRAMES`, and the machine leaves the registers that
player leaves after each call from the third on (leaving out the four bits of
pulse width's high byte the chip does not have).

## Where the rows go

`unitracker_sm.flows` runs a machine and notes for every value the rows of tables it came
from, through cells and arithmetic:

    python -m unitracker_sm.flows MACHINE.usm FRAMES

| Noted | Of a table's rows |
| --- | --- |
| `reg` | the registers their values were stored to |
| `index` | the tables and cells their values were used in an index of |
| `test` | the triggers whose rules tested them |
| `reads` | the rows read, by the tables the index came from and what the index adds to them |

## Naming the tables

The tool names the tables of a GoatTracker 2 song from those notes alone, whatever they are
called in the lift:

| Table | Known by |
| --- | --- |
| attack/decay, sustain/release columns | rows reach only those registers |
| wavetable, and an instrument's first wave | rows reach the control register; the wavetable is indexed by another table |
| note table | indexed with the wavetable, and indexes itself |
| pulse, filter tables | rows reach only pulse width, only the filter's registers |
| frequency, speed tables | rows reach frequency; the note table indexes the frequency table |
| pointer columns of the instruments | rows index the tables above |
| song table | rows index one table and nothing indexes them |
| orderlists | the table the song table indexes |
| pattern pointers, patterns | the tables only the orderlists index, and the table those index |

A lift may name the same bytes by more than one view, a table and the same table from its
second row; they are separate tables of the machine. With `--lift` the header says which
tables share bytes, and their rows are noted as rows of the first.

Tables that go the same way are told apart by their order in the text: the left and right
of a pair, the low and high bytes of a pointer, vibrato delay and gate timer. A table's first
row is the one its least pointer reads. Where the classes of instruments begin (`--nohr`,
`--legato`) is a constant of the player and is given.

Rows the tune never reaches are not in a lift, so they are not in the song read back; nor are
names, which a packed tune does not hold.
