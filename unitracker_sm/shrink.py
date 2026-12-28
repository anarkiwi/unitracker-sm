"""The text of a machine that does the same with fewer cells and rules."""

from collections import Counter

import networkx as nx
from lark import Lark, Token, Tree
from lark.reconstruct import Reconstructor

from .model import FRAME, GRAMMAR, INIT, LANE, evaluate

PARSER = Lark(GRAMMAR, parser="lalr", maybe_placeholders=False)
PRINTER = Reconstructor(PARSER)
#: The bits of a cell that says none, and the bits from which a store is taken to keep all.
BITS, WHOLE = 8, 32
#: The nodes whose value is 0 or 1.
TRUTH = ("cmp", "lnot")


def spaced(tokens):
    """The tokens of a statement with a space where one reads better."""
    return (f" {t} " if t == "=" else f"{t} " if t in (":", ";") else t for t in tokens)


def write(tree):
    """The text of a machine's tree, a statement a line."""
    lines = (PRINTER.reconstruct(Tree("start", [s]), spaced) for s in tree.children)
    return "\n".join(line.strip() for line in lines) + "\n"


def head(node):
    """The name a reference, a store or a raise is to."""
    return str((node if node.data == "ref" else node.children[0]).children[0])


def effects(rule):
    """The effects of a rule."""
    return [n for n in rule.children[1:] if n.data in ("assign", "emit")]


def reads(node):
    """How often each name is read in a tree: every reference but what a store or a raise is to."""
    found = Counter(head(r) for r in node.find_data("ref"))
    found.subtract(head(n) for kind in ("assign", "emit") for n in node.find_data(kind))
    return found


