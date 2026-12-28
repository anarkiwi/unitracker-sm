"""How large a machine is, what of it is kept from frame to frame and what of it repeats, beside
the same of the C it was read from."""

import argparse
from functools import cached_property
import json
from pathlib import Path

import lizard
import networkx as nx
import numpy as np
from lark import Token, Tree
from pycparser import c_ast
from tqdm import tqdm
from wayward_eagle import c

from .corpus import AXES, INFO, ROLES, SOURCE, measure_case
from .lift import load
from .model import FRAME, INIT, LANE, Machine
from .shrink import TRUTH, Shrink, effects, head

#: The nodes of an expression that compute.
OPERATORS = frozenset(("bor", "bxor", "band", "cmp", "shift", "sum", "mul", "neg", "inv", "lnot"))
#: The index of a reference that gives none: the rule's lane, and the one lane of a cell without.
OWN, ONLY = Tree("ref", [Token("NAME", LANE)]), Token("NUMBER", "0")
#: The C nodes that are a number, a reference or an operator.
TERMS = (c_ast.Constant, c_ast.ID, c_ast.ArrayRef, c_ast.StructRef, c_ast.BinaryOp, c_ast.UnaryOp, c_ast.TernaryOp)
#: What a machine is held against: a measure of the machine, and the one it is over.
RATIOS = {
    "rules per decision": (("size", "rules"), ("c", "decisions")),
    "conditions per decision": (("control", "conditions"), ("c", "decisions")),
    "triggers per function": (("size", "triggers"), ("c", "functions")),
    "effects per statement": (("size", "effects"), ("c", "statements")),
    "terms per term": (("size", "terms"), ("c", "terms")),
    "passing per local": (("state", "passing"), ("c", "locals")),
    "cells per state": (("size", "cells"), ("view", "state")),
    "kept per state": (("state", "kept"), ("view", "state")),
}


def shape(node, names, numbers, kinds=()):
    """The structure of a tree with each name but the lane's as the count of names before it
    in ``names``, which is added to, each number as itself only where ``numbers``, and a
    trigger raised as its kind where ``kinds`` has one."""
    if isinstance(node, Tree):
        if node.data == "emit" and head(node) in kinds:
            return ("emit", kinds[head(node)], *(shape(k, names, numbers) for k in node.children[0].children[1:]))
        return (node.data, *(shape(kid, names, numbers, kinds) for kid in node.children))
    if node.type == "NAME" and node != LANE:
        return names.setdefault(str(node), len(names))
    return str(node) if numbers or node.type != "NUMBER" else node.type


def bare(rule):
    """Whether a rule has no condition."""
    return not list(rule.find_data("cond"))


def truth(value):
    """Whether a value stored is 0 or 1 as written."""
    return value in ("0", "1") if isinstance(value, Token) else value.data in TRUTH


def here(slots, away):
    """The numbers of ``slots`` that are the same ones in another lane, if ``away``."""
    return {s for s in slots if not (away and isinstance(s[1], Tree))}


