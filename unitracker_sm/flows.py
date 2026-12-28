"""Where the rows of each table of a machine go as it runs: the registers their values reach,
the tables and cells they index, the rules that test them and the cells that count them."""

import argparse
import json
from pathlib import Path

from lark import Token

from .model import LANE, Machine, evaluate

NONE = frozenset()
#: The bits of an index, and its sign.
WRAP, SIGN = 0xFFFF, 0x8000


def bias(index):
    """What an index adds to the values it reads: the index with each of them nothing."""
    return ((evaluate(index, lambda *_: 0) + SIGN) & WRAP) - SIGN


class Flows(Machine):
    """A machine that notes, as it runs, the rows of tables each value came from.

    ``found[how][table][where]`` is the rows of ``table`` whose values were stored to the
    register at address ``where`` (``reg``), tested by a rule of trigger ``where``
    (``test``), stored to cell ``where`` from an expression that reads that cell (``step``)
    or used in an index of table or cell ``where`` (``index``). ``reads[table][sources]`` is
    ``{bias: rows}`` of the reads of ``table`` at an index made of the tables ``sources``.
    ``same`` is ``{table: (table, rows)}`` of the tables that are another from so many rows
    on, whose rows are noted as the other's."""

    def __init__(self, source, tables=None, same=None):
        self.came, self.found, self.reads, self.same = {}, {}, {}, same or {}
        super().__init__(source, tables)

    def note(self, how, sources, where):
        """Note that the rows ``sources`` went ``how`` to ``where``."""
        for table, row in sources:
            self.found.setdefault(how, {}).setdefault(table, {}).setdefault(where, set()).add(row)

    def sources(self, node, lane, own=None):
        """The rows of tables the value of an expression came from; ``own`` is a list that
        takes the cells it reads."""
        if isinstance(node, Token):
            return NONE
        if node.data != "ref":
            kids = (kid for kid in node.children if not isinstance(kid, Token))
            return NONE.union(*(self.sources(kid, lane, own) for kid in kids))
        name, index = str(node.children[0]), next((p for p in node.children[1:] if p.data == "index"), None)
        if name == LANE:
            return NONE
        at = self.value(index.children[0], lane) if index else None
        through = self.sources(index.children[0], lane) if index else NONE
        one, rows = self.same.get(name, (name, 0))
        self.note("index", through, one)
        if name in self.tables:
            made = frozenset(table for table, _ in through)
            self.reads.setdefault(one, {}).setdefault(made, {}).setdefault(bias(index.children[0]) + rows, set()).add(
                at + rows
            )
            return frozenset(((one, at + rows),))
        if own is not None:
            own.append((name, self._lane(name, at, lane)))
        return self.came.get((name, self._lane(name, at, lane)), NONE)

    def _fires(self, trigger, cond, lane):
        self.note("test", self.sources(cond, lane) if cond is not None else NONE, trigger)
        return super()._fires(trigger, cond, lane)

    def _effect(self, effect, lane):
        name, index = self._target(effect, lane)
        if effect.data == "assign":
            to, own = self._lane(name, index, lane), []
            sources = self.sources(effect.children[1], lane, own)
            self.came[name, to] = sources
            if (name, to) in own:
                self.note("step", sources, name)
            if self.cells[name][2] is not None:
                self.note("reg", sources, self.value(self.cells[name][2], to))
        super()._effect(effect, lane)


def flows(text, data, same, frames):
    """The machine of ``text`` bound to ``data`` after a run of ``frames``, its flows noted,
    the rows of the tables ``same`` as those of others."""
    machine = Flows(text, data, same)
    machine.run(frames)
    return machine


def main(argv=None):
    """Print where the tables of a machine go."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("machine", type=Path, help="the text of a machine, its data in the .json beside")
    parser.add_argument("frames", type=int)
    args = parser.parse_args(argv)
    data = json.loads(args.machine.with_suffix(".json").read_text())
    found = flows(args.machine.read_text(), data, None, args.frames)
    shown = {
        how: {table: {str(where): len(rows) for where, rows in to.items()} for table, to in tables.items()}
        for how, tables in found.found.items()
    }
    print(json.dumps(shown, indent=1))


if __name__ == "__main__":
    main()