class Shrink:
    """The passes over one machine's tree, each leaving what the machine does as it was."""

    def __init__(self, text):
        self.tree = PARSER.parse(text)
        self.cells = {str(n.children[0]): {p.data: p.children[0] for p in n.children[1:]} for n in self.kind("cell")}

    def kind(self, name):
        """The statements of one kind."""
        return [n for n in self.tree.children if n.data == name]

    def plain(self, name):
        """Whether a name is a cell of one lane that is no register."""
        return name in self.cells and not {"lanes", "at"} & set(self.cells[name])

    def bits(self, name):
        """The bits a cell keeps."""
        return int(self.cells[name].get("bits", BITS))

    def fits(self, node, bits):
        """Whether a value is known to need no more than ``bits``."""
        if isinstance(node, Token):
            return int(node, 0) < 1 << bits
        if node.data == "ref":
            return head(node) in self.cells and self.bits(head(node)) <= bits
        return node.data in TRUTH or bits >= WHOLE

    def dead(self):
        """Drop the cells nothing reads and the stores to them; whether any was."""
        read = reads(self.tree)
        gone = {name for name in self.cells if not read[name] and "at" not in self.cells[name]}
        for rule in self.kind("rule"):
            rule.children = [
                n for n in rule.children if not (isinstance(n, Tree) and n.data == "assign" and head(n) in gone)
            ]
        self.tree.children = [n for n in self.tree.children if n.data != "cell" or str(n.children[0]) not in gone]
        self.cells = {name: parts for name, parts in self.cells.items() if name not in gone}
        return bool(gone)

    def forward(self):
        """Put a value stored to a cell that only the next effect reads, once, where it is read;
        whether any was."""
        read, done = reads(self.tree), False
        for rule in self.kind("rule"):
            for store, after in zip(effects(rule), effects(rule)[1:]):
                name = head(store)
                if store.data != "assign" or len(store.children[0].children) > 1 or not self.plain(name):
                    continue
                if read[name] != 1 or reads(after)[name] != 1:
                    continue
                self.put(name, store.children[1], [after])
                rule.children.remove(store)
                return True
        return done

    def put(self, name, value, nodes):
        """Write ``value``, narrowed to cell ``name`` where it may not fit, for each read of
        the cell in ``nodes``."""
        if not self.fits(value, self.bits(name)):
            value = Tree("band", [value, Token("NUMBER", str((1 << self.bits(name)) - 1))])
        for node in (n for top in nodes for n in top.iter_subtrees()):
            node.children = [
                value if isinstance(k, Tree) and k.data == "ref" and k.children == [name] else k for k in node.children
            ]

    def laned(self, value):
        """Whether a value is another in another lane."""
        refs = [value] if value.data == "ref" else value.find_data("ref")
        return any(head(r) == LANE or len(r.children) == 1 and "lanes" in self.cells.get(head(r), ()) for r in refs)

    def raised(self):
        """``(rules, raises, graph)``: the rules of each trigger, how often each raises each
        other, and that as a graph."""
        rules = self.triggered()
        raises = {name: Counter(head(e) for r in found for e in r.find_data("emit")) for name, found in rules.items()}
        graph = nx.DiGraph()
        graph.add_weighted_edges_from(
            (name, to, sites) for name, found in raises.items() for to, sites in found.items()
        )
        return rules, raises, graph

    @staticmethod
    def below(rule, at, rules, raises, graph):
        """The effects of a rule after its effect ``at`` with the rules of the triggers raised
        there and under them, if nothing else raises those; else None."""
        after = effects(rule)[at + 1 :]
        first = Counter(head(e) for e in after if e.data == "emit")
        under = set(first).union(*(nx.descendants(graph, to) for to in first if to in graph))
        if under & {str(rule.children[0]), INIT, FRAME}:
            return None
        inside = {to: first[to] + sum(raises[up][to] for up in under & set(raises)) for to in under}
        if any(graph.in_degree(to, "weight") != sites for to, sites in inside.items()):
            return None
        return [*after, *(r for to in under for r in rules.get(to, ()))]

    def inline(self):
        """Put the value of a cell stored at one place where it is read, if every read follows
        the store with nothing the value is of stored between: the reads are later in the
        store's rule or under the triggers raised there, which nothing else raises. A value
        read more than once is put only where it is a number or one reference; whether any
        was."""
        read, stored = reads(self.tree), Counter(head(n) for n in self.tree.find_data("assign"))
        flow, done = self.raised(), False
        for rule in self.kind("rule"):
            for at, store in enumerate(effects(rule)):
                name, value = head(store), store.children[-1]
                if store.data != "assign" or not self.plain(name) or stored[name] != 1:
                    continue
                leaf = isinstance(value, Token) or value.data == "ref"
                if not (read[name] == 1 or read[name] and leaf) or isinstance(value, Tree) and reads(value)[name]:
                    continue
                nodes = self.below(rule, at, *flow)
                if nodes is None or read[name] != sum(reads(n)[name] for n in nodes):
                    continue
                kinds = {
                    kind: [n for top in nodes for n in (top, *top.find_data(kind)) if n.data == kind]
                    for kind in ("assign", "emit")
                }
                changed = {head(n) for n in kinds["assign"]}
                lanes = any(len(e.children[0].children) > 1 for e in kinds["emit"])
                if isinstance(value, Tree) and (changed & set(reads(value)) or lanes and self.laned(value)):
                    continue
                self.put(name, value, nodes)
                rule.children.remove(store)
                done = True
                break
        return done

    def alias(self):
        """Raise the trigger that a trigger's one rule does nothing but raise in its place;
        whether any was."""
        rules = {}
        for rule in self.kind("rule"):
            rules.setdefault(str(rule.children[0]), []).append(rule)
        for name, (rule, *more) in rules.items():
            only = rule.children[1:]
            if more or name in (INIT, FRAME) or len(only) != 1 or only[0].data != "emit":
                continue
            if len(only[0].children[0].children) > 1 or head(only[0]) == name:
                continue
            for emit in self.tree.find_data("emit"):
                if head(emit) == name:
                    emit.children[0].children[0] = only[0].children[0].children[0]
            self.tree.children.remove(rule)
            return True
        return False

    def chain(self):
        """Where a trigger's last rule has no condition and only raises a trigger raised nowhere
        else, give it that trigger's rules in the rule's place; whether any was."""
        rules, raised = {}, Counter(head(e) for e in self.tree.find_data("emit"))
        for rule in self.kind("rule"):
            rules.setdefault(str(rule.children[0]), []).append(rule)
        for name, (*_, last) in rules.items():
            only = last.children[1:]
            if len(only) != 1 or only[0].data != "emit" or len(only[0].children[0].children) > 1:
                continue
            after = head(only[0])
            if after in (name, INIT, FRAME) or raised[after] != 1:
                continue
            for rule in rules[after]:
                rule.children[0] = last.children[0]
                self.tree.children.remove(rule)
            at = self.tree.children.index(last)
            self.tree.children[at : at + 1] = rules[after]
            return True
        return False

    def triggered(self):
        """The rules of each trigger, in turn."""
        rules = {}
        for rule in self.kind("rule"):
            rules.setdefault(str(rule.children[0]), []).append(rule)
        return rules

    def drop(self, rule):
        """Take a rule away, and with the last of a trigger the raises of it."""
        name = str(rule.children[0])
        self.tree.children.remove(rule)
        if name in (INIT, FRAME) or name in self.triggered():
            return
        for other in self.kind("rule"):
            other.children = [
                n for n in other.children if not (isinstance(n, Tree) and n.data == "emit" and head(n) == name)
            ]

    def settle(self):
        """Take a comparison with 0 of what is 0 or 1 as that, a condition that reads nothing
        as what it comes to, and the rules after one of their trigger with no condition away;
        whether any was."""
        done = False
        for node in self.tree.iter_subtrees():
            for at, kid in enumerate(node.children):
                if isinstance(kid, Tree) and kid.data == "cmp" and kid.children[1:] == ["!=", "0"]:
                    if isinstance(kid.children[0], Tree) and kid.children[0].data in TRUTH:
                        node.children[at], done = kid.children[0], True
        for rules in self.triggered().values():
            fires = True
            for rule in rules:
                cond = next(rule.find_data("cond"), None)
                fixed = cond is not None and not list(cond.find_data("ref"))
                if not fires or fixed and not evaluate(cond.children[0]):
                    self.drop(rule)
                elif fixed:
                    rule.children.remove(cond)
                done |= fixed or not fires
                fires &= not (fixed or cond is None) or fixed and not evaluate(cond.children[0])
        return done

    def merge(self):
        """Make one rule of two of a trigger that follow one another with the same effects, and
        drop a last rule with none, and a trigger that has only that with its raises; whether
        any was."""
        for name, rules in self.triggered().items():
            for one, two in zip(rules, rules[1:]):
                if effects(one) == effects(two):
                    first, second = (next(rule.find_data("cond"), None) for rule in (one, two))
                    if second is not None:
                        second.children = [Tree("bor", [first.children[0], second.children[0]])]
                    self.tree.children.remove(one)
                    return True
            if not effects(rules[-1]) and (len(rules) > 1 or name not in (INIT, FRAME)):
                self.drop(rules[-1])
                return True
        return False

    def reached(self):
        """Drop the rules of triggers that nothing ``init`` or ``frame`` raises raises; whether
        any was."""
        rules, seen, todo = self.triggered(), set(), [INIT, FRAME]
        while todo:
            name = todo.pop()
            if name not in seen:
                seen.add(name)
                todo += [head(e) for rule in rules.get(name, ()) for e in rule.find_data("emit")]
        lost = [rule for name in set(rules) - seen for rule in rules[name]]
        self.tree.children = [n for n in self.tree.children if not any(n is rule for rule in lost)]
        return bool(lost)

    def run(self):
        """Run the passes until none changes the machine; its text."""
        while (
            self.settle()
            or self.merge()
            or self.reached()
            or self.chain()
            or self.alias()
            or self.forward()
            or self.inline()
            or self.dead()
        ):
            pass
        return write(self.tree)


def shrink(text):
    """The text of a machine that does what the machine of ``text`` does, shrunk."""
    return Shrink(text).run()
