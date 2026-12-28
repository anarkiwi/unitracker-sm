"""A machine printed to be read: its memory, the state it keeps from frame to frame, and its
rules as a tree from each trigger. A trigger raised at one place is printed there, a cell
that only passes one value on is printed where the value is used, and a register by name.
What is printed is a view; the text of the machine is what runs."""

import argparse
from collections import Counter
import json
from pathlib import Path

from lark import Token
import networkx as nx

from .flows import flows
from .measure import Measure
from .model import FRAME, INIT, LANE, number
from .shrink import effects, head, reads

#: How tightly each kind of expression binds, and the signs of those that have no token.
LEVEL = {"bor": 1, "bxor": 2, "band": 3, "cmp": 4, "shift": 5, "sum": 6, "mul": 7}
SIGN = {"bor": "|", "bxor": "^", "band": "&", "mul": "*", "neg": "-", "inv": "~", "lnot": "!"}
#: Where the SID is, and its registers: those of each voice, then those of the chip.
SID, VOICES = 0xD400, 3
VOICE = ("freq_lo", "freq_hi", "pw_lo", "pw_hi", "ctrl", "ad", "sr")
CHIP = ("cutoff_lo", "cutoff_hi", "res_filt", "mode_vol")
STEP, WIDE = "  ", 16


def register(at):
    """``(name, voice)`` of the SID register at an address, the voice None for the chip's; None
    where there is no register."""
    voice, reg = divmod(at - SID, len(VOICE))
    if 0 <= at - SID < VOICES * len(VOICE):
        return VOICE[reg], voice + 1
    return (CHIP[at - SID - VOICES * len(VOICE)], None) if 0 <= at - SID - VOICES * len(VOICE) < len(CHIP) else None


def shown(value):
    """A number as it is printed: in hex from 16."""
    return f"0x{value:X}" if isinstance(value, int) and value >= WIDE else str(value)


def part(node, kind):
    """The part of a reference or a cell of one kind, None where it has none."""
    return next((p.children[0] for p in node.children[1:] if p.data == kind), None)