class Measure(Shrink):
    """The measures of the machine of ``text``, as it is written."""

    def __init__(self, text):
        super().__init__(text)
        self.rules = {INIT: [], FRAME: []}
        for rule in self.kind("rule"):
            self.rules.setdefault(str(rule.children[0]), []).append(rule)
        self.live = {
            name: rules[: next((i for i, rule in enumerate(rules) if bare(rule)), len(rules)) + 1]
            for name, rules in self.rules.items()
        }
        self.graph = nx.MultiDiGraph()
        self.graph.add_nodes_from(self.rules)
        for name, rules in self.live.items():
            raised = (head(e) for rule in rules for e in effects(rule) if e.data == "emit")
            self.graph.add_edges_from((name, to) for to in raised if to in self.rules)

    @property
    def every(self):
        """The rules, by trigger."""
        return [rule for rules in self.rules.values() for rule in rules]

    def slot(self, ref):
        """The number of a cell a reference means, ``(cell, index)``: the index None where it
        reads a cell or a table, so that the text does not say which number is meant."""
        name, index = head(ref), next((p.children[0] for p in ref.children[1:] if p.data == "index"), None)
        if index is None:
            return name, OWN if int(self.cells[name].get("lanes", 1)) > 1 else ONLY
        fixed = isinstance(index, Token) or all(head(r) == LANE for r in index.find_data("ref"))
        return name, index if fixed else None

    def reads(self, node, but=None):
        """The numbers of cells a tree reads, the reference ``but`` left out."""
        return {self.slot(r) for r in node.find_data("ref") if r is not but and head(r) in self.cells}

    def flow(self, name, needs, gives):
        """What raising trigger ``name`` reads that it has not stored, and what it stores
        whichever of its rules fires, from the same of the triggers it raises. What a trigger
        raised in a lane given stores of its own lane is not what the rule's lane has."""
        need, give = set(), None
        for rule in self.live[name]:
            done = set()
            for cond in rule.find_data("cond"):
                need |= self.reads(cond)
            for effect in effects(rule):
                to = effect.children[0]
                need |= self.reads(effect, to) - done
                if effect.data == "assign":
                    done |= {self.slot(to)} - {(head(to), None)}
                    continue
                away = len(to.children) > 1
                need |= needs.get(head(to), set()) - here(done, away)
                done |= here(gives.get(head(to), ()), away)
            give = done if give is None else give & done
        return need, give if self.live[name] and bare(self.live[name][-1]) else set()

    @cached_property
    def keeps(self):
        """``(kept, passing)``: the numbers of cells that are no register which a frame reads
        before it stores them, so kept from a frame to a later one, and the cells that have
        none. A number whose index is read from a cell or a table is every number of its cell."""
        parts = nx.condensation(self.graph)
        order = [name for part in reversed(list(nx.topological_sort(parts))) for name in parts.nodes[part]["members"]]
        plain = {name for name, made in self.cells.items() if "at" not in made}
        refs = (ref for rule in self.every for ref in rule.find_data("ref"))
        every = {self.slot(ref) for ref in refs if head(ref) in plain}
        found = [{}, dict.fromkeys(self.rules, every)]
        for which in (1, 0):
            moved = True
            while moved:
                moved = False
                for name in order:
                    got = self.flow(name, *found)[which]
                    moved |= found[which].get(name) != got
                    found[which][name] = got
        need = found[0][FRAME]
        kept = {s for s in every if s in need or (s[0], None) in need}
        return kept, {s[0] for s in every} - {s[0] for s in kept}

    def size(self):
        """How much is written: the components, the effects of the rules, and the numbers,
        references and operators of their expressions."""
        return {
            "tables": len(self.kind("table")),
            "cells": len(self.cells),
            "triggers": len(self.rules),
            "rules": len(self.every),
            "effects": sum(len(effects(rule)) for rule in self.every),
            "terms": sum(
                len(list(rule.find_pred(lambda t: t.data in OPERATORS or t.data == "ref")))
                + len(list(rule.scan_values(lambda t: t.type == "NUMBER")))
                for rule in self.every
            ),
        }

    def verdicts(self):
        """The passing cells that are only ever given a truth: a condition held in a cell."""
        stored = {}
        for store in self.tree.find_data("assign"):
            stored.setdefault(head(store), []).append(store.children[1])
        return {name for name in self.keeps[1] & set(stored) if all(map(truth, stored[name]))}

    def control(self):
        """How control divides: the rules that test, those that decide or do nothing of the
        player's, and the shape of what raises what."""
        conds = [k for rule in self.every for cond in rule.find_data("cond") for k in cond.children]
        verdicts, parts = self.verdicts(), list(nx.strongly_connected_components(self.graph))
        reach = {INIT, FRAME} | nx.descendants(self.graph, INIT) | nx.descendants(self.graph, FRAME)
        return {
            "conditions": len(conds),
            "settled": sum(not isinstance(k, Tree) or not list(k.find_data("ref")) for k in conds),
            "unreachable": len(self.every) - sum(len(self.live[name]) for name in reach),
            "empty": sum(not effects(rule) for rule in self.every),
            "errors": sum(
                bool(effects(rule)) and all(e.data == "emit" and head(e) not in self.rules for e in effects(rule))
                for rule in self.every
            ),
            "again": sum(
                bool(effects(b)) and effects(a) == effects(b)
                for rules in self.rules.values()
                for a, b in zip(rules, rules[1:])
            ),
            "verdict": sum(
                bool(effects(rule)) and all(e.data == "assign" and head(e) in verdicts for e in effects(rule))
                for rule in self.every
            ),
            "widest": max(map(len, self.rules.values())),
            "single": sum(sites == 1 for _, sites in self.graph.in_degree()),
            "fan": max(len(set(self.graph.successors(name))) for name in self.rules),
            "depth": nx.dag_longest_path_length(nx.condensation(self.graph, parts)),
            "loops": sum(len(part) > 1 or self.graph.has_edge(min(part), min(part)) for part in parts),
        }

    def state(self):
        """What is kept: the numbers a frame has from an earlier one, by how they are reached,
        and the cells that only pass a value on within a frame."""
        return {
            "kept": len(self.keeps[0]),
            "laned": sum(isinstance(index, Tree) for _, index in self.keeps[0]),
            "indexed": sum(index is None for _, index in self.keeps[0]),
            "kept cells": len({name for name, _ in self.keeps[0]}),
            "passing": len(self.keeps[1]),
            "verdicts": len(self.verdicts()),
        }

    def alike(self, numbers):
        """The kind of each trigger: two are of one kind where their rules are the same but
        for names (and for numbers, unless ``numbers``) and raise triggers of one kind."""
        now = dict.fromkeys(self.rules, 0)
        while True:
            seen, new = {}, {}
            for name, rules in self.rules.items():
                names = {}
                mine = tuple(shape(Tree("rule", rule.children[1:]), names, numbers, now) for rule in rules)
                new[name] = seen.setdefault(mine, len(seen))
            if len(seen) == len(set(now.values())):
                return new
            now = new

    def repeats(self):
        """What is written more than once: rules alike but for names, and for numbers too; the
        rules of triggers of one kind beyond its first; operators over the same operands."""
        found = {}
        for numbers, how in ((True, "renamed"), (False, "renumbered")):
            first = {}
            for name, kind in self.alike(numbers).items():
                first.setdefault(kind, name)
            found[f"rules {how}"] = len(self.every) - len({shape(rule, {}, numbers) for rule in self.every})
            found[f"triggers {how}"] = len(self.every) - sum(len(self.rules[name]) for name in first.values())
        terms = [t for rule in self.every for t in rule.find_pred(lambda t: t.data in OPERATORS)]
        return found | {"operators": len(terms), "operators again": len(terms) - len(set(terms))}

    def all(self):
        """Every measure of the machine, by kind."""
        return {"size": self.size(), "control": self.control(), "state": self.state(), "repeats": self.repeats()}


