"""Tables, cells and rules: the text of a machine, its run and what a frame does to a cell."""

from dataclasses import dataclass, field
import operator

from lark import Lark, Token, Tree
import numpy as np
from tqdm import tqdm

from .tet import tet

GRAMMAR = r"""
start: (table | cell | rule)*
table: "table" NAME fields? ("=" (gen | num+))?
fields: "(" NAME+ ")"
gen: NAME "(" [num ("," num)*] ")"
!num: "-"? NUMBER
cell: "cell" NAME lanes? bits? at?
lanes: "[" NUMBER "]"
bits: ":" NUMBER
at: "@" expr
rule: "on" NAME cond? ":" (effect (";" effect)*)?
cond: "if" expr
?effect: ref "=" expr -> assign
       | "!" ref -> emit
ref: NAME index? member?
index: "[" expr "]"
member: "." NAME
?expr: xor | expr "|" xor -> bor
?xor: and_ | xor "^" and_ -> bxor
?and_: cmp | and_ "&" cmp -> band
!?cmp: shift | cmp ("==" | "!=" | "<=" | ">=" | "<" | ">") shift
!?shift: sum | shift ("<<" | ">>") sum
!?sum: term | sum ("+" | "-") term
?term: unary | term "*" unary -> mul
?unary: atom | "-" unary -> neg | "~" unary -> inv | "!" unary -> lnot
?atom: NUMBER | ref | "(" expr ")"
NAME: /[A-Za-z_]\w*/
NUMBER: /0x[0-9A-Fa-f]+|\d+(\.\d+)?/
COMMENT: /#[^\n]*/
%import common.WS
%ignore WS
%ignore COMMENT
"""
PARSER = Lark(GRAMMAR, parser="lalr")

#: What gives a table from numbers.
GENERATORS = {"tet": tet}
#: The triggers a run raises itself, and the lane's name in an expression.
INIT, FRAME, LANE = "init", "frame", "v"
BINARY = {
    "bor": operator.or_,
    "bxor": operator.xor,
    "band": operator.and_,
    "mul": operator.mul,
    "==": operator.eq,
    "!=": operator.ne,
    "<=": operator.le,
    ">=": operator.ge,
    "<": operator.lt,
    ">": operator.gt,
    "<<": operator.lshift,
    ">>": operator.rshift,
    "+": operator.add,
    "-": operator.sub,
}
UNARY = {"neg": operator.neg, "inv": operator.invert, "lnot": operator.not_}


def number(token):
    """The value of a number as written."""
    return float(token) if "." in token else int(token, 0)


def signed(node):
    """The value of a number with its sign."""
    return -number(node.children[1]) if len(node.children) == 2 else number(node.children[0])


def split(node):
    """The left operand, the operator and the right operand of a node of two operands."""
    if len(node.children) == 3:
        return node.children[0], str(node.children[1]), node.children[2]
    return node.children[0], node.data, node.children[1]


@dataclass
class Move:
    """What the rules do to one cell: the constants added (``steps``), the signs of other amounts
    added (``rates``), the constants exclusive-ored (``flips``) and stored (``sets``), whether any
    other value is stored (``loads``) and whether a table is read at it (``reads``)."""

    steps: set = field(default_factory=set)
    rates: set = field(default_factory=set)
    flips: set = field(default_factory=set)
    sets: set = field(default_factory=set)
    loads: bool = False
    reads: bool = False

    @property
    def role(self):
        """The cell by how it moves, as deity-informant's ``playloop.Cell.role`` names a byte."""
        if self.rates:
            return "sweep" if len(self.rates) == 2 else "accumulator"
        if self.steps:
            return "cursor" if self.reads else "counter"
        return "flag" if self.flips else "latch"

    def assign(self, name, expr):
        """Take the store of ``expr`` to cell ``name``."""
        if isinstance(expr, Token):
            self.sets.add(number(expr))
            return
        left, kind, right = split(expr) if len(expr.children) > 1 else (None, "", None)
        mine = [isinstance(x, Tree) and x.data == "ref" and x.children == [name] for x in (left, right)]
        if kind not in ("+", "-", "bxor") or not (mine[0] or (mine[1] and kind != "-")):
            self.loads = True
            return
        other, sign = (right if mine[0] else left), (-1 if kind == "-" else 1)
        if kind == "bxor":
            if isinstance(other, Token):
                self.flips.add(number(other))
            else:
                self.loads = True
        elif isinstance(other, Token):
            self.steps.add(sign * number(other))
        else:
            self.rates.add(sign)


def evaluate(node, read=None, lane=0):
    """The value of an expression, its references as ``read`` gives them in ``lane``."""
    if isinstance(node, Token):
        return number(node)
    if node.data == "ref":
        return read(node, lane)
    if node.data in UNARY:
        return int(UNARY[node.data](evaluate(node.children[0], read, lane)))
    left, kind, right = split(node)
    return int(BINARY[kind](evaluate(left, read, lane), evaluate(right, read, lane)))


