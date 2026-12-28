"""A GoatTracker 2 song printed as its tracker holds it, each part beside the table of the
machine of its packed tune that holds it.

The song is read by pygoattracker; the tables of the machine are named as
`goattracker_roundtrip` names them, by where their rows go as the machine runs."""

import argparse
import json
from pathlib import Path

from pygoattracker import read_sng
from pygoattracker.constants import FIRSTNOTE, KEYOFF, KEYON, LASTNOTE, REST
from pygoattracker.model import PlayPattern, Repeat

from goattracker_roundtrip import PAIRS, Roles, joined, views_of
from unitracker_sm import Machine
from unitracker_sm.flows import flows

NOTES = ("C-", "C#", "D-", "D#", "E-", "F-", "F#", "G-", "G#", "A-", "A#", "B-")
MARKS = {REST: "...", KEYOFF: "---", KEYON: "+++"}
#: The fields of an instrument, by the role of the machine's table for each.
FIELDS = {
    "ad": "attack_decay",
    "sr": "sustain_release",
    "wave": "wave_ptr",
    "pulse": "pulse_ptr",
    "filt": "filter_ptr",
    "vib": "vibrato_param",
    "vibdelay": "vibrato_delay",
    "gate": "gateoff_timer",
    "first": "first_wave",
}
#: The tables of a song that come in twos, by the roles of their sides.
TWOS = dict(zip(("wavetable", "pulsetable", "filtertable", "speedtable"), PAIRS))
WIDE = 16


def hexed(values):
    """Numbers as hex bytes."""
    return " ".join(f"{value:02X}" for value in values)


def note(value):
    """A note of a pattern row as a tracker shows it."""
    octave, name = divmod(value - FIRSTNOTE, len(NOTES))
    return f"{NOTES[name]}{octave}" if FIRSTNOTE <= value <= LASTNOTE else MARKS.get(value, f"{value:02X}?")


def entry(step):
    """An entry of an orderlist as a tracker shows it."""
    if isinstance(step, PlayPattern):
        return f"{step.num:02X}"
    return f"R{step.count}" if isinstance(step, Repeat) else f"T{step.semitones:+d}"


def mine(roles, role):
    """The line of the machine's table for a role: its name and its rows."""
    return f"    machine {roles.named[role]}: {hexed(roles.rows(role))}"


def tables(song, roles):
    """The lines of a song's instruments and tables."""
    out = ["instruments"]
    for role, field in FIELDS.items():
        out.append(f"  {role:9}{hexed(getattr(ins, field) for ins in song.instruments)}")
        out += [mine(roles, role)] if roles else []
    for name, sides in TWOS.items():
        out += ["", name]
        for side, role in zip(("left", "right"), sides):
            out.append(f"  {side:9}{hexed(getattr(getattr(song, name), side))}")
            out += [mine(roles, role)] if roles else []
    return out


def printed(song, roles):
    """The lines of a song, the machine's table under each part where ``roles`` are given."""
    out = tables(song, roles) + ["", "orderlists"]
    memory, (orders, patterns) = roles.streams() if roles else (b"", ((), ()))
    for at, channel in enumerate(song.subtunes[0].channels):
        out.append(f"  voice {at + 1}  {' '.join(map(entry, channel.entries))}  restart {channel.restart}")
        if roles:
            end = memory.index(0xFF, orders[at]) + 2
            out.append(f"    machine {roles.named['orders']}@{orders[at]:04X}: {hexed(memory[orders[at]:end])}")
    ends = sorted(patterns)[1:] + [min(patterns, default=0) + len(roles.machine.tables[roles.pool][1])] if roles else []
    for at, pattern in enumerate(song.patterns):
        out += ["", f"pattern {at:02X}"]
        rows = (f"{note(r.note)} {r.instrument:02X} {r.command:X}{r.data:02X}" for r in pattern.rows)
        out += [f"  {turn:02X}  {row}" for turn, row in enumerate(rows)]
        if roles and at < len(patterns):
            packed = memory[patterns[at] : ends[sorted(patterns).index(patterns[at])]]
            out.append(f"    machine {roles.named['patterns']}@{patterns[at]:04X}: {hexed(packed)}")
    return "\n".join(out) + "\n"


def main(argv=None):
    """Print a song, and beside it the machine's tables where a machine is given."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("song", type=Path, help="a .sng")
    parser.add_argument("--machine", type=Path, help="the machine of the song's packed tune, to print beside it")
    parser.add_argument("--lift", type=Path, help="the lift, whose header says which tables share bytes")
    parser.add_argument("--run", type=int, default=3000, metavar="FRAMES", help="how long the machine is run")
    args = parser.parse_args(argv)
    roles = None
    if args.machine:
        text, data = args.machine.read_text(), json.loads(args.machine.with_suffix(".json").read_text())
        bound, same = joined(data, views_of(Machine(text, data), args.lift))
        roles = Roles(flows(text, bound, same, args.run))
    print(printed(read_sng(args.song), roles), end="")


if __name__ == "__main__":
    main()