class Show(Measure):
    """The lines a machine is printed as."""

    def __init__(self, text):
        super().__init__(text)
        self.used = reads(self.tree)
        self.sites = Counter(to for at, to in self.graph.edges() if at != to)
        raises = {name for name in self.rules if self.graph.out_degree(name)}
        self.own = {FRAME, INIT} | {name for name in raises if self.sites[name] != 1}
        self.within, self.out = {}, []

    def under(self, name, stack=()):
        """How often each name is read by a trigger and by those printed inside it."""
        if name not in self.within:
            found = Counter()
            for rule in self.live[name]:
                found += reads(rule)
                raised = (head(e) for e in effects(rule) if e.data == "emit")
                for inner in (n for n in raised if self.inside(n, (*stack, name))):
                    found += self.under(inner, (*stack, name))
            self.within[name] = found
        return self.within[name]

    def inside(self, name, stack):
        """Whether a trigger raised below ``stack`` is printed where it is raised: one that
        has rules, is raised at that one place or raises nothing, and is not being printed."""
        return name in self.rules and name not in self.own and name not in stack

    def wired(self, name):
        """Whether a cell is the registers by address: its lane is where it is."""
        at = self.cells.get(name, {}).get("at")
        return at is not None and not isinstance(at, Token) and head(at) == LANE

    def reg(self, index, env):
        """A register by name: of an address, or of one moved on by what is added to it."""
        if isinstance(index, Token):
            sides = [index]
        elif index.data == "sum" and str(index.children[1]) == "+":
            sides = sorted(index.children[::2], key=lambda side: not isinstance(side, Token))
        else:
            return None
        name = register(int(number(sides[0]))) if isinstance(sides[0], Token) else None
        moved = "".join(f"[{self.text(side, env)}]" for side in sides[1:])
        return name and f"sid.{name[0]}{name[1] or ''}{moved}"

    def text(self, node, env, level=0):
        """An expression, or a reference, as it is printed; a cell of ``env`` as its value."""
        if isinstance(node, Token):
            return shown(number(node))
        kind, kids = node.data, node.children
        if kind == "ref":
            name, index = head(node), part(node, "index")
            if name in env and len(kids) == 1:
                return (env[name] if env[name][2] else env.pop(name))[0]
            named = self.reg(index, env) if index is not None and self.wired(name) else None
            member = "".join(f".{p.children[0]}" for p in kids[1:] if p.data == "member")
            laned = index is None and LANE in env and "lanes" in self.cells.get(name, ())
            at = env[LANE][0] if laned else None if index is None else self.text(index, env)
            return named or name + ("" if at is None else f"[{at}]") + member
        if kind in LEVEL:
            mine = LEVEL[kind]
            out = f"{self.text(kids[0], env, mine)} {SIGN.get(kind) or kids[1]} {self.text(kids[-1], env, mine + 1)}"
            return f"({out})" if mine < level else out
        return SIGN[kind] + self.text(kids[0], env, len(LEVEL) + 1)

    def held(self, node, env):
        """``(text, names, whether it is a number or a cell)`` of a value to be printed
        where it is read: the names are those it comes from."""
        found = set() if isinstance(node, Token) else {head(r) for r in node.find_data("ref")}
        names = found.union(*(env[n][1] for n in found if n in env))
        tight = isinstance(node, Token) or node.data == "ref" and len(node.children) == 1
        value = self.text(node, env)
        return value if tight else f"({value})", names, tight

    def line(self, depth, text):
        """Print a line."""
        self.out.append(STEP * depth + text)

    def flush(self, env, depth, which):
        """Print the cells of ``env`` that ``which`` holds of, as stores, and forget them."""
        for name in [n for n in env if n != LANE and which(n, env[n][1])]:
            self.line(depth, f"{name} = {env.pop(name)[0]}")

    def assign(self, node, env, depth):
        """Print a store, or hold the value of a cell that only passes it on."""
        to, value = node.children
        name = head(to)
        if name in self.keeps[1] and self.plain(name):
            got = self.held(value, env)
            if got[2] or self.used[name] == 1:
                env[name] = got
                return
        text = self.text(value, env)
        target = self.text(to, env)
        self.flush(env, depth, lambda _, read: name in read)
        env.pop(name, None)
        self.line(depth, f"{target} = {text}")

    def effect(self, node, env, depth, stack):
        """Print an effect below the triggers of ``stack``."""
        if node.data == "assign":
            self.assign(node, env, depth)
            return
        name, index = head(node.children[0]), part(node.children[0], "index")
        lane = None if index is None else self.held(index, env)
        if lane and lane[2] and not isinstance(index, Token) and head(index) not in self.keeps[1]:
            lane = (lane[0], lane[1], False)
        if not self.inside(name, stack):
            lane = lane or env.get(LANE)
            here = self.under(stack[-1], stack[:-1])
            self.flush(env, depth, lambda cell, read: read or self.used[cell] > here[cell])
            self.line(depth, ("again " if name in stack else "-> ") + name + (f"[{lane[0]}]" if lane else ""))
            return
        inner = self.under(name, stack)
        self.flush(
            env, depth, lambda cell, read: self.used[cell] > inner[cell] or lane and not lane[2] and LANE in read
        )
        passed = dict(env)
        if lane and lane[2]:
            passed[LANE] = lane
        elif lane:
            self.line(depth, f"with {LANE} = {lane[0]}:")
            passed.pop(LANE, None)
        self.block(name, passed, depth + bool(lane and not lane[2]), stack)
        for cell in [n for n in env if n != LANE]:
            del env[cell]

    def block(self, name, env, depth, stack):
        """Print the rules of a trigger, the first that holds the one that fires."""
        if stack and any(nx.has_path(self.graph, after, name) for after in self.graph.successors(name)):
            self.line(depth, f"loop {name}:")
            depth += 1
        inner = self.under(name, stack)
        rules = self.live[name]
        if len(rules) == 2 and not effects(rules[0]) and next(rules[1].find_data("cond"), None) is None:
            unless = self.text(next(rules[0].find_data("cond")).children[0], env, len(LEVEL) + 1)
            self.line(depth, f"if !{unless}:")
            rules, depth = rules[1:], depth + 1
        for turn, rule in enumerate(rules):
            cond = next(rule.find_data("cond"), None)
            if cond is not None:
                self.line(depth, f"{'elif' if turn else 'if'} {self.text(cond.children[0], env)}:")
            elif turn:
                self.line(depth, "else:")
            deeper, local, before = depth + (cond is not None or turn > 0), dict(env), len(self.out)
            for effect in effects(rule):
                self.effect(effect, local, deeper, (*stack, name))
            self.flush(local, deeper, lambda cell, _: self.used[cell] > inner[cell])
            if len(self.out) == before and (deeper > depth or not stack):
                self.line(deeper, "nothing")

    def state(self):
        """The lines of what a frame has from an earlier one."""
        found = {}
        for name, index in self.keeps[0]:
            found.setdefault(name, set()).add("" if index is None else f"[{self.text(index, {})}]")
        return [f"{name}  {' '.join(sorted(found[name]))}".rstrip() for name in sorted(found)]

    def memory(self, machine, rows):
        """The lines of the tables: how many rows, and where a run's ``machine`` took them."""
        index = machine.found.get("index", {}) if machine else {}
        for name in (str(n.children[0]) for n in self.kind("table")):
            to = sorted(
                {register(at)[0] for at in machine.found.get("reg", {}).get(name, {}) if register(at)}
                if machine
                else ()
            )
            notes = [f"to sid.{' sid.'.join(to)}"] if to else []
            notes += [f"indexes {' '.join(sorted(index[name]))}"] if index.get(name) else []
            froms = sorted(other for other, into in index.items() if name in into and other != name)
            notes += [f"indexed by {' '.join(froms)}"] if froms else []
            data = machine.tables[name][1][:, 0].tolist() if machine else []
            self.line(1, f"{name}  {len(data)} rows  " + "; ".join(notes))
            for at in range(0, len(data) if rows else 0, WIDE):
                self.line(2, f"{at:3X}: " + " ".join(f"{value:02X}" for value in data[at : at + WIDE]))

    def all(self, machine=None, rows=False):
        """The machine, printed."""
        self.out = ["memory"]
        self.memory(machine, rows)
        self.out += ["", "state kept from frame to frame", *(STEP + line for line in self.state())]
        done, order = 0, [FRAME, INIT]
        while done < len(order):
            name, done = order[done], done + 1
            self.out += [
                "",
                f"{name}:" + (f"  (raised at {self.sites[name]} places)" if name not in (FRAME, INIT) else ""),
            ]
            start = len(self.out)
            self.block(name, {}, 1, ())
            named = (line.split()[1].split("[")[0] for line in self.out[start:] if line.lstrip().startswith("-> "))
            order += [n for n in dict.fromkeys(named) if n in self.own and n not in order]
        return "\n".join(self.out) + "\n"


def show(text, data=None, frames=0, rows=False):
    """The machine of ``text`` printed; with ``data`` and ``frames``, with where a run of so
    many frames took the rows of its tables, and with ``rows`` the rows themselves."""
    return Show(text).all(flows(text, data, None, frames) if data is not None else None, rows)


def main(argv=None):
    """Print a machine to be read."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("machine", type=Path, help="the text of a machine, its data in the .json beside")
    parser.add_argument("--run", type=int, metavar="FRAMES", help="run it, to say where its tables' rows go")
    parser.add_argument("--rows", action="store_true", help="with --run, print the rows of the tables")
    args = parser.parse_args(argv)
    data = json.loads(args.machine.with_suffix(".json").read_text()) if args.run else None
    print(show(args.machine.read_text(), data, args.run or 0, args.rows), end="")


if __name__ == "__main__":
    main()
