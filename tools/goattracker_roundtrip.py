"""A GoatTracker 2 song read back out of the machine of its packed tune.

The tables of the machine are named by where their rows go as it runs (`unitracker_sm.flows`):
the registers their values reach and the tables they index. Tables that go the same way are
told apart by their order in the text. pygoattracker decodes the song from their rows, and
its player is the judge: the song read back must play as the one that was packed, and the
machine must set the registers that player sets."""

import argparse
import json
from pathlib import Path

from pygoattracker import build_sng, iter_frames, read_sng
from pygoattracker.model import Subtune
from pygoattracker.packed import PackedLayout, PlayerBuild, decode, packed_orderlist
from pygoattracker.sid import WAVE_NEW, WAVE_NONE

from unitracker_sm import Machine
from unitracker_sm.flows import flows
from unitracker_sm.lift import header as header_of

SID, VOICES, VOICE = 0xD400, 3, 7
#: The registers of a voice by what they set, those of the filter, and pulse width's high byte.
FREQ, PULSE, CTRL, AD, SR = {0, 1}, {2, 3}, {4}, {5}, {6}
FILTER, PULSE_HI = {0xD415, 0xD416, 0xD417, 0xD418}, 3
#: The instrument columns as pygoattracker names them, and where the decoded song is laid out.
COLUMNS = ("ad", "sr", "wave", "pulse", "filt", "vib", "vibdelay", "gate", "first")
BASE = 0x4000
#: The tables that come in twos, in the order pygoattracker reads them, and those read from row 0.
PAIRS = (("wavel", "waver"), ("pulsel", "pulser"), ("filtl", "filtr"), ("speedl", "speedr"), ("freqlo", "freqhi"))
WHOLE = {"speedl", "speedr", "freqlo", "freqhi"}


class Roles:
    """The tables of a traced machine by what they are of a GoatTracker 2 song."""

    def __init__(self, machine):
        self.machine, self.tables = machine, [t for t in machine.tables if t not in machine.same]
        named = dict(
            zip(("songlo", "songhi"), (t for t in self.tables if len(self.into(t)) == 1 > len(self.through(t))))
        )
        (named["orders"],) = self.into(named["songlo"])
        named["patlo"], named["pathi"] = (t for t in self.tables if self.through(t) == {named["orders"]})
        (named["patterns"],) = self.into(named["patlo"])
        self.pool = named["patterns"]
        pitch = [t for t in self.tables if self.reg(t) and self.reg(t) <= FREQ]
        ctrl = [t for t in self.tables if self.reg(t) == CTRL and t != self.pool]
        named["ad"] = self.one(t for t in self.tables if self.reg(t) == AD)
        named["sr"] = self.one(t for t in self.tables if self.reg(t) == SR)
        named["wavel"] = self.one(t for t in ctrl if self.through(t) - {t, self.pool})
        named["first"] = self.one(t for t in ctrl if t != named["wavel"])
        named["waver"] = self.one(t for t in self.through(named["wavel"]) if t in self.into(t))
        named["wave"] = self.one(self.through(named["wavel"]) - {named["waver"], named["wavel"]})
        named["pulsel"], named["pulser"] = (t for t in self.tables if self.reg(t) and self.reg(t) <= PULSE)
        named["filtl"], named["filtr"] = (t for t in self.tables if self.reg(t) and self.reg(t) <= FILTER)
        named["freqlo"], named["freqhi"] = (t for t in pitch if named["waver"] in self.through(t))
        named["speedl"], named["speedr"] = (t for t in pitch if named["waver"] not in self.through(t))
        for column, left in (("pulse", "pulsel"), ("filt", "filtl"), ("vib", "speedl")):
            named[column] = self.one(t for t in self.through(named[left]) if not self.reg(t) and t != self.pool)
        rest = (t for t in self.tables if self.pool in self.through(t) and t not in named.values())
        named["vibdelay"], named["gate"] = rest
        self.named = named

    @staticmethod
    def one(found):
        """The only one of ``found``."""
        (only,) = found
        return only

    def reg(self, table):
        """The registers the rows of a table reach, a voice's as its own."""
        found = self.machine.found.get("reg", {}).get(table, {})
        return {(at - SID) % VOICE if at < SID + VOICES * VOICE else at for at in found}

    def into(self, table):
        """The tables the rows of a table index."""
        return set(self.machine.found.get("index", {}).get(table, {})) & set(self.tables)

    def through(self, table):
        """The tables whose rows index a table."""
        return {other for other in self.tables if table in self.into(other)}

    def rows(self, role):
        """The rows of a role: from the one its first pointer reads, or all of a table that
        is read from its start."""
        table = self.named[role]
        first = 0 if role in WHOLE else min(b for reads in self.machine.reads[table].values() for b in reads) + 1
        return bytes(self.machine.tables[table][1][first:, 0].tolist())

    def lay(self, memory, at, roles):
        """Put the rows of ``roles`` in ``memory`` from ``at``, one after another, each as
        long as the longest; that length."""
        rows = [self.rows(role) for role in roles]
        size = max(map(len, rows))
        for turn, part in enumerate(rows):
            memory[at + turn * size : at + turn * size + len(part)] = part
        return size

    def streams(self):
        """``(memory, orderlists, patterns)``: the orderlists and the patterns at the addresses
        their pointers hold, with where each starts."""
        memory, starts = bytearray(1 << 16), []
        for rows, *pointers in (("orders", "songlo", "songhi"), ("patterns", "patlo", "pathi")):
            lists = [self.named[role] for role in pointers]
            reads = self.machine.reads[self.named[rows]].items()
            base = -min(b for made, found in reads if made & set(lists) for b in found)
            part = bytes(self.machine.tables[self.named[rows]][1][:, 0].tolist())
            memory[base : base + len(part)] = part
            low, high = (self.machine.tables[t][1][:, 0].tolist() for t in lists)
            starts.append([h << 8 | l for l, h in zip(low, high)])
        return memory, starts