class Machine:
    """A machine of the text ``source``, its unbound tables given by name in ``tables``."""

    def __init__(self, source, tables=None):
        tree = PARSER.parse(source)
        self.tables, self.cells, self.rules = {}, {}, {}
        for node in tree.children:
            getattr(self, "_" + node.data)(node, tables or {})
        self.state = {
            name: np.array(tables[name] if tables and name in tables else [0] * lanes, dtype=np.int64)
            for name, (lanes, _, _) in self.cells.items()
        }
        self.writes, self.frames, self.fuel = [], 0, 0
        self.rules.setdefault(INIT, [])
        self.rules.setdefault(FRAME, [])
        self.raise_(INIT)

    def _table(self, node, given):
        name, parts = str(node.children[0]), node.children[1:]
        fields = ("",)
        if parts and parts[0].data == "fields":
            fields, parts = tuple(map(str, parts[0].children)), parts[1:]
        if not parts:
            rows = given[name]
        elif parts[0].data == "gen":
            maker, *args = parts[0].children
            rows = GENERATORS[str(maker)](*(signed(a) for a in args if a is not None))
        else:
            rows = [signed(p) for p in parts]
        self.tables[name] = (fields, np.asarray(rows, dtype=np.int64).reshape(-1, len(fields)))

    def _cell(self, node, _):
        parts = {p.data: p.children[0] for p in node.children[1:]}
        lanes, bits = (int(parts.get(k, d)) for k, d in (("lanes", 1), ("bits", 8)))
        self.cells[str(node.children[0])] = (lanes, bits, parts.get("at"))

    def _rule(self, node, _):
        name, *rest = node.children
        cond = rest.pop(0).children[0] if rest and rest[0].data == "cond" else None
        self.rules.setdefault(str(name), []).append((cond, rest))

    def value(self, node, lane):
        """The value of an expression in ``lane``."""
        return evaluate(node, self._read, lane)

    def _read(self, node, lane):
        name, parts = node.children[0], {p.data: p.children[0] for p in node.children[1:]}
        if name == LANE:
            return lane
        index = self.value(parts["index"], lane) if "index" in parts else None
        if name in self.cells:
            return int(self.state[name][self._lane(name, index, lane)])
        fields, rows = self.tables[name]
        if not 0 <= index < len(rows):
            raise IndexError(f"{name}[{index}] is outside its {len(rows)} rows")
        return int(rows[index, fields.index(str(parts.get("member", fields[0])))])

    def _lane(self, name, index, lane):
        """The lane of cell ``name`` a reference means: the one given, else the rule's own."""
        if index is None:
            return lane if self.cells[name][0] > 1 else 0
        if not 0 <= index < self.cells[name][0]:
            raise IndexError(f"{name}[{index}] is outside its {self.cells[name][0]} lanes")
        return index

    def raise_(self, trigger, lane=0):
        """Fire the first rule of ``trigger`` whose condition holds in ``lane``, and where its
        last effect raises a trigger, that one's after it."""
        while trigger is not None:
            rules = self.rules[trigger]
            self.fuel -= 1
            if self.fuel < -self.budget:
                raise RecursionError(f"{trigger} does not end")
            effects = next((e for cond, e in rules if self._fires(trigger, cond, lane)), ())
            trigger = None
            for effect in effects[:-1]:
                self._effect(effect, lane)
            if effects and effects[-1].data == "emit":
                trigger, index = self._target(effects[-1], lane)
                lane = lane if index is None else index
            elif effects:
                self._effect(effects[-1], lane)

    def _fires(self, _, cond, lane):
        """Whether a rule of a trigger with condition ``cond`` fires in ``lane``."""
        return cond is None or self.value(cond, lane)

    @property
    def budget(self):
        """The rules one frame may fire: each may move on by a row at most."""
        rows = sum(len(rows) for _, rows in self.tables.values())
        return sum(map(len, self.rules.values())) * (1 + rows)

    def _target(self, effect, lane):
        """The name an effect is to and the lane it gives, if any."""
        ref = effect.children[0]
        index = self.value(ref.children[1].children[0], lane) if len(ref.children) > 1 else None
        return str(ref.children[0]), index

    def _effect(self, effect, lane):
        name, index = self._target(effect, lane)
        if effect.data == "emit":
            self.raise_(name, lane if index is None else index)
            return
        _, bits, at = self.cells[name]
        to = self._lane(name, index, lane)
        value = int(self.value(effect.children[1], lane)) & ((1 << bits) - 1)
        self.state[name][to] = value
        if at is not None:
            self.writes.append((self.frames, self.value(at, to), value))

    def run(self, frames):
        """Raise ``frame`` so many times; the writes so far as rows of frame, address and value."""
        for _ in tqdm(range(frames), desc="frames", disable=None):
            self.fuel = 0
            self.frames += 1
            self.raise_(FRAME)
        return np.asarray(self.writes, dtype=np.int64).reshape(-1, 3)

    def moves(self):
        """``{cell: Move}``: what the rules do to each cell."""
        moves = {name: Move() for name in self.cells}
        nodes = [n for rules in self.rules.values() for cond, effects in rules for n in (cond, *effects)]
        for node in (n for n in nodes if isinstance(n, Tree)):
            if node.data == "assign":
                name = node.children[0].children[0]
                moves[name].assign(name, node.children[1])
            for index in (
                i for r in node.find_data("ref") if r.children[0] in self.tables for i in r.find_data("index")
            ):
                for inner in index.find_data("ref"):
                    if inner.children[0] in moves:
                        moves[inner.children[0]].reads = True
        return moves