def source(case):
    """The measures of the C of the lift in ``case``: lizard's of its text, and counts of the
    nodes of clang's tree of its functions."""
    functions = lizard.analyze_file.analyze_source_code(SOURCE, (Path(case) / SOURCE).read_text()).function_list
    nodes = [n for f in load(case).functions for n in c.walk(f)]
    decls = [n for n in nodes if isinstance(n, c_ast.Decl) and not isinstance(n.type, c_ast.FuncDecl)]
    return {
        "functions": len(functions),
        "lines": sum(f.nloc for f in functions),
        "decisions": sum(f.cyclomatic_complexity - 1 for f in functions),
        "locals": len(decls),
        "statements": sum(c.stored(n) is not None or isinstance(n, c_ast.FuncCall) for n in nodes)
        + sum(n.init is not None for n in decls),
        "terms": sum(isinstance(n, TERMS) for n in nodes),
    }


def view(case):
    """The lifter's own count of the state and streams of the lift in ``case``, if it has one."""
    found = measure_case(case) if (Path(case) / INFO).exists() else ""
    if isinstance(found, str):
        return {}
    found = dict(zip(AXES, map(int, found)))
    return {"state": sum(found[role] for role in ROLES)} | found


def measure(text, case=None):
    """The measures of the machine of ``text`` and, given the ``case`` it is of, of its C and
    of the lifter's view, with what the machine's are over theirs."""
    found = Measure(text).all()
    if case is not None:
        found |= {"c": source(case), "view": view(case)}
        found["over"] = {
            name: round(found[a][b] / found[x][y], 2) for name, ((a, b), (x, y)) in RATIOS.items() if found[x].get(y)
        }
    return found