def decoded(machine, build, header):
    """The song of a traced machine, as pygoattracker decodes it."""
    roles = Roles(machine)
    memory, (orders, patterns) = roles.streams()
    at, size = {"ins": BASE}, {"ins": roles.lay(memory, BASE, COLUMNS)}
    end = BASE + len(COLUMNS) * size["ins"]
    for left, right in PAIRS:
        at[left], size[left] = end, roles.lay(memory, end, (left, right))
        end += 2 * size[left]
    layout = PackedLayout(
        freq_addr=at["freqlo"], firstnote=0, notes=size["freqlo"], songtbl=0, songs=1, order_addrs=tuple(orders),
        patt_lo=0, patt_addrs=tuple(patterns), ins_start=BASE, num_instr=size["ins"], pulse=True, filt=True,
        vib=True, gate=True, tstart=at["wavel"], wlen=size["wavel"], plen=size["pulsel"], flen=size["filtl"],
        slen=size["speedl"] - 1, zeros=1, cols=COLUMNS,
    )  # fmt: skip
    subtunes = [Subtune(channels=[packed_orderlist(memory, start)[0] for start in orders])]
    wave = WAVE_NEW if any(1 <= row <= 15 for row in roles.rows("wavel")) else WAVE_NONE
    return decode(
        memory, layout, build, header, subtunes, wave, not any(0x81 <= row <= 0xFE for row in roles.rows("pulsel"))
    )


def joined(data, placed):
    """Views that share bytes as one table: ``data`` with the first of them bound to the bytes
    of them all, and ``{view: (first, rows on)}`` of the rest. ``placed`` is ``{view:
    (storage, offset, length)}`` of the tables."""
    data, same, first, end = dict(data), {}, None, 0
    for name in sorted(placed, key=lambda name: placed[name][:2]):
        base, at, size = placed[name]
        if first is None or placed[first][0] != base or at >= end:
            first, end = name, at
        else:
            same[name] = (first, at - placed[first][1])
        data[first] = data[first][: end - placed[first][1]] + data[name][max(end - at, 0) :]
        end = max(end, at + size)
    return data, same


def views_of(machine, lift):
    """``{table: (storage, offset, length)}`` of the tables of a machine by the header of its lift."""
    return {name: view for name, view in (header_of(lift) if lift else {}).items() if name in machine.tables}


def played(tune, frames):
    """The registers after each of ``frames`` frames of pygoattracker's player of a song."""
    state, found = {}, []
    for _, frame in zip(range(frames), iter_frames(tune)):
        state.update(frame)
        found.append(dict(state))
    return found


def ran(writes, frames):
    """The registers after each of ``frames`` calls of a machine, from its writes."""
    state, found, rows = {}, [], iter(writes.tolist())
    row = next(rows, None)
    for frame in range(1, frames + 1):
        while row is not None and row[0] == frame:
            reg, voiced = row[1] - SID, row[1] < SID + VOICES * VOICE
            state[reg] = row[2] & 15 if voiced and reg % VOICE == PULSE_HI else row[2]
            row = next(rows, None)
        found.append(dict(state))
    return found


def main(argv=None):
    """Read a song back, write it, and say whether it plays as the original and as the machine."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("machine", type=Path, help="the text of the machine, its data in the .json beside")
    parser.add_argument("song", type=Path, help="the .sng the tune was packed from")
    parser.add_argument("frames", type=int)
    parser.add_argument("-o", "--out", type=Path, required=True, help="the .sng to write")
    parser.add_argument("--nohr", type=int, help="the first instrument without hard restart, a constant of the player")
    parser.add_argument("--lift", type=Path, help="the lift, whose header says which tables share bytes")
    parser.add_argument("--legato", type=int, help="the first legato instrument, a constant of the player")
    args = parser.parse_args(argv)
    text, data = args.machine.read_text(), json.loads(args.machine.with_suffix(".json").read_text())
    first = read_sng(args.song)
    header = argparse.Namespace(name=first.name, author=first.author, released=first.copyright)
    build = PlayerBuild(firstnohr=args.nohr, firstlegato=args.legato)
    back = decoded(flows(text, *joined(data, views_of(Machine(text, data), args.lift)), args.frames), build, header)
    args.out.write_bytes(build_sng(back.to_song()))
    theirs, again = played(first, args.frames), played(read_sng(args.out), args.frames)
    mine = ran(Machine(text, data).run(args.frames), args.frames)
    replay = sum(a != b for a, b in zip(theirs, again))
    apart = sum(any(theirs[at].get(reg, 0) != value for reg, value in mine[at].items()) for at in range(2, args.frames))
    print(f"{args.out}: {replay} of {args.frames} frames play apart from {args.song}")
    print(f"{args.machine}: {apart} of {args.frames - 2} calls leave registers apart from pygoattracker's player")
    return int(bool(replay or apart))


if __name__ == "__main__":
    raise SystemExit(main())