class Watched:
    """The numbers of cell ``name`` in a run, noting in ``first`` a read of one that is not
    among those ``stored``."""

    def __init__(self, name, rows, stored, first):
        self.name, self.rows, self.stored, self.first = name, rows, stored, first

    def __getitem__(self, at):
        if (self.name, at) not in self.stored:
            self.first.add(self.name)
        return self.rows[at]

    def __setitem__(self, at, value):
        self.stored.add((self.name, at))
        self.rows[at] = value


def run(text, data, frames):
    """What a run of the machine of ``text`` bound to ``data`` shows of its cells over
    ``frames``: how many it read in a frame before the frame stored them, how many of the kept
    it did not, and how many of the passing it did, which is none where the measure holds."""
    machine, stored, first = Machine(text, data), set(), set()
    machine.state = {name: Watched(name, rows, stored, first) for name, rows in machine.state.items()}
    for _ in tqdm(range(frames), desc="frames", disable=None):
        stored.clear()
        machine.fuel = 0
        machine.raise_(FRAME)
    kept, passing = Measure(text).keeps
    kept = {name for name, _ in kept}
    return {
        "frames": frames,
        "read first": len(first),
        "kept unseen": len(kept - first),
        "passing seen": len(passing & first),
    }


def table(names, found):
    """The measures of several machines as text, a measure a line and a machine a column."""
    keys = list(dict.fromkeys((kind, key) for one in found for kind, part in one.items() for key in part))
    rows = np.array([[f"{kind}: {key}"] + [str(one.get(kind, {}).get(key, "")) for one in found] for kind, key in keys])
    rows = np.vstack([["", *names], rows.reshape(-1, 1 + len(names))])
    wide = np.char.str_len(rows).max(0)
    return "\n".join(
        f"{row[0]:<{wide[0]}}" + "".join(f" {x:>{w}}" for x, w in zip(row[1:], wide[1:])) for row in rows.tolist()
    )


def main(argv=None):
    """Print the measures of machines."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("machine", type=Path, nargs="+", help="the text of a machine")
    parser.add_argument("--c", type=Path, action="append", default=[], help="the lift a machine is of, in turn")
    parser.add_argument("--json", action="store_true", help="print JSON, by machine")
    parser.add_argument("--run", type=int, default=0, help="frames to hold what is kept to, with the data beside")
    args = parser.parse_args(argv)
    cases = [*args.c, *[None] * len(args.machine)]
    found = [measure(path.read_text(), case) for path, case in zip(tqdm(args.machine, desc="machines"), cases)]
    for path, one in zip(args.machine, found if args.run else ()):
        one["run"] = run(path.read_text(), json.loads(path.with_suffix(".json").read_text()), args.run)
    names = [path.stem for path in args.machine]
    print(json.dumps(dict(zip(names, found)), indent=1) if args.json else table(names, found))
    return int(any(one.get("run", {}).get("passing seen") for one in found))


if __name__ == "__main__":
    raise SystemExit(main())
